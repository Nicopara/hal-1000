"""Qt-free pipeline engine: queue state machine, gates, audit and jail enforcement."""

import json
import subprocess
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .audit import (
    CODE_EXTS,
    STRIPPING_VERSION,
    build_auditor_toml,
    number_lines,
    slice_changed_functions,
    static_pre_gate,
    strip_comments_preserve_lines,
)
from .cache import AuditCache, file_digest, identity_salt
from .chunking import AuditCoverage, dedupe_findings, plan_chunks
from .config_defaults import coerce_int
from .gitutil import changed_files as _git_changed_files
from .gitutil import git_branch, git_head, git_result, git_snapshot, git_status, git_text
from .pipeline import round_limit
from .findings import parse_findings_report
from .ledger import Ledger, LedgerEntry
from .notify import Notification, Notifier
from .plans import PlanStore
from .power import guards_ok, perform
from .gates import normalize_file_to_head
from .gate_registry import DEFAULT_GATE, gate_spec, gates
from .history import GatePoint, append_point, history_path, load_points, opt_float, render_trend_md
from .integrity import PinStore, gate_targets, pin_store_path
from .proc import kill_process_tree, run_process
from .providers import ProviderResult, run_agent as run_provider_agent
from .runs import RunStore, compare_runs, new_run_id, rubric_digest, sort_findings
from .sandbox import SandboxError, WorktreeSandbox, prune_stale
from .stacks import load_stacks, scanner_matches, stack_scanner_for_gate
from .storage import atomic_write_text
from .validation import validate_all


HAL_REFUSAL = "I'm afraid I can't do that."

# A pasted stack trace rides in the run's INTENT.md; the prompt gets the head plus a pointer so the
# payload stays prefix-cache friendly instead of shifting on every paragraph.
INTENT_INLINE_CHARS = 1200
NL = chr(10)


def inline_intent(text: str, limit: int = INTENT_INLINE_CHARS) -> tuple[str, bool]:
    """(what goes into the prompt, whether the rest stayed in INTENT.md)."""
    body = (text or "").strip()
    if len(body) <= limit:
        return body, False
    head = body[:limit].rstrip()
    if NL in head:
        head = head[: head.rfind(NL)].rstrip()
    return head, True


@dataclass
class EngineCallbacks:
    """Everything the engine needs to say. The Qt adapter maps these onto signals."""

    log: Callable[[str, str], None] = lambda level, text: None
    status: Callable[[str], None] = lambda value: None
    metrics: Callable[[dict], None] = lambda snapshot: None
    audit_tasks: Callable[[list], None] = lambda tasks: None
    task_status: Callable[[int, str], None] = lambda idx, value: None
    frame: Callable[[float], None] = lambda ms: None


