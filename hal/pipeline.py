"""Intent → audit → plan → loop, as artifacts and as a state machine (no Qt).

Agents are read-only, so HAL writes every file here: the intent the audit must answer, the findings
it produced, the plan and queue the loop consumes. One run is one folder, and every artifact in it
shares a stamp, which is what lets a delta audit diff by finding id instead of by prose.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path

from hal.findings import parse_findings_report

RUNS_DIRNAME = "runs"
KEEP_RUNS = 20
STAGES = ("IDLE", "AUDITING", "PLANNING", "LOOPING")
STEP_LABELS = ("Intent", "Audit", "Plan", "Loop")
STEP_OF_STAGE = {"IDLE": 0, "AUDITING": 1, "PLANNING": 2, "LOOPING": 3}
TRANCHE_KINDS = ("core", "optional")
DEFAULT_ROUNDS = 5
MAX_ROUNDS = 10
SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", "runs", "workspaces", ".godot"}


@dataclass(frozen=True)
class RunPaths:
    """One run folder: every artifact of one intent → audit → plan pass."""

    root: Path

    @property
    def stamp(self) -> str:
        return self.root.name

    @property
    def intent(self) -> Path:
        return self.root / "INTENT.md"

    @property
    def findings_json(self) -> Path:
        return self.root / "findings.json"

    @property
    def findings_md(self) -> Path:
        return self.root / "AUDIT_FINDINGS.md"

    @property
    def plan_md(self) -> Path:
        return self.root / "AUDIT_PLAN.md"

    @property
    def queue_json(self) -> Path:
        return self.root / "AUDIT_QUEUE.json"

    def exists(self) -> bool:
        return self.root.is_dir()


def runs_dir(workspace_root: Path | str) -> Path:
    return Path(workspace_root) / RUNS_DIRNAME


def new_run(workspace_root: Path | str, stamp: str | None = None) -> RunPaths:
    """Create a run folder and keep the newest KEEP_RUNS of them."""
    folder = runs_dir(workspace_root)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = stamp or time.strftime("%Y%m%d-%H%M%S", time.localtime())
    run = RunPaths(folder / stamp)
    run.root.mkdir(parents=True, exist_ok=True)
    for stale in sorted(folder.iterdir())[:-KEEP_RUNS]:
        if stale.is_dir() and stale != run.root:
            for child in sorted(stale.rglob("*"), reverse=True):
                try:
                    child.unlink() if child.is_file() else child.rmdir()
                except OSError:
                    break
            try:
                stale.rmdir()
            except OSError:
                pass
    return run


def latest_run(workspace_root: Path | str) -> RunPaths | None:
    folder = runs_dir(workspace_root)
    try:
        folders = sorted(path for path in folder.iterdir() if path.is_dir())
    except OSError:
        return None
    return RunPaths(folders[-1]) if folders else None


# -- intent --------------------------------------------------------------------
def write_intent(run: RunPaths, text: str) -> Path:
    run.root.mkdir(parents=True, exist_ok=True)
    run.intent.write_text((text or "").strip() + "\n", encoding="utf-8")
    return run.intent


def read_intent(run: RunPaths) -> str:
    try:
        return run.intent.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


# -- findings ------------------------------------------------------------------
def finding_id(finding: dict) -> str:
    """Stable across runs: severity, location and title decide identity, not the wording."""
    parts = "|".join(
        [
            str(finding.get("severity") or "").upper(),
            str(finding.get("location") or finding.get("file") or ""),
            str(finding.get("title") or ""),
        ]
    )
    return hashlib.sha1(parts.encode("utf-8")).hexdigest()[:12]


def with_ids(findings: list[dict]) -> list[dict]:
    for finding in findings:
        finding["id"] = finding_id(finding)
    return findings


def parse_findings(reply: str, repo: Path | None = None) -> tuple[list[dict], dict]:
    findings, meta = parse_findings_report(reply, repo)
    return with_ids(findings), meta


def write_findings(run: RunPaths, findings: list[dict], meta: dict | None = None) -> tuple[Path, Path]:
    run.root.mkdir(parents=True, exist_ok=True)
    payload = {
        "stamp": run.stamp,
        "intent": read_intent(run),
        "created": time.time(),
        "meta": dict(meta or {}),
        "findings": findings,
    }
    run.findings_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    run.findings_md.write_text(render_findings_md(payload), encoding="utf-8")
    return run.findings_json, run.findings_md


def read_findings(run: RunPaths) -> list[dict]:
    try:
        payload = json.loads(run.findings_json.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = payload.get("findings") if isinstance(payload, dict) else None
    return list(rows or [])


def render_findings_md(payload: dict) -> str:
    findings = list(payload.get("findings") or [])
    intent = str(payload.get("intent") or "").strip() or "(no intent recorded)"
    meta = payload.get("meta") or {}
    lines = [
        "# Audit findings",
        "",
        f"Run: `{payload.get('stamp', '?')}`",
        "",
        "## Intent",
        "",
        intent,
        "",
        f"## Findings ({len(findings)})",
        "",
    ]
    if not findings:
        lines.append("No verified findings. The audit reported CLEAN or nothing survived verification.")
    else:
        lines += ["| id | severity | location | title |", "|---|---|---|---|"]
        for finding in findings:
            lines.append(
                "| `{id}` | {severity} | `{location}` | {title} |".format(
                    id=finding.get("id", ""),
                    severity=str(finding.get("severity") or "").upper(),
                    location=str(finding.get("location") or finding.get("file") or ""),
                    title=str(finding.get("title") or "").replace("|", "\\|"),
                )
            )
        for finding in findings:
            lines += [
                "",
                f"### `{finding.get('id', '')}` {finding.get('title', '')}",
                "",
                f"- Severity: {str(finding.get('severity') or '').upper()}",
                f"- Location: `{finding.get('location') or finding.get('file') or ''}`",
            ]
            if finding.get("evidence"):
                lines += ["", "Verbatim:", "", "```", str(finding["evidence"]), "```"]
            if finding.get("failure_mode"):
                lines += ["", f"Failure mode: {finding['failure_mode']}"]
            if finding.get("fix"):
                lines += ["", f"Fix: {finding['fix']}"]
    if meta.get("dropped"):
        lines += ["", f"Dropped by verification: {meta.get('dropped')}"]
        for reason in list(meta.get("reasons") or [])[:10]:
            lines.append(f"- {reason}")
    return "\n".join(lines) + "\n"


# -- plan and queue -------------------------------------------------------------
def parse_plan(reply: str) -> tuple[dict, list[str]]:
    """The planner answers with markdown plus one JSON block holding core/optional tranches."""
    from hal.findings import extract_json_block

    text = (reply or "").strip()
    errors: list[str] = []
    payload = extract_json_block(text)
    if not isinstance(payload, dict):
        return {}, ["no JSON block found: the plan must carry a {\"core\": [...], \"optional\": [...]} block"]
    tranches: dict[str, list[dict]] = {}
    for kind in TRANCHE_KINDS:
        rows = payload.get(kind)
        if rows is None:
            rows = []
        if not isinstance(rows, list):
            errors.append(f"'{kind}' must be a list")
            continue
        cleaned = []
        for row in rows:
            if not isinstance(row, dict) or not str(row.get("title") or "").strip():
                errors.append(f"a {kind} tranche has no title")
                continue
            cleaned.append(row)
        tranches[kind] = cleaned
    if not tranches.get("core"):
        errors.append("no core tranches: the loop has nothing it may start")
    if len(tranches.get("core") or []) > 3:
        errors.append("more than 3 core tranches: keep three and move the rest to optional")
    if len(tranches.get("optional") or []) > 6:
        errors.append("more than 6 optional tranches")
    return tranches, errors


def build_plan_prompt(intent: str, findings: list[dict], facts: dict | None = None) -> str:
    """One read-only planner turn: core work first, optional work parked, machine-readable queue."""
    rows = []
    for finding in findings[:40]:
        lines = [
            f"- id: {finding.get('id', '?')}",
            f"  severity: {str(finding.get('severity') or '').upper()}",
            f"  location: {finding.get('location') or finding.get('file') or '?'}",
            f"  title: {finding.get('title') or ''}",
        ]
        if finding.get("fix"):
            lines.append(f"  fix: {finding['fix']}")
        rows.append("\n".join(lines))
    fact_lines = "\n".join(
        f"- {key}: {value or '(not configured)'}" for key, value in (facts or {}).items()
    )
    marker = "```"
    return "\n\n".join(
        [
            "You are planning repairs for this repository after an adversarial audit. You cannot edit "
            "files: HAL writes the plan you return.",
            "=== INTENT ===\n" + (intent.strip() or "(none recorded)"),
            "=== FINDINGS ===\n" + ("\n".join(rows) if rows else "(no findings)"),
            "=== FACTS ===\n" + (fact_lines or "(none)"),
            "=== WHAT TO RETURN ===\n"
            "First a short Markdown plan: why these three first, what order, what could regress.\n"
            f"Then exactly one fenced {marker}json block:\n"
            '{"core": [3 tranches], "optional": [0-6 tranches]}\n'
            "Each tranche is an object with: title (required), severity, summary, target_files (list), "
            "gate_profile (string), acceptance (list of checkable lines), depends_on (list of titles).\n"
            "Three core tranches at most: the loop starts on those. Optional work is parked until a "
            "human enables it, so put speculative refactors there, never in core.",
        ]
    )


def merge_queue(tasks: list[dict], incoming: list[dict]) -> tuple[list[dict], int]:
    """Append plan tranches that the queue does not already hold, by tranche id."""
    existing = {str(task.get("id") or "") for task in tasks}
    added = 0
    merged = list(tasks)
    for task in incoming:
        if str(task.get("id") or "") in existing:
            continue
        merged.append(task)
        existing.add(str(task.get("id") or ""))
        added += 1
    return merged, added


def plan_queue(tranches: dict) -> list[dict]:
    """Queue entries: core enabled, optional parked until the Plan page toggles them."""
    tasks: list[dict] = []
    for kind in TRANCHE_KINDS:
        for index, row in enumerate(tranches.get(kind) or [], start=1):
            targets = [str(item) for item in (row.get("target_files") or []) if str(item).strip()]
            acceptance = [str(item) for item in (row.get("acceptance") or []) if str(item).strip()]
            depends = [str(item) for item in (row.get("depends_on") or []) if str(item).strip()]
            details = "\n".join(
                part
                for part in (
                    str(row.get("summary") or row.get("details") or "").strip(),
                    "ACCEPTANCE:\n" + "\n".join(f"- {line}" for line in acceptance) if acceptance else "",
                    "TARGETS: " + ", ".join(targets) if targets else "",
                )
                if part
            )
            tasks.append(
                {
                    "id": f"{kind}-{index}",
                    "tranche": kind,
                    "enabled": kind == "core",
                    "severity": str(row.get("severity") or "HIGH").upper(),
                    "title": str(row.get("title") or "").strip(),
                    "details": details,
                    "file": targets[0] if targets else "",
                    "target_files": targets,
                    "gate_profile": str(row.get("gate_profile") or "").strip(),
                    "acceptance": acceptance,
                    "depends_on": depends,
                    "status": "pending",
                    "source": "plan",
                }
            )
    return tasks


def render_plan_md(run: RunPaths, tranches: dict, notes: str = "") -> str:
    lines = ["# Action plan", "", f"Run: `{run.stamp}`", "", "## Core tranches (3)", ""]
    for index, row in enumerate(tranches.get("core") or [], start=1):
        lines += [f"### core-{index} — {row.get('title', '')}", ""]
        for key in ("severity", "summary", "gate_profile"):
            if row.get(key):
                lines.append(f"- {key}: {row[key]}")
        for target in row.get("target_files") or []:
            lines.append(f"- target: `{target}`")
        for line in row.get("acceptance") or []:
            lines.append(f"- acceptance: {line}")
        lines.append("")
    lines += ["## Optional tranches", ""]
    if not tranches.get("optional"):
        lines.append("None proposed.")
    for index, row in enumerate(tranches.get("optional") or [], start=1):
        lines += [f"### optional-{index} — {row.get('title', '')}", ""]
        for key in ("severity", "summary"):
            if row.get(key):
                lines.append(f"- {key}: {row[key]}")
        lines.append("")
    if notes.strip():
        lines += ["## Planner notes", "", notes.strip(), ""]
    return "\n".join(lines) + "\n"


def write_plan(run: RunPaths, reply: str, notes: str = "") -> tuple[Path, Path, list[dict]]:
    tranches, deps = parse_plan(reply)
    if deps:
        # A plan that cannot be parsed must not become a queue the loop silently starts.
        raise ValueError("; ".join(deps))
    run.root.mkdir(parents=True, exist_ok=True)
    run.plan_md.write_text(render_plan_md(run, tranches, notes), encoding="utf-8")
    tasks = plan_queue(tranches)
    run.queue_json.write_text(json.dumps(tasks, indent=2, ensure_ascii=False), encoding="utf-8")
    return run.plan_md, run.queue_json, tasks


# -- rounds and delta audits ----------------------------------------------------
def step_for_stage(stage: str) -> int:
    return STEP_OF_STAGE.get(str(stage or "").strip().upper(), 0)


def step_for_artifacts(has_findings: bool, has_plan: bool, has_enabled: bool) -> int:
    """Where a restart lands: artifacts outlive the process, the stage does not."""
    if has_enabled:
        return 3
    if has_plan:
        return 2
    if has_findings:
        return 1
    return 0


def is_enabled(task: dict) -> bool:
    """Manual tasks predate tranches and carry no flag: absent means run me."""
    return isinstance(task, dict) and task.get("enabled") is not False


def core_tasks(tasks: list[dict]) -> list[dict]:
    return [
        task
        for task in tasks
        if isinstance(task, dict) and str(task.get("tranche") or "core") == "core"
    ]


def optional_tasks(tasks: list[dict]) -> list[dict]:
    return [task for task in tasks if isinstance(task, dict) and str(task.get("tranche") or "") == "optional"]


def round_limit(cfg: dict) -> int:
    raw = cfg.get("max_rounds", DEFAULT_ROUNDS)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_ROUNDS
    return max(1, min(MAX_ROUNDS, value))


def changed_files(repo: Path | str, since: float, limit: int = 200) -> list[Path]:
    """Files touched after `since`, skipping folders whose churn is noise."""
    repo = Path(repo)
    changed: list[Path] = []
    if not repo.is_dir():
        return changed
    for path in repo.rglob("*"):
        if len(changed) >= limit:
            break
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        try:
            if path.is_file() and path.stat().st_mtime > since:
                changed.append(path)
        except OSError:
            continue
    return changed


class PipelineError(RuntimeError):
    """A stage transition that the current state does not allow."""


class PipelineState:
    """IDLE → AUDITING → PLANNING → LOOPING, one instance per workspace context."""

    def __init__(self) -> None:
        self.stage = "IDLE"
        self.error = ""

    def can(self, target: str) -> tuple[bool, str]:
        if target not in STAGES:
            return False, f"unknown stage '{target}'"
        if target == "AUDITING":
            return (False, "a loop is running: stop it before auditing") if self.stage == "LOOPING" else (True, "")
        if target == "PLANNING":
            if self.stage != "AUDITING":
                return False, "run an audit first"
            return True, ""
        if target == "LOOPING":
            if self.stage != "PLANNING":
                return False, "produce a plan before looping"
            return True, ""
        return True, ""

    def enter(self, target: str) -> None:
        ok, why = self.can(target)
        if not ok:
            raise PipelineError(why)
        self.stage = target
        self.error = ""

    def fail(self, message: str) -> None:
        self.stage = "IDLE"
        self.error = str(message or "failed")

    def reset(self) -> None:
        self.stage = "IDLE"
        self.error = ""

    def as_dict(self) -> dict:
        return {"stage": self.stage, "error": self.error}