class Engine:
    def __init__(
        self,
        mode: str,
        cfg: dict,
        tasks: list[dict],
        md_specs: dict,
        callbacks: "EngineCallbacks",
        base_dir: Path | None = None,
        chat_busy: Callable[[], bool] | None = None,
        profile: dict | None = None,
    ):
        self.cb = callbacks
        # The profile snapshot the run advertises: recorded into the artifact, never re-read.
        self.profile = dict(profile or {})
        # A conversational turn can run concurrently with a grind on purpose; when it does, the
        # median it produces is still valid but less clean, so the artifact says so.
        self.chat_busy = chat_busy or (lambda: False)
        self.base_dir = Path(base_dir) if base_dir is not None else Path.cwd()
        self.mode = mode
        self.cfg = cfg
        self.tasks = tasks
        self.md_specs = md_specs
        self.stop_requested = False
        self.active_proc: subprocess.Popen | None = None
        self.timings: dict[str, float] = {}
        # What the last blind audit produced, or None when none ran: the desktop toast must not
        # announce a refused or skipped audit as a result.
        self.audit_result: dict | None = None
        # Live spans: role -> how many calls are running right now. The window polls this so a
        # single number answers "is anything actually working", which the queue alone cannot.
        self.live: dict[str, int] = {}
        self._live_lock = threading.Lock()
        self.metrics = {
            "bugs_found": len(tasks),
            "bugs_fixed": sum(1 for t in tasks if t.get("status") == "done"),
            "round": "0 / 5",
            "model_tier": "idle",
            "comments_stripped": 0,
            "blocks": 0,
            "baseline_ms": None,
            "latest_ms": None,
            "agent_calls": 0,
            "spend_usd": 0.0,
            "live_agents": {},
        }

    def request_stop(self):
        self.stop_requested = True
        if self.active_proc and self.active_proc.poll() is None:
            kill_process_tree(self.active_proc)

    def emit_metrics(self):
        self.cb.metrics(dict(self.metrics))

    # -- live agents -------------------------------------------------------
    def live_snapshot(self) -> dict[str, int]:
        with self._live_lock:
            return dict(self.live)

    @contextmanager
    def live_span(self, role: str):
        """Count one agent call for as long as it runs, and publish it on entry and exit."""
        key = str(role or "agent").strip().lower() or "agent"
        with self._live_lock:
            self.live[key] = self.live.get(key, 0) + 1
        self.metrics["live_agents"] = self.live_snapshot()
        self.emit_metrics()
        try:
            yield
        finally:
            with self._live_lock:
                left = self.live.get(key, 1) - 1
                if left > 0:
                    self.live[key] = left
                else:
                    self.live.pop(key, None)
            self.metrics["live_agents"] = self.live_snapshot()
            self.emit_metrics()

    def sync_auditor_toml(self, repo: Path):
        """Write the Vibe auditor TOML under the workspace, not the repo.

        Writing into ``repo/.vibe`` dirty-ed the measured tree on every audit
        (and could itself trip the clean-tree pre-flight on the next task).
        The TOML is HAL-side state, so it lives beside the app; exporting
        ``HAL_AUDITOR_TOML`` points a Vibe invocation at it when needed.
        """
        agents_dir = self.base_dir / ".vibe" / "agents"
        auditor_file = agents_dir / "hal-adversarial-auditor.toml"
        atomic_write_text(
            auditor_file,
            build_auditor_toml(
                self.md_specs.get("auditor_md", ""),
                self.md_specs.get("system_auditor", ""),
            ),
        )
        return auditor_file

    def run_cmd(
        self,
        cmd: list[str],
        cwd: Path,
        stdin_text: str | None = None,
        env: dict | None = None,
        retries: int = 0,
    ) -> tuple[int, str]:
        return run_process(
            cmd,
            cwd,
            stdin_text=stdin_text,
            env=env,
            retries=retries,
            log=self.cb.log,
            should_stop=lambda: self.stop_requested,
            on_proc=self._set_active_proc,
        )

    def _set_active_proc(self, proc) -> None:
        self.active_proc = proc

    def get_allowed_folders(self) -> tuple[str, ...]:
        raw_list = self.cfg.get("allowed_folders", "").strip()
        if raw_list:
            return tuple(p.strip().replace("\\", "/").strip("/") for p in raw_list.split(",") if p.strip())
        folders = []
        for key in ("folder1", "folder2"):
            val = self.cfg.get(key, "").strip().replace("\\", "/").strip("/")
            if val:
                folders.append(val)
        return tuple(folders)

    def active_scanner(self) -> dict:
        """Scanner globs of the stack naming the active gate ({} = legacy)."""
        gate_mode = str(self.cfg.get("gate_mode", DEFAULT_GATE) or DEFAULT_GATE)
        try:
            catalog, _problems = load_stacks(self.base_dir, None, {spec.key for spec in gates()})
        except Exception:
            return {}
        return stack_scanner_for_gate(catalog, gate_mode)

    def collect_folder_files(self, repo: Path) -> list[str]:
        scanner = self.active_scanner()
        include = list(scanner.get("include") or [])
        exclude = list(scanner.get("exclude") or [])
        files = []
        for folder in self.get_allowed_folders():
            target = repo / folder
            if not target.exists():
                continue
            for p in sorted(target.rglob("*")):
                if not p.is_file():
                    continue
                rel = p.relative_to(repo)
                if any("_backup" in part for part in rel.parts):
                    continue
                posix = rel.as_posix()
                if include:
                    if not scanner_matches(posix, include, exclude):
                        continue
                elif p.suffix.lower() not in CODE_EXTS:
                    continue
                files.append(posix)
        return sorted(set(files))

    def build_stripped_payload(
        self,
        repo: Path,
        rel_files: list[str],
        diff_scoped: bool = False,
        gate_artifact_json: str = "",
    ) -> tuple[str, list[str]]:
        """
        Prefix-cache aligned layout:
        [Fixed Header] -> [Trusted Invariants .md] -> [Sorted Comment-Stripped Files]
        -> [Trusted Gate 1 Artifact]
        """
        static_hits: list[str] = []
        chunks: list[str] = []
        system_md = str(self.md_specs.get("system_auditor", "") or "").strip()
        if system_md:
            chunks.append(f"=== SYSTEM (auditor) ===\n{system_md}")
        chunks.append(
            "=== ADVERSARIAL AUDIT PAYLOAD ===\n"
            "Audit ONLY the comment-stripped source files below. "
            "Do not assume unwritten locks or invisible invariants."
        )
        # The rubric always rides in the payload. It previously reached the
        # model only through the Vibe TOML side channel, so an ACP auditor
        # with a generic agent command judged with no rubric at all.
        rubric_md = str(self.md_specs.get("auditor_md", "") or "").strip()
        if rubric_md:
            chunks.append(f"=== AUDITOR RUBRIC ===\n{rubric_md}")
        inv_md = self.md_specs.get("invariants_md", "").strip()
        if inv_md:
            chunks.append(f"=== TRUSTED HUMAN INVARIANTS ===\n{inv_md}")
        # After the invariants and before the files: one per run, so it must not sit in the cached
        # prefix, and the auditor has to read it before it reads a line of code.
        intent_head, intent_cut = inline_intent(str(self.cfg.get("intent", "") or ""))
        if intent_head:
            chunk = "=== INTENT (what to look for) ===" + NL + intent_head
            if intent_cut:
                chunk += (
                    NL + "[the rest of the intent is longer than this prompt allows: "
                    "it is saved in INTENT.md in the run folder - read it there]"
                )
            chunks.append(chunk)

        for rel in sorted(rel_files):
            fp = repo / rel
            if not fp.is_file():
                continue
            ext = fp.suffix.lower()
            raw = fp.read_text(encoding="utf-8", errors="replace")
            stripped, count = strip_comments_preserve_lines(raw, ext)
            self.metrics["comments_stripped"] += count
            static_hits.extend(static_pre_gate(rel, stripped, ext))
            body = (
                slice_changed_functions(repo, rel, stripped, ext)
                if diff_scoped
                else number_lines(stripped)
            )
            chunks.append(f"=== FILE: {rel} ===\n{body}")

        # Volatile gate numbers go last so the source block stays KV-cache stable across rounds.
        if gate_artifact_json.strip():
            chunks.append(
                f"=== IMMUTABLE RUNTIME GATE ARTIFACT (TRUSTED) ===\n{gate_artifact_json.strip()}"
            )

        self.emit_metrics()
        return "\n\n".join(chunks), static_hits

    def _answer_update(self, kind: str, text: str) -> None:
        """Agent Answer plumbing: stream model chunks to the console/answer pane."""
        if kind == "agent_message_chunk" and text.strip():
            self.cb.log("answer", text.rstrip())

    def run_agent(self, role: str, prompt: str, model: str | None = None, repo: Path | None = None):
        # cwd must be the tree the caller will jail/gate-check: in sandbox mode that is the
        # worktree, not cfg's repo_path (the base repo, where edits would land unchecked).
        cwd = Path(repo) if repo is not None else Path(self.cfg.get("repo_path", "."))
        with self.live_span(role):
            result = run_provider_agent(
                role,
                prompt,
                cwd,
                self.cfg,
                log=self.cb.log,
                should_stop=lambda: self.stop_requested,
                on_update=self._answer_update,
                on_proc=self._set_active_proc,
                model=model,
            )
            self.metrics["agent_calls"] = int(self.metrics.get("agent_calls", 0)) + 1
            cost = getattr(result, "cost_usd", None)
            if isinstance(cost, (int, float)) and cost > 0:
                self.metrics["spend_usd"] = round(
                    float(self.metrics.get("spend_usd", 0.0) or 0.0) + float(cost), 6
                )
            self.emit_metrics()
        return result

    def run_blind_audit_on_files(
        self,
        repo: Path,
        rel_files: list[str],
        diff_scoped: bool = False,
        gate_artifact_json: str = "",
        model: str | None = None,
    ) -> tuple[bool, str]:
        self.sync_auditor_toml(repo)
        max_files = int(self.cfg.get("audit_chunk_files", 40) or 40)
        max_bytes = int(self.cfg.get("audit_chunk_bytes", 200_000) or 200_000)
        total_bytes = 0
        for rel in rel_files:
            try:
                total_bytes += (repo / rel).stat().st_size
            except OSError:
                pass
        if self.cfg.get("audit_batching", True) and (
            len(rel_files) > max_files or total_bytes > max_bytes
        ):
            return self._run_batched_audit(repo, rel_files, diff_scoped, gate_artifact_json, model)

        payload, static_hits = self.build_stripped_payload(
            repo, rel_files, diff_scoped=diff_scoped, gate_artifact_json=gate_artifact_json
        )

        if static_hits and self.cfg.get("enable_static_pregate", True):
            self.metrics["blocks"] += 1
            self.emit_metrics()
            self.refuse("the zero-token static pre-gate found a defect before any model ran.", static_hits)
            msg = "ZERO-TOKEN STATIC PRE-GATE REJECTED:\n" + "\n".join(f"- {h}" for h in static_hits)
            self.cb.log("err", msg)
            return False, msg

        scope_tag = "diff-scoped" if diff_scoped else "full-file"
        self.cb.log(
            "audit",
            f"Running {scope_tag} comment-stripped blind audit on {len(rel_files)} file(s) "
            f"({len(payload):,} chars of payload)...",
        )
        started = time.perf_counter()
        result = self.run_agent("auditor", payload, model=model or None, repo=repo)
        self.record_phase("refuter", time.perf_counter() - started)
        if result.rc != 0:
            return False, f"Auditor exited with {result.rc}.\n{result.text.strip()[-2000:]}".rstrip()
        findings, meta = parse_findings_report(result.text, repo)
        self._record_audit_run(
            repo,
            findings,
            coverage=f"single pass, {len(rel_files)} file(s), {meta.get('format', '')} format",
            files_total=len(rel_files),
        )
        if result.text.strip() == "CLEAN":
            return True, "CLEAN"
        if meta.get("dropped") and not findings:
            self.cb.log(
                "warn",
                f"Auditor reported findings but {meta.get('dropped')} were dropped as unverifiable "
                "and none survived; treating this as a degraded veto, not CLEAN.",
            )
            return False, (
                "DEGRADED: auditor output carried findings, but every one failed evidence "
                f"verification ({meta.get('dropped')} dropped). Raw reply:\n{result.text.strip()}"
            )
        return False, result.text.strip()

    def _run_batched_audit(
        self,
        repo: Path,
        rel_files: list[str],
        diff_scoped: bool,
        gate_artifact_json: str,
        model: str | None = None,
    ) -> tuple[bool, str]:
        """Map over package-aware chunks, merge findings, report coverage.

        Only transport failures are retried (see proc.run_process); a chunk that fails is recorded
        and the run continues so finished work is not thrown away. The run aborts on the call
        ceiling or after too many consecutive identical failures.
        """
        cfg = self.cfg
        max_bytes = coerce_int(cfg.get("audit_chunk_bytes"), 200_000) or 200_000
        max_files = coerce_int(cfg.get("audit_chunk_files"), 40) or 40
        max_calls = coerce_int(cfg.get("audit_max_calls"), 120) or 120
        fail_threshold = coerce_int(cfg.get("audit_failure_threshold"), 7) or 7
        # A gate artifact changes what the refuter must judge; findings cached
        # against a previous artifact must never be reused for this one.
        cache_enabled = bool(cfg.get("audit_cache", True)) and not gate_artifact_json.strip()
        scanner = self.active_scanner()
        scanner_tag = ";".join(scanner.get("include") or []) + "|" + ";".join(scanner.get("exclude") or [])
        cache = AuditCache(
            self.base_dir,
            identity_salt(
                str(self.md_specs.get("auditor_md", "")),
                str(model or cfg.get("auditor_model", "")),
                invariants=str(self.md_specs.get("invariants_md", "")),
                system_prompt=str(self.md_specs.get("system_auditor", "")),
                intent=str(cfg.get("intent", "")),
                transport=str(cfg.get("provider_auditor", "text")),
                command=str(cfg.get("agent_command_auditor", "")),
                stripping_version=STRIPPING_VERSION,
                scanner=scanner_tag,
            ),
            enabled=cache_enabled,
        )

        chunks = plan_chunks(rel_files, repo, max_bytes=max_bytes, max_files=max_files)
        coverage = AuditCoverage(total_files=len(rel_files), chunks_total=len(chunks))
        self.cb.log(
            "audit",
            f"Batched blind audit: {len(rel_files)} file(s) in {len(chunks)} package-aware "
            f"chunk(s) (budget {max_bytes:,} bytes / {max_files} files, ceiling {max_calls} calls).",
        )

        digests: dict[str, str] = {}
        for rel in rel_files:
            try:
                digests[rel] = file_digest(repo / rel)
            except OSError:
                digests[rel] = ""

        batch = max(1, int(cfg.get("audit_parallel_chunks", 3) or 1))
        merged: list[dict] = []
        signature = ""
        streak = 0
        aborted = ""
        prepared: list[tuple[object, list[str], str]] = []
        for chunk in chunks:
            uncached: list[str] = []
            for rel in chunk.files:
                cached = cache.get(rel, digests[rel]) if cache_enabled else None
                if cached is None:
                    uncached.append(rel)
                else:
                    coverage.cached_files += 1
                    coverage.audited_files += 1
                    merged.extend(cached)
            if not uncached:
                coverage.chunks_done += 1
                continue
            if coverage.calls + len(prepared) >= max_calls:
                aborted = f"call ceiling {max_calls} reached"
                break

            payload, static_hits = self.build_stripped_payload(
                repo, uncached, diff_scoped=diff_scoped, gate_artifact_json=gate_artifact_json
            )
            if static_hits and cfg.get("enable_static_pregate", True):
                self.metrics["blocks"] += 1
                self.emit_metrics()
                self.refuse("the zero-token static pre-gate found a defect before any model ran.", static_hits)
                msg = "ZERO-TOKEN STATIC PRE-GATE REJECTED:\n" + "\n".join(
                    f"- {hit}" for hit in static_hits
                )
                self.cb.log("err", msg)
                return False, msg
            prepared.append((chunk, uncached, payload))

        if batch > 1 and len(prepared) > 1:
            self.cb.log(
                "audit",
                f"Running {len(prepared)} chunk(s) with {min(batch, len(prepared))} concurrent calls.",
            )

        def run_batch(items: list[tuple[object, list[str], str]]) -> list[tuple[object, list[str], object]]:
            if batch <= 1 or len(items) == 1:
                results = []
                for chunk, uncached, payload in items:
                    started = time.perf_counter()
                    result = self.run_agent("auditor", payload, model=model or None, repo=repo)
                    self.record_phase("refuter", time.perf_counter() - started)
                    coverage.calls += 1
                    results.append((chunk, uncached, result))
                return results
            from concurrent.futures import ThreadPoolExecutor

            results = []
            with ThreadPoolExecutor(max_workers=min(batch, len(items))) as pool:
                futures = [
                    pool.submit(self.run_agent, "auditor", payload, model or None)
                    for _chunk, _uncached, payload in items
                ]
                coverage.calls += len(items)
                for (chunk, uncached, _payload), future in zip(items, futures):
                    try:
                        result = future.result()
                    except Exception as exc:  # a crashed worker is a chunk failure, not a clean audit
                        result = ProviderResult(text=f"chunk worker crashed: {exc}", rc=1)
                    results.append((chunk, uncached, result))
            return results

        index = 0
        while index < len(prepared):
            window = prepared[index : index + batch]
            window_results = run_batch(window)
            index += len(window)
            for chunk, uncached, result in window_results:
                rc, out = result.rc, result.text
                if rc == 3 and "turn_limit" in out:
                    # A turn-limited run can still end with a complete findings payload. Accept it only
                    # when what follows the marker is pure JSON, and hand that tail to the parser so the
                    # findings are not silently dropped as "unparseable, therefore clean".
                    tail = out.split("turn_limit", 1)[-1].strip()
                    if tail.startswith(("[", "{")):
                        try:
                            json.loads(tail)
                        except ValueError:
                            pass
                        else:
                            self.cb.log(
                                "warn",
                                f"Chunk {chunk.group} hit the turn limit but ended with a complete "
                                "JSON payload; keeping it.",
                            )
                            out, rc = tail, 0
                if rc != 0:
                    coverage.failed_chunks += 1
                    candidate = f"{rc}:{out.strip()[:120]}"
                    streak = streak + 1 if candidate == signature else 1
                    signature = candidate
                    self.cb.log(
                        "err",
                        f"Chunk failed ({chunk.group}, {len(uncached)} file(s), rc={rc}); "
                        f"consecutive identical failures {streak}/{fail_threshold}.",
                    )
                    if streak >= fail_threshold:
                        aborted = f"{streak} consecutive identical failures"
                        break
                    continue

                signature, streak = "", 0
                tasks, meta = parse_findings_report(out, repo)
                coverage.dropped += int(meta.get("dropped", 0))
                coverage.chunks_done += 1
                coverage.audited_files += len(uncached)
                merged.extend(tasks)

                by_file: dict[str, list[dict]] = {}
                for task in tasks:
                    by_file.setdefault(str(task.get("file") or ""), []).append(task)
                for rel in uncached:
                    cache.put(rel, digests[rel], by_file.get(rel, []))

            if aborted:
                break

        coverage.aborted = aborted

        unique = dedupe_findings(merged)
        summary = coverage.summary()
        self.cb.log("audit", summary)
        self.metrics["audit_coverage"] = summary
        self.metrics["audit_calls"] = coverage.calls
        self.metrics["cache_hits"] = coverage.cached_files
        self.metrics["coverage"] = f"{coverage.audited_files}/{coverage.total_files}"
        self.emit_metrics()

        degraded = ""
        if coverage.dropped and not unique:
            degraded = (
                f"{coverage.dropped} finding(s) were reported but every one was dropped as "
                "unverifiable; a refuter gate cannot call that CLEAN"
            )
        note = coverage.aborted or degraded or (
            f"{coverage.failed_chunks} chunk(s) failed" if coverage.failed_chunks else ""
        )
        run_path = self._record_audit_run(
            repo,
            unique,
            coverage=summary,
            aborted=note,
            started_at=str(getattr(coverage, "started_at", "") or ""),
            files_total=coverage.total_files,
        )
        payload = {"findings": unique, "coverage": summary, "run_path": run_path}
        if note:
            payload["aborted"] = note
            return False, json.dumps(payload, indent=2)
        if unique:
            return False, json.dumps(payload, indent=2)
        return True, "CLEAN"

    def record_phase(self, phase: str, seconds: float) -> None:
        """Accumulate wall-clock per phase so throughput is measurable, not guessed."""
        self.timings[phase] = round(self.timings.get(phase, 0.0) + max(0.0, seconds), 3)
        self.metrics["timings"] = dict(self.timings)
        self.emit_metrics()

    def refuse(self, reason: str, files: list[str] | None = None) -> None:
        """HAL's refusal, always attached to a concrete reason and its evidence."""
        detail = reason.strip()
        if files:
            detail += f" | files: {', '.join(files[:6])}"
        self.metrics["refusals"] = int(self.metrics.get("refusals", 0)) + 1
        self.cb.log("refuse", f"{HAL_REFUSAL} {detail}")
        self.emit_metrics()

    def _open_sandbox(self, repo: Path, task: dict) -> WorktreeSandbox | None:
        """A throwaway checkout for one task; refuse to fall back to the user's tree."""
        slug = f"{task.get('id') or 'task'}-{task.get('title') or 'task'}"
        sandbox = WorktreeSandbox(repo, self.base_dir, slug)
        try:
            sandbox.create()
        except (SandboxError, OSError) as exc:
            self.cb.log("err", f"Sandbox unavailable, refusing to edit your tree: {exc}")
            return None
        self.cb.log("sys", f"Sandbox worktree {sandbox.path} on branch {sandbox.branch}.")
        return sandbox

    def gate_pin_store(self) -> PinStore:
        return PinStore.load(pin_store_path(str(self.cfg.get("gate_pin_file", "") or "")))

    def gate_paths(self) -> list[Path]:
        app_dir = Path(__file__).resolve().parent.parent
        return gate_targets(app_dir, str(self.cfg.get("bench_path", "") or ""))

    def verify_gate_trust(self, stage: str) -> bool:
        """Refuse a pass when the gate tooling is not the file the human pinned."""
        if not self.cfg.get("gate_pin_enforce", True):
            return True
        findings = self.gate_pin_store().blocking(self.gate_paths())
        if not findings:
            return True
        detail = "; ".join(f"{Path(item['path']).name}={item['status']}" for item in findings)
        self.refuse(
            f"the gate tooling is not the pinned version ({stage}); HAL cannot trust this pass.",
            [item["path"] for item in findings],
        )
        self.cb.log("err", f"GATE TRUST FAILED at {stage}: {detail}")
        return False

    def git_snapshot(self, repo: Path) -> dict:
        return git_snapshot(repo)

    def _refresh_baseline(self, repo: Path) -> None:
        """Re-anchor the expected HEAD after HAL itself committed/merged."""
        if getattr(self, "_run_baseline", None):
            self._run_baseline = {**self.git_snapshot(repo), "expected_head": self._git_head(repo)}

    def verify_git_state(self, repo: Path, expected_branch: str | None = None) -> bool:
        """A pass is void if HEAD moved in a way HAL did not perform.

        ``expected_branch`` lets a sandbox task verify against its throwaway
        branch instead of the base branch captured at pre-flight.
        """
        baseline = getattr(self, "_run_baseline", None)
        if not baseline:
            return True
        now = self.git_snapshot(repo)
        wanted_branch = expected_branch or baseline.get("branch")
        if now["branch"] != wanted_branch:
            self.refuse(
                f"the branch changed during the run ({wanted_branch} -> {now['branch']})."
            )
            return False
        expected = baseline.get("expected_head", baseline.get("head", ""))
        if expected_branch and expected_branch != baseline.get("branch"):
            # Sandbox branch: HEAD may legitimately be the sandbox tip HAL
            # created; only refuse when it moved off that branch tip.
            return True
        if now["head"] != expected:
            self.refuse(
                "HEAD moved to a commit HAL did not make; refusing the pass.",
                [f"expected {expected[:10]}", f"actual {now['head'][:10]}"],
            )
            reflog = self._git(repo, "reflog", "-n", "5")
            if reflog:
                self.cb.log("warn", "reflog:\n" + reflog)
            return False
        return True

    def _pause_due(self, idx: int) -> list[dict]:
        """Tasks still pending after this one, when the pause-between-tasks switch is on."""
        if not self.cfg.get("pause_between_tasks", False):
            return []
        return [task for task in self.tasks[idx + 1 :] if task.get("status") != "done"]

    def build_builder_prompt(
        self,
        task: dict,
        builder_contract: str,
        allowed: list[str],
        feedback: str = "",
    ) -> str:
        """System prompt, contract, scope, task, this task's plan, then the failures."""
        prefix = ""
        system_md = str(self.md_specs.get("system_builder", "") or "").strip()
        if system_md:
            prefix = f"=== SYSTEM (builder) ===\n{system_md}\n\n"
        prompt = (
            f"{prefix}{builder_contract}\n\n"
            f"ALLOWED WRITE SCOPE: {', '.join(allowed)}\n\n"
            f"TASK:\n{task['details']}\n"
        )
        plan = PlanStore(self.base_dir).text_for_task(task)
        if plan:
            prompt += f"\nPLAN (follow it; it is not optional guidance):\n{plan}\n"
        if feedback:
            prompt += f"\nPREVIOUS ROUND FAILED. FIX ONLY THESE VERIFIED ISSUES:\n{feedback}\n"
        return prompt

    def refuter_models(self) -> list[str]:
        """The blind refuter panel: one model unless refuter_models names several."""
        raw = str(self.cfg.get("refuter_models", "") or "").strip()
        models = [part.strip() for part in raw.split(",") if part.strip()]
        if not models:
            models = [str(self.cfg.get("auditor_model", "") or "").strip()]
        seen: list[str] = []
        for model in models:
            if model not in seen:
                seen.append(model)
        return seen

    def _refute_with_retry(
        self,
        repo: Path,
        rel_files: list[str],
        diff_scoped: bool,
        gate_artifact_json: str,
        model: str,
    ) -> tuple[bool, str, bool]:
        """(clean, detail, degraded) — one retry, then a transport failure counts as a veto."""
        for attempt in range(2):
            ok, out = self.run_blind_audit_on_files(
                repo, rel_files, diff_scoped=diff_scoped, gate_artifact_json=gate_artifact_json, model=model or None
            )
            degraded = "Auditor exited with" in out or "timed out" in out.lower()
            if not degraded:
                return ok, out, False
            self.cb.log("warn", f"refuter '{model or 'default'}' transport failure (attempt {attempt + 1}/2)")
        return False, out, True

    def run_refuter_panel(
        self,
        repo: Path,
        rel_files: list[str],
        diff_scoped: bool = False,
        gate_artifact_json: str = "",
    ) -> tuple[bool, str]:
        """Any-veto blind judgement: every model must return CLEAN, and failures count as defects."""
        models = self.refuter_models()
        started = time.perf_counter()
        try:
            if len(models) == 1:
                ok, out = self.run_blind_audit_on_files(
                    repo,
                    rel_files,
                    diff_scoped=diff_scoped,
                    gate_artifact_json=gate_artifact_json,
                    model=models[0] or None,
                )
                return ok, out
            verdicts: list[str] = []
            blocked = False
            degraded = False
            for model in models:
                ok, out, was_degraded = self._refute_with_retry(
                    repo, rel_files, diff_scoped, gate_artifact_json, model
                )
                degraded = degraded or was_degraded
                blocked = blocked or not ok
                label = model or "default"
                verdicts.append(f"[{label}] {'CLEAN' if ok else 'DEFECTS'}\n{out.strip()[:2000]}")
                self.cb.log(
                    "audit" if ok else "err",
                    f"refuter panel: {label} -> {'CLEAN' if ok else 'DEFECTS'}"
                    + (" (degraded: transport failure counted as veto)" if was_degraded else ""),
                )
            self.metrics["refuter_degraded"] = degraded
            self.metrics["refuter_models"] = len(models)
            self.emit_metrics()
            summary = "\n\n".join(verdicts)
            if degraded:
                summary += "\n\nPANEL DEGRADED: at least one refuter never answered; treated as a veto."
            if blocked:
                return False, "REFUTER PANEL (any-veto):\n\n" + summary
            return True, "CLEAN"
        finally:
            self.record_phase("refuter", time.perf_counter() - started)

    def run_verification_gate(
        self, repo: Path, code_files: list[str], arm_tag: str, task_title: str = ""
    ) -> tuple[bool, str]:
        latest_mtime = max(
            ((repo / name).stat().st_mtime for name in code_files if (repo / name).is_file()),
            default=0.0,
        )
        mode = str(self.cfg.get("gate_mode", DEFAULT_GATE) or DEFAULT_GATE)
        spec = gate_spec(mode)
        if spec is None or spec.run is None:
            return False, f"Unknown gate mode: {mode!r}. Pick one in Setup & Gate."
        return spec.run(self, repo, code_files, arm_tag, task_title, latest_mtime)

    def get_changed_entries(self, repo: Path) -> list[tuple[str, str]]:
        """(porcelain XY code, repo-relative path) per dirty path; renames report the destination."""
        _ok, entries = git_status(repo)
        return entries

    def _dirty_paths_with_sources(self, repo: Path) -> list[tuple[str, str, str]]:
        """(XY status, primary path, rename/copy source-or-empty) without stripping leading spaces."""
        proc = git_result(repo, "status", "--porcelain")
        if proc.returncode != 0:
            return []
        rows: list[tuple[str, str, str]] = []
        for line in (proc.stdout or "").splitlines():
            if len(line) <= 3:
                continue
            status = line[:2]
            raw = line[3:].strip()
            if " -> " in raw:
                src, dst = raw.split(" -> ", 1)
                rows.append((
                    status,
                    dst.strip().strip('"').replace("\\", "/"),
                    src.strip().strip('"').replace("\\", "/"),
                ))
            else:
                rows.append((status, raw.strip('"').replace("\\", "/"), ""))
        return rows

    def get_changed_files(self, repo: Path) -> list[str]:
        return _git_changed_files(repo)

    def _revert_path_to_head(self, repo: Path, rel_path: str) -> None:
        git_result(repo, "reset", "-q", "HEAD", "--", rel_path)
        in_head = git_result(repo, "cat-file", "-e", f"HEAD:{rel_path}").returncode == 0
        if in_head:
            git_result(repo, "checkout", "-q", "--", rel_path)
        else:
            git_result(repo, "clean", "-fdq", "--", rel_path)

    def _revert_jail_breaks(self, repo: Path, breaks: list[tuple[str, str, str]]) -> list[str]:
        """Undo builder edits outside the allowed folders; return paths still dirty.

        Handles untracked files/dirs (``??``), staged additions (``A ``), and
        renames/copies (restoring both source and destination to HEAD).
        """
        flagged: list[str] = []
        for status, path, source in breaks:
            flagged.append(path)
            if source:
                flagged.append(source)
            if status == "??":
                git_result(repo, "clean", "-fdq", "--", path)
            else:
                self._revert_path_to_head(repo, path)
                if source:
                    self._revert_path_to_head(repo, source)
        remaining = {
            p
            for _s, path, source in self._dirty_paths_with_sources(repo)
            for p in ((path, source) if source else (path,))
        }
        return [p for p in flagged if p in remaining]

    END_STATES = ("CONVERGED", "BLOCKED", "STOPPED", "ERROR", "IDLE")

    def run(self) -> str:
        """Public entry point: runs the pipeline, then notifies and applies the power action.

        Returns the final status string so headless callers can map it to an
        honest process exit code instead of always succeeding.
        """
        last = {"status": "IDLE"}
        original = self.cb
        self.cb = EngineCallbacks(
            log=original.log,
            status=lambda value: (last.__setitem__("status", value), original.status(value))[1],
            metrics=original.metrics,
            audit_tasks=original.audit_tasks,
            task_status=original.task_status,
            frame=original.frame,
        )
        try:
            self._pipeline()
        finally:
            self.cb = original
            status = last["status"] if last["status"] in self.END_STATES else "ERROR"
            self.final_status = status
            self._on_run_end(status)
        return status

    def _ledger_path(self, repo: Path) -> Path:
        configured = str(self.cfg.get("ledger_path", "") or "").strip()
        if configured:
            return Path(configured)
        return repo / "Documentation" / "audit" / "ledger.jsonl"

    def _git(self, repo: Path, *args: str) -> str:
        return git_text(repo, *args)

    def _record_audit_run(
        self,
        repo: Path,
        findings: list[dict],
        coverage: str,
        aborted: str = "",
        started_at: str = "",
        files_total: int = 0,
    ) -> str:
        """Write the run artifact (JSON + Markdown) and return its path, or "" on failure."""
        profile = self.profile or {}
        slug = str(profile.get("slug") or "profile")
        store = RunStore(self.base_dir)
        previous = store.latest(slug)
        previous_findings = list((previous or {}).get("findings") or [])
        annotated, resolved = compare_runs(previous_findings, findings)
        counts = {
            "total": len(annotated),
            "new": sum(1 for item in annotated if item.get("status") == "new"),
            "carried": sum(1 for item in annotated if item.get("status") == "carried"),
            "resolved": len(resolved),
        }
        run = {
            "id": new_run_id(),
            "profile": profile or {"name": "ad-hoc", "slug": slug},
            "repo": str(repo),
            "commit": self._git_head(repo),
            "branch": self._git(repo, "rev-parse", "--abbrev-ref", "HEAD"),
            "dirty": bool(self._git(repo, "status", "--porcelain")),
            "scope": str(self.cfg.get("allowed_folders", "")),
            "seeds": str(self.cfg.get("seeds", "")),
            "gate_mode": str(self.cfg.get("gate_mode", "")),
            "rubric_digest": rubric_digest(str(self.md_specs.get("auditor_md", ""))),
            "model": str(self.cfg.get("auditor_model", "") or ""),
            "started_at": started_at or "",
            "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "files_total": files_total,
            "coverage": coverage,
            "aborted": aborted,
            "findings": sort_findings(annotated),
            "resolved": sort_findings(resolved),
            "counts": counts,
            "timings": dict(self.timings),
            "concurrent_chat": bool(self.chat_busy()),
        }
        try:
            path = store.write(run)
        except OSError as exc:
            self.cb.log("warn", f"could not write the audit run artifact: {exc}")
            return ""
        self.cb.log(
            "ok",
            f"Audit run {run['id']}: {counts['total']} finding(s) "
            f"({counts['new']} new, {counts['carried']} carried, {counts['resolved']} resolved) "
            f"-> {path}",
        )
        self.metrics["audit_run"] = str(path)
        self.emit_metrics()
        return str(path)

    def _git_head(self, repo: Path) -> str:
        return git_head(repo)

    def _trend_markdown(self, limit: int = 25) -> str:
        return render_trend_md(
            load_points(history_path(self.base_dir)),
            profile=str(self.profile.get("name", "")),
            limit=limit,
        )

    def _sync_ledger_markdown(self, repo: Path) -> None:
        """The repo ledger carries the trend table, so it stays true after a failed attempt too."""
        if not self.cfg.get("ledger_enabled", True):
            return
        try:
            Ledger(self._ledger_path(repo)).sync_markdown(trend_md=self._trend_markdown())
        except OSError as exc:
            self.cb.log("warn", f"ledger markdown failed: {exc}")

    def _record_gate_point(
        self,
        repo: Path,
        *,
        arm: str,
        gate_mode: str,
        passed: bool,
        summary: dict | None,
        target_phase: str = "",
        task_title: str = "",
    ) -> None:
        """Book this attempt in the trend history: the sparkline shows the run, this shows the profile."""
        if not self.cfg.get("gate_history", True):
            return
        summary = summary if isinstance(summary, dict) else {}
        seeds = summary.get("seeds")
        p50 = opt_float(summary.get("p50_ms", summary.get("median_ms")))
        point = GatePoint(
            profile=str(self.profile.get("name", "")),
            mode=self.mode,
            task=task_title,
            arm=arm,
            commit=self._git_head(repo),
            gate_mode=gate_mode,
            target_phase=target_phase,
            passed=bool(passed),
            p50_ms=p50,
            p99_ms=opt_float(summary.get("p99_ms")),
            seeds=dict(seeds) if isinstance(seeds, dict) else {},
            artifact_count=len(summary.get("artifacts") or []),
            concurrent_chat=bool(self.chat_busy()),
        )
        path = history_path(self.base_dir)
        try:
            written = append_point(path, point)
        except OSError as exc:
            self.cb.log("warn", f"gate trend write failed: {exc}")
            return
        if written:
            p50_label = f"{p50:.2f} ms" if p50 is not None else "-"
            p99_label = f"{point.p99_ms:.2f} ms" if point.p99_ms is not None else "-"
            self.cb.log(
                "sys",
                f"Gate trend: {'PASS' if passed else 'FAIL'} "
                f"p50={p50_label} p99={p99_label} -> {path.name}",
            )
        self._sync_ledger_markdown(repo)

    def _record_ledger(self, task: dict, commit: str = "", artifacts: list[str] | None = None) -> None:
        if not self.cfg.get("ledger_enabled", True):
            return
        repo = Path(self.cfg.get("repo_path", "."))
        ledger = Ledger(self._ledger_path(repo))
        entry = LedgerEntry(
            task=str(task.get("title", "untitled")),
            commit=commit or self._git_head(repo),
            severity=str(task.get("severity", "")),
            mode=self.mode,
            verdict="CLEAN",
            before_ms=self.metrics.get("baseline_ms"),
            after_ms=self.metrics.get("latest_ms"),
            artifacts=list(artifacts or []),
        )
        try:
            written = ledger.append(entry)
            ledger.sync_markdown(trend_md=self._trend_markdown())
        except OSError as exc:
            self.cb.log("warn", f"ledger write failed: {exc}")
            return
        self.cb.log(
            "ok" if written else "sys",
            f"Ledger {'recorded' if written else 'already had'} task '{entry.task[:40]}'.",
        )

    def _notify(self, event: str, detail: str = "") -> None:
        if not self.cfg.get("notify_enabled", True):
            return
        topic = str(self.cfg.get("ntfy_topic", "") or "")
        notifier = Notifier(
            topic,
            quiet_hours=str(self.cfg.get("ntfy_quiet_hours", "") or ""),
            retries=int(self.cfg.get("ntfy_retries", 2) or 0),
            base_url=str(self.cfg.get("ntfy_server", "") or ""),
            title=str(self.cfg.get("ntfy_title", "") or "HAL-1000"),
            priority=str(self.cfg.get("ntfy_priority", "") or ""),
            tags=str(self.cfg.get("ntfy_tags", "") or ""),
        )
        if not notifier.enabled:
            return
        note = Notification(
            event=event,
            detail=detail,
            median_ms=self.metrics.get("latest_ms"),
        )
        notifier.send(note)

    def _on_run_end(self, status: str) -> None:
        self._notify(status, detail=f"round {self.metrics.get('round', 'n/a')}")
        action = str(self.cfg.get("power_action", "none") or "none")
        if action.lower() == "none" or not self.cfg.get("sleep_armed", False):
            return
        if status not in ("CONVERGED", "BLOCKED", "STOPPED", "ERROR"):
            return
        repo = Path(self.cfg.get("repo_path", "."))
        pending = sum(
            1
            for task in self.tasks
            if task.get("status") == "pending" and task.get("enabled", True)
        )
        dirty: list[str] = []
        if repo.is_dir():
            dirty = self.get_changed_files(repo)
        ok, why = guards_ok(
            action, active_proc=self.active_proc, pending_tasks=pending, dirty_files=dirty
        )
        if not ok:
            self.cb.log("warn", f"power action skipped: {why}")
            return
        countdown = int(self.cfg.get("sleep_countdown", 60) or 0)
        for remaining in range(countdown, 0, -1):
            if self.stop_requested:
                self.cb.log("warn", "power action cancelled by Stop.")
                return
            if remaining % 10 == 0 or remaining <= 5:
                self.cb.log("sys", f"{action} in {remaining}s (Stop cancels).")
            time.sleep(1)
        performed, message = perform(
            action,
            override=str(self.cfg.get("power_action_command", "") or ""),
            dry_run=bool(self.cfg.get("power_dry_run", False)),
        )
        self.cb.log("ok" if performed else "err", message)

    def _task_dependencies_met(self, task: dict) -> tuple[bool, str]:
        """``depends_on`` gates a task on named predecessors being done."""
        depends = task.get("depends_on") or []
        if not depends:
            return True, ""
        by_name: dict[str, dict] = {}
        for other in self.tasks:
            if isinstance(other, dict):
                for key in ("id", "title"):
                    value = str(other.get(key) or "").strip()
                    if value:
                        by_name[value] = other
        for dep in depends:
            dep_text = str(dep).strip()
            target = by_name.get(dep_text)
            if target is None:
                return False, f"depends_on {dep_text!r} matches no queued task"
            if str(target.get("status") or "") != "done":
                return False, (
                    f"depends_on {dep_text!r} is not done (status={target.get('status') or 'pending'}); "
                    "enable/finish it first or start from a later queue"
                )
        return True, ""

    def _pipeline(self) -> None:
        # Validate the whole queue and gate config before a single file is
        # edited: a malformed task used to fail mid-grind, after earlier
        # tasks had already committed.
        problems = validate_all(self.cfg, self.tasks if self.mode != "audit" else [])
        if problems:
            for problem in problems:
                self.cb.log("err", f"REFUSED (validation): {problem}")
            self.cb.status("ERROR")
            return
        repo = Path(self.cfg.get("repo_path", "")).resolve()
        if not repo.is_dir():
            self.cb.log("err", f"Invalid repo path: {repo}")
            self.cb.status("ERROR")
            return

        if self.mode == "audit":
            self.cb.status("AUDITING")
            self.audit_result = None
            files = self.collect_folder_files(repo)
            if not files:
                self.cb.log("err", "No source files found in your allowed folders.")
                self.cb.status("IDLE")
                return
            ok, report = self.run_blind_audit_on_files(repo, files, diff_scoped=False)
            if ok:
                self.cb.log("ok", "Blind audit returned CLEAN! Zero defects found.")
                self.audit_result = {"clean": True, "findings": 0}
                self.cb.audit_tasks([])
            else:
                parsed, meta = parse_findings_report(report, repo)
                self.audit_result = {
                    "clean": False,
                    "findings": len(parsed),
                    "dropped": int(meta.get("dropped", 0) or 0),
                }
                self.metrics["bugs_found"] = len(parsed)
                self.emit_metrics()
                self.cb.log(
                    "audit",
                    f"Extracted {len(parsed)} task(s) into AUDIT_QUEUE "
                    f"({meta['format']} format, {meta['dropped']} dropped as unverifiable).",
                )
                for reason in meta["reasons"][:5]:
                    self.cb.log("warn", f"Dropped finding — {reason}")
                self.cb.audit_tasks(parsed)
            self.cb.status("IDLE")
            return

        dirty_start = self.get_changed_files(repo)
        if dirty_start and self.cfg.get("require_clean_tree", True):
            self.cb.log(
                "err",
                f"PRE-FLIGHT BLOCKED: Working tree is dirty ({', '.join(dirty_start[:5])}). "
                "Commit or stash uncommitted work (e.g. P2) before grinding so DLLs aren't contaminated.",
            )
            self.cb.status("DIRTY TREE")
            return

        if not self.verify_gate_trust("pre-flight"):
            self.cb.status("REFUSED")
            return
        self._run_baseline = {**self.git_snapshot(repo), "expected_head": self._git_head(repo)}

        self.cb.status("GRINDING")
        allowed = self.get_allowed_folders()
        max_rounds = round_limit(self.cfg)
        builder_contract = self.md_specs.get("builder_md", "").strip()

        base_repo = repo
        sandbox: WorktreeSandbox | None = None
        if self.cfg.get("sandbox_worktree", False):
            for note in prune_stale(base_repo, self.base_dir):
                self.cb.log("warn", f"Removed a stale sandbox: {note}")

        for idx, task in enumerate(self.tasks):
            if self.stop_requested:
                break
            if task.get("status") == "done":
                continue
            if task.get("enabled", True) is False:
                continue
            deps_ok, deps_why = self._task_dependencies_met(task)
            if not deps_ok:
                self.cb.log("err", f"Task #{idx + 1} ({task.get('title', '?')}) skipped: {deps_why}")
                self.cb.task_status(idx, "failed")
                self.cb.status("STOPPED")
                return
            task_gate = str(task.get("gate_profile") or "").strip()
            if task_gate and task_gate != str(self.cfg.get("gate_mode", "") or ""):
                self.cb.log(
                    "err",
                    f"Task #{idx + 1} ({task.get('title', '?')}) names gate_profile {task_gate!r} "
                    f"but the active gate is {self.cfg.get('gate_mode')!r}; refusing to measure it "
                    "with the wrong gate instead of silently ignoring the field.",
                )
                self.cb.task_status(idx, "failed")
                self.cb.status("STOPPED")
                return

            repo = base_repo
            sandbox = None
            if self.cfg.get("sandbox_worktree", False):
                sandbox = self._open_sandbox(base_repo, task)
                if sandbox is None:
                    self.cb.task_status(idx, "failed")
                    continue
                repo = sandbox.path

            self.cb.task_status(idx, "running")
            self.cb.log("sys", f"=== Starting Task #{idx + 1}: {task['title']} ===")
            feedback = ""
            passed = False

            for rnd in range(1, max_rounds + 1):
                if self.stop_requested:
                    break

                fast_model = self.cfg.get("builder_model", "").strip()
                heavy_model = self.cfg.get("escalation_model", "").strip()
                use_heavy = rnd >= 3 and bool(heavy_model)
                active_builder = heavy_model if use_heavy else fast_model
                tier_label = f"R{rnd} {'HEAVY' if use_heavy else 'FAST'}"

                self.metrics["round"] = f"{rnd} / {max_rounds}"
                self.metrics["model_tier"] = tier_label
                self.emit_metrics()
                self.cb.log(
                    "sys",
                    f"--- Task #{idx + 1} | Round {rnd}/{max_rounds} | Model: {active_builder or 'default'} ({tier_label}) ---",
                )

                # Static-First Prefix-Cache Alignment
                prompt = self.build_builder_prompt(task, builder_contract, allowed, feedback)

                started = time.perf_counter()
                result = self.run_agent("builder", prompt, model=active_builder or None, repo=repo)
                self.record_phase("builder", time.perf_counter() - started)
                out = result.text
                if "BLOCKED:" in out:
                    self.refuse("the builder reported it cannot proceed inside the allowed scope.")
                    self.cb.log("warn", "Builder triggered legal BLOCKED escape hatch.")
                    self.cb.task_status(idx, "blocked")
                    self.cb.status("BLOCKED")
                    return

                dirty_rows = self._dirty_paths_with_sources(repo)
                changed = [path for _status, path, _src in dirty_rows]

                def _in_jail(rel_path: str) -> bool:
                    return any(rel_path == a or rel_path.startswith(a + "/") for a in allowed)

                jail_breaks = [
                    (status, path, source)
                    for status, path, source in dirty_rows
                    if not _in_jail(path) or (source and not _in_jail(source))
                ]
                if jail_breaks:
                    self.metrics["blocks"] += 1
                    self.emit_metrics()
                    remaining = self._revert_jail_breaks(repo, jail_breaks)
                    break_paths = [
                        (source if (source and not _in_jail(source)) else f)
                        for _status, f, source in jail_breaks
                    ]
                    if remaining:
                        feedback = (
                            "JAIL VIOLATION: edits outside allowed scope could not be reverted: "
                            + ", ".join(remaining)
                        )
                        self.refuse("the builder edited outside the allowed scope.", break_paths)
                    else:
                        feedback = (
                            f"JAIL VIOLATION: Reverted illegal edits outside allowed scope: {', '.join(break_paths)}"
                        )
                        self.refuse(
                            "the builder edited outside the allowed scope; HAL reverted those files.",
                            break_paths,
                        )
                    self.cb.log("err", feedback)
                    continue

                code_files = [f for f in changed if f.endswith(CODE_EXTS)]
                if not code_files:
                    feedback = "No source files inside allowed folders were modified."
                    self.cb.log("warn", feedback)
                    continue

                if self.cfg.get("enable_crlf_guard", True):
                    for cf in code_files:
                        chosen, lf_c, crlf_c = normalize_file_to_head(repo, cf)
                        self.cb.log("sys", f"CRLF guard {cf}: kept {chosen} (LF={lf_c}, CRLF={crlf_c})")

                arm_tag = f"task{idx + 1}_r{rnd}_{int(time.time())}"
                _gate_started = time.perf_counter()
                bench_ok, bench_out = self.run_verification_gate(
                    repo, code_files, arm_tag, task_title=str(task.get("title", ""))
                )
                self.record_phase("gate", time.perf_counter() - _gate_started)
                if not bench_ok:
                    feedback = f"VERIFICATION GATE FAILED:\n{bench_out}"
                    self.cb.log("err", "Gate 1 (Build/Benchmark) FAILED. Bouncing back to builder.")
                    continue
                self.cb.log("ok", "Gate 1 (Build/Benchmark) PASSED.")

                use_diff_scope = self.cfg.get("diff_scoped_audit", True)
                audit_ok, audit_out = self.run_refuter_panel(
                    repo, code_files, diff_scoped=use_diff_scope, gate_artifact_json=bench_out
                )
                if not audit_ok:
                    feedback = f"BLIND REFUTER/AUDIT FAILED:\n{audit_out}"
                    self.cb.log("err", "Gate 2 (Blind Audit) FAILED. Bouncing back to builder.")
                    continue

                if use_diff_scope and self.cfg.get("full_confirm_pass", False):
                    self.cb.log("audit", "Diff-scoped pass CLEAN; running final full-file confirmation...")
                    full_ok, full_out = self.run_refuter_panel(
                        repo, code_files, diff_scoped=False, gate_artifact_json=bench_out
                    )
                    if not full_ok:
                        feedback = f"FINAL FULL-FILE CONFIRMATION FAILED:\n{full_out}"
                        self.cb.log("err", "Full-file confirmation FAILED. Bouncing back to builder.")
                        continue

                self.cb.log("ok", f"Gate 2 (Blind Refuter) CLEAN! Task #{idx + 1} converged.")
                if not self.verify_gate_trust("artifact"):
                    self.cb.task_status(idx, "failed")
                    self.cb.status("REFUSED")
                    return
                if not self.verify_git_state(repo, expected_branch=sandbox.branch if sandbox is not None else None):
                    self.cb.task_status(idx, "failed")
                    self.cb.status("REFUSED")
                    return
                if self.cfg.get("auto_commit"):
                    add_proc = git_result(repo, "add", *code_files)
                    msg = f"hal-opt: {task['title'][:58]} (median {self.metrics['latest_ms'] or 0:.2f}ms)"
                    commit_proc = (
                        git_result(repo, "commit", "-m", msg)
                        if add_proc.returncode == 0
                        else add_proc
                    )
                    if commit_proc.returncode == 0:
                        self.cb.log("ok", f"Checkpoint committed for Task #{idx + 1}.")
                        self._refresh_baseline(repo)
                    else:
                        detail = (
                            commit_proc.stderr or commit_proc.stdout or f"exit {commit_proc.returncode}"
                        ).strip()
                        self.cb.log("warn", f"Checkpoint commit failed for Task #{idx + 1}: {detail}")

                if sandbox is not None:
                    if sandbox.commit_count() == 0 and sandbox.changed_files():
                        sandbox.commit(f"hal-opt: {task['title'][:58]}")
                    if self.cfg.get("auto_commit"):
                        merged, detail = sandbox.merge_into_base()
                        if merged:
                            self.cb.log("ok", f"Sandbox merged into {sandbox.base_branch}.")
                            self._refresh_baseline(base_repo)
                            sandbox.remove()
                        else:
                            self.cb.log("err", f"Sandbox merge failed: {detail}. Worktree kept at {sandbox.path}")
                            self.cb.task_status(idx, "failed")
                            self.cb.status("STOPPED")
                            return
                    else:
                        self.cb.log(
                            "sys",
                            f"auto-commit off: this task's diff is in {sandbox.path} (branch {sandbox.branch}).",
                        )
                    sandbox = None

                self._record_ledger(task, artifacts=[f"Artifacts/audit/{arm_tag}/gate_summary.json"])
                passed = True
                self.metrics["bugs_fixed"] += 1
                self.emit_metrics()
                self.cb.task_status(idx, "done")
                break

            if not passed:
                if sandbox is not None:
                    sandbox.remove()
                    sandbox = None
                self.cb.task_status(idx, "failed")
                self.cb.log(
                    "err", f"Task #{idx + 1} did not converge in {max_rounds} rounds. Stopping queue."
                )
                self.cb.status("STOPPED")
                return

            remaining = self._pause_due(idx)
            if remaining:
                self.cb.log(
                    "sys",
                    f"PAUSED after Task #{idx + 1}: {len(remaining)} task(s) left. "
                    "Press Grind Queue to continue.",
                )
                self.cb.status("PAUSED")
                return

        if sandbox is not None:
            sandbox.remove()
        self.cb.status("CONVERGED" if not self.stop_requested else "STOPPED")
