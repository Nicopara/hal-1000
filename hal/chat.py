"""Conversational reviewer over a read-only ACP agent (no Qt).

The chat is an advisor, not an editor: it can inspect the repo and argue, and its only output is
prose plus a proposed task. Writes are denied at the ACP permission layer and re-checked against
the git tree after every turn, because the whole value of HAL is that prose cannot
land a commit.
"""

from __future__ import annotations

import difflib
import hashlib
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .acp import AcpError, AcpSession, make_readonly_policy
from .backends import Backend, resolve_chat_backend
from .gitutil import git_result, git_text
from .providers import ProviderResult
from .storage import atomic_write_json, atomic_write_text

MAX_SNAPSHOT_BYTES = 8 * 1024 * 1024


def _parse_porcelain_z(text: str) -> list[tuple[str, str]]:
    """Parse ``git status --porcelain -z`` output.

    Records are NUL-terminated ``XY <path>``; rename/copy records carry a
    second NUL-terminated field holding the *source* path, which a naive
    split misreads as its own entry. Destination is what matters here.
    """
    entries: list[tuple[str, str]] = []
    tokens = [token for token in (text or "").split("\0")]
    index = 0
    while index < len(tokens):
        entry = tokens[index]
        index += 1
        if len(entry) < 4:
            continue
        state, relative = entry[:2], entry[3:]
        if not relative:
            continue
        if "R" in state or "C" in state:
            # Next token is the source path; consume and discard it.
            index += 1
        entries.append((state, relative))
    return entries

DEFAULT_MAX_TURNS = 40
CHARS_PER_TOKEN = 4
IMAGE_TOKENS = 1600
DEFAULT_ATTACH_LIMIT = 24
IGNORED_PARTS = {".git", ".godot", "bin", "obj", "__pycache__", "node_modules", ".venv", ".idea"}
TEXT_SUFFIXES = {
    ".cs", ".gd", ".py", ".md", ".json", ".jsonl", ".txt", ".cfg", ".csproj", ".sln",
    ".gdshader", ".shader", ".hlsl", ".yml", ".yaml", ".toml", ".tscn", ".tres",
}


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // CHARS_PER_TOKEN)


@dataclass
class Attachment:
    path: Path
    text: str
    tokens: int
    note: str = ""


@dataclass
class TurnPlan:
    prompt: str
    attachments: list[Attachment] = field(default_factory=list)
    images: list[Path] = field(default_factory=list)
    tokens: int = 0

    def summary(self) -> str:
        files = len(self.attachments)
        images = len(self.images)
        return f"{files} file(s), {images} frame(s), ~{self.tokens:,} tokens"


def is_texty(path: Path) -> bool:
    return path.suffix.lower() in TEXT_SUFFIXES


def collect_files(paths: list[Path], limit: int = DEFAULT_ATTACH_LIMIT) -> list[Path]:
    """Expand explicit paths (files or directories) into a bounded, deterministically sorted list."""
    found: list[Path] = []
    for raw in paths:
        path = Path(raw)
        if path.is_file():
            if path not in found:
                found.append(path)
            continue
        if not path.is_dir():
            continue
        for child in sorted(path.rglob("*")):
            if len(found) >= limit:
                break
            if not child.is_file() or not is_texty(child):
                continue
            if any(part in IGNORED_PARTS or part.startswith("_backup") for part in child.parts):
                continue
            if child not in found:
                found.append(child)
    return sorted(found)[:limit]


def load_attachments(
    paths: list[Path], limit: int = DEFAULT_ATTACH_LIMIT, budget_chars: int = 200_000
) -> list[Attachment]:
    attachments: list[Attachment] = []
    used = 0
    for path in collect_files(paths, limit=limit):
        if used >= budget_chars:
            break
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            attachments.append(Attachment(Path(path), "", 0, note=f"unreadable: {exc}"))
            continue
        clipped = text[: max(0, budget_chars - used)]
        note = "" if len(clipped) == len(text) else "truncated to fit the turn budget"
        used += len(clipped)
        attachments.append(Attachment(Path(path), clipped, estimate_tokens(clipped), note=note))
    return attachments


def build_prompt(
    system_md: str,
    attachments: list[Attachment],
    user_text: str,
    repo: Path,
    image_note: str = "",
    role_system: str = "",
    history_md: str = "",
) -> str:
    """Stable material first, volatile last: rubric, then files, then the question.

    The chat holds one agent-side session, so history is not replayed; only the new turn's
    material is sent, which keeps the cache prefix usable across turns. `history_md` is the
    exception and is deliberately HAL-authored: it carries numbers, never earlier prose.
    """
    parts = []
    if role_system.strip():
        parts.append(f"=== SYSTEM (chat) ===\n{role_system.strip()}")
    parts += [
        "=== ADVERSARIAL REVIEWER ===",
        f"Repository under discussion: {repo}",
        "You are read-only: inspect, argue, propose. You cannot write files, run commands or "
        "approve anything; any fix you suggest leaves this chat as a task for the gated pipeline.",
    ]
    if history_md.strip():
        parts.append(f"=== HISTORY (HAL-side, trusted) ===\n{history_md.strip()}")
    if system_md.strip():
        parts.append(f"=== TRUSTED REVIEWER RUBRIC ===\n{system_md.strip()}")
    for attachment in attachments:
        header = f"=== FILE: {attachment.path} ==="
        if attachment.note:
            header += f" ({attachment.note})"
        parts.append(f"{header}\n{attachment.text}")
    if image_note:
        parts.append(f"=== FRAME ===\n{image_note}")
    parts.append(f"=== QUESTION ===\n{user_text.strip()}")
    return "\n\n".join(parts)


@dataclass
class ChatMessage:
    role: str
    text: str
    tokens: int = 0
    at: str = ""


@dataclass
class ChatReply:
    text: str
    stop_reason: str = "end_turn"
    duration_s: float = 0.0
    turns: int = 0
    error: str = ""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ChatThread:
    """Transcript, tree assertion, transcript file and rubric promotion for one conversation."""

    def __init__(
        self,
        repo: Path,
        rubric_md: str = "",
        transcript_dir: Path | None = None,
        max_turns: int = DEFAULT_MAX_TURNS,
        log: Callable[[str, str], None] | None = None,
    ):
        self.repo = Path(repo)
        self.rubric_md = rubric_md
        self.transcript_dir = Path(transcript_dir) if transcript_dir else None
        self.max_turns = int(max_turns)
        self.log = log or (lambda _level, _text: None)
        self.messages: list[ChatMessage] = []
        self.stamp = time.strftime("%Y%m%d-%H%M%S")

    # -- transcript --------------------------------------------------------
    def record(self, role: str, text: str) -> ChatMessage:
        message = ChatMessage(role=role, text=text, tokens=estimate_tokens(text), at=_now())
        self.messages.append(message)
        return message

    def transcript_markdown(self) -> str:
        if not self.messages:
            return "_No chat turns yet._\n"
        lines = [f"# Companion chat {self.stamp}", ""]
        for message in self.messages:
            lines.append(f"## {message.role} · {message.at}")
            lines.append("")
            lines.append(message.text.strip())
            lines.append("")
        return "\n".join(lines)

    def save_transcript(self) -> Path | None:
        if not self.transcript_dir or not self.messages:
            return None
        path = self.transcript_dir / f"chat-{self.stamp}.md"
        atomic_write_text(path, self.transcript_markdown())
        return path

    # -- safety ------------------------------------------------------------
    def check_turn_budget(self) -> str:
        if len(self.messages) >= self.max_turns * 2:
            return f"turn ceiling reached ({self.max_turns} turns); start a new chat"
        return ""

    def tree_snapshot(self) -> dict[str, str]:
        """Change set with content hashes, so a turn can prove it did not touch the repo.

        ``git status`` alone reports an untracked file as ``?? path`` no matter what is written
        into it, which is exactly how a read-only agent could smuggle content past the check.
        """
        proc = git_result(self.repo, "status", "--porcelain", "-z", timeout=20)
        if proc.returncode != 0:
            if not getattr(self, "_tree_check_warned", False) and not git_text(
                self.repo, "rev-parse", "--git-dir", timeout=20
            ):
                self._tree_check_warned = True
                self.log("warn", f"tree verdict unavailable: {self.repo} is not answerable by git")
            return {}
        raw = proc.stdout or ""
        if not raw:
            return {}
        snapshot: dict[str, str] = {}
        for state, relative in _parse_porcelain_z(raw):
            digest = ""
            candidate = self.repo / relative
            try:
                if candidate.is_file():
                    try:
                        size = candidate.stat().st_size
                    except OSError:
                        size = 0
                    if size > MAX_SNAPSHOT_BYTES:
                        digest = f"oversize:{size}"
                    else:
                        digest = hashlib.sha256(candidate.read_bytes()).hexdigest()[:16]
            except OSError:
                digest = "unreadable"
            snapshot[relative] = f"{state}:{digest}"
        return snapshot

    def tree_verdict(self, before: dict[str, str], active_run: bool) -> str:
        """Empty string when clean; otherwise the reason to abort the thread.

        Concurrency is allowed on purpose, so a change that appears while a run is active is
        attributed to that run and only logged. An unattributable change means the agent wrote
        despite the read-only policy, which is fatal for this thread.
        """
        after = self.tree_snapshot()
        added = {path: state for path, state in after.items() if before.get(path) != state}
        if not added:
            return ""
        shown = ", ".join(sorted(added)[:5])
        if active_run:
            self.log("warn", f"tree changed during chat turn but a run is active: {shown}")
            return ""
        return f"read-only violation: the tree changed during a chat turn ({shown})"


class ChatSession:
    """One persistent ACP conversation, with a text-provider fallback when ACP is unavailable."""

    def __init__(
        self,
        cfg: dict,
        repo: Path,
        thread: ChatThread,
        log: Callable[[str, str], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
    ):
        self.cfg = cfg
        self.repo = Path(repo)
        self.thread = thread
        self.log = log or (lambda _level, _text: None)
        self.should_stop = should_stop or (lambda: False)
        self.session: AcpSession | None = None
        self.backend: Backend | None = None
        self.image_dialect = "flat"  # Antigravity wants flat; the spec nests under source
        self.vision_available: bool | None = None
        self.last_error = ""

    def role_system(self) -> str:
        """Optional per-role system prompt from the .md spec, blank means today's framing."""
        raw = str(self.cfg.get("system_chat_path", "") or "").strip()
        if not raw:
            return ""
        path = Path(raw)
        if not path.is_file():
            return ""
        try:
            return path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return ""

    # -- lifecycle ---------------------------------------------------------
    @property
    def provider(self) -> str:
        return str(self.cfg.get("provider_chat", "acp") or "acp").strip().lower()

    def ensure_backend(self, force: bool = False) -> Backend:
        """Pick a backend by probing candidates; cache the winner for later turns."""
        if self.backend is not None and not force:
            return self.backend
        if self.provider != "acp":
            raise AcpError("provider_chat is text; there is no ACP backend to resolve")
        backend, _report = resolve_chat_backend(
            self.cfg, self.repo, log=self.log, should_stop=self.should_stop, force=force
        )
        if backend is None:
            raise AcpError(
                "no chat backend answered the probe: fix a credential, or set agent_command_chat"
            )
        self.backend = backend
        self.vision_available = backend.supports_images
        return backend

    @property
    def supports_images(self) -> bool:
        return bool(self.backend and self.backend.supports_images)

    def describe(self) -> str:
        turns = self.turns()
        if self.provider != "acp":
            command = str(self.cfg.get("agent_command_chat", "") or "").strip()
            label = "configured CLI" if command else "vibe CLI"
            return f"text · {label} · {turns} turn(s)"
        if self.backend is None:
            return "backend not probed yet"
        return f"{self.backend.label()} · {turns} turn(s)"

    def command(self) -> list[str]:
        return list(self.ensure_backend().command)

    def start(self) -> None:
        if self.provider != "acp":
            return
        if self.session is not None:
            if self.session.alive():
                return
            self.log("warn", "chat agent process died; restarting the session")
            self.session.close()
            self.session = None
        from .acp import AcpSession as _AcpSession
        from .integrity import protected_roots
        from .proc import passthrough_from_config, provider_env

        backend = self.ensure_backend()
        allowed_roots = [Path(p) for p in (self.cfg.get("chat_read_roots") or [])] if isinstance(self.cfg.get("chat_read_roots"), (list, tuple)) else []
        session = _AcpSession(
            backend.command,
            self.repo,
            timeout=float(self.cfg.get("chat_stall_seconds", 600) or 600),
            log=self.log,
            should_stop=self.should_stop,
            policy=make_readonly_policy(
                self.repo, allowed_roots, protected_roots(self.cfg, repo=self.repo)
            ),
            env=provider_env(passthrough=passthrough_from_config(self.cfg)),
        )
        try:
            session.start()
        except AcpError as exc:
            self.last_error = str(exc)
            session.close()
            raise
        self.session = session
        self.log("ok", f"chat agent ready: {session.agent_info.get('name', backend.name)}")

    def close(self) -> None:
        if self.session is not None:
            self.session.close()
            self.session = None

    def turns(self) -> int:
        return self.session.turns if self.session else 0

    # -- one turn ----------------------------------------------------------
    def plan(
        self,
        user_text: str,
        paths: list[Path],
        frame: Path | None = None,
        history_md: str = "",
    ) -> TurnPlan:
        attachments = load_attachments(paths)
        image_note = (
            f"One frame is attached as an image ({frame.name}). Judge only what is visible in it."
            if frame
            else ""
        )
        prompt = build_prompt(
            self.thread.rubric_md,
            attachments,
            user_text,
            self.repo,
            image_note,
            role_system=self.role_system(),
            history_md=history_md,
        )
        tokens = estimate_tokens(prompt) + (IMAGE_TOKENS if frame else 0)
        return TurnPlan(
            prompt=prompt,
            attachments=attachments,
            images=[frame] if frame else [],
            tokens=tokens,
        )

    def send(
        self,
        plan: TurnPlan,
        on_chunk: Callable[[str], None] | None = None,
        active_run: Callable[[], bool] | None = None,
    ) -> ChatReply:
        budget = self.thread.check_turn_budget()
        if budget:
            return ChatReply(text="", error=budget)

        if plan.images:
            # The backend has to be resolved before we can promise pixels reach a model.
            if self.provider != "acp":
                return ChatReply(
                    text="",
                    error="vision unavailable: provider_chat is text, so there is no image path",
                )
            try:
                self.ensure_backend()
            except AcpError as exc:
                return ChatReply(text="", error=str(exc))
            if not self.supports_images:
                label = self.backend.label() if self.backend else "the selected backend"
                return ChatReply(
                    text="",
                    error=f"vision unavailable: {label} cannot accept image blocks",
                )

        before = self.thread.tree_snapshot()
        started = time.time()
        try:
            if self.provider == "acp":
                self.start()
                if self.session is None:
                    raise AcpError(self.last_error or "chat agent unavailable")
                def forward(kind: str, chunk: str) -> None:
                    if on_chunk and kind == "agent_message_chunk":
                        on_chunk(chunk)

                def ask(dialect: str):
                    return self.session.prompt(
                        plan.prompt,
                        on_update=forward if on_chunk else None,
                        images=plan.images,
                        image_dialect=dialect,
                    )

                try:
                    result = ask(self.image_dialect)
                except AcpError as exc:
                    other = "source" if self.image_dialect == "flat" else "flat"
                    if not plan.images or "data is required" not in str(exc):
                        raise
                    self.log("warn", f"agent rejected the {self.image_dialect} image block; retrying {other}")
                    self.image_dialect = other
                    result = ask(other)
                reply = ChatReply(
                    text=result.text,
                    stop_reason=result.stop_reason,
                    duration_s=time.time() - started,
                    turns=self.turns(),
                )
            else:
                from .providers import run_text

                outcome: ProviderResult = run_text(
                    "chat",
                    plan.prompt,
                    self.repo,
                    self.cfg,
                    log=self.log,
                    should_stop=self.should_stop,
                )
                reply = ChatReply(
                    text=outcome.text,
                    stop_reason="end_turn" if outcome.rc == 0 else "error",
                    duration_s=time.time() - started,
                    turns=1,
                )
        except AcpError as exc:
            self.last_error = str(exc)
            # A failed turn may still have written before dying: the tree
            # verdict runs on the error path too, never just on success.
            violation = self.thread.tree_verdict(before, bool(active_run and active_run()))
            if violation:
                self.log("refuse", f"I'm afraid I can't do that. {violation}")
                self.last_error = violation
                self.close()
                return ChatReply(text="", error=violation, duration_s=time.time() - started)
            return ChatReply(text="", error=str(exc), duration_s=time.time() - started)

        violation = self.thread.tree_verdict(before, bool(active_run and active_run()))
        if violation:
            self.log("refuse", f"I'm afraid I can't do that. {violation}")
            self.last_error = violation
            self.close()
            return ChatReply(text=reply.text, error=violation, duration_s=reply.duration_s)
        return reply


# -- three-step review ---------------------------------------------------------
#
# One question, three critics, three specs. HAL merges: the sections stay verbatim and the only
# authored text is a label line and a veto line derived by keyword. A fourth agent was rejected
# on purpose - the merge feeds `tasks_from_text`, and prose from a chain of agents must not be
# what decides which tasks land.

CRITIC_SPECS = (
    ("rubric", "AUDITOR RUBRIC", "auditor_md_path"),
    ("contract", "BUILDER CONTRACT", "builder_md_path"),
    ("invariants", "INVARIANTS", "invariants_md_path"),
)

NEGATED_BLOCKING = (
    "not blocking",
    "nothing blocking",
    "no blocking",
    "non-blocking",
    "nonblocking",
    "not a blocker",
    "no blocker",
    "no must-fix",
    "no must fix",
    "without blocking",
)

BLOCKING_MARKERS = (
    "must fix",
    "must-fix",
    "blocking",
    "blocker",
    "cannot ship",
    "can't ship",
    "do not ship",
    "unacceptable",
    "hard fail",
    "violates",
)


def critic_specs(cfg: dict) -> list[tuple[str, str, Path]]:
    """The three specs that exist right now, in the canonical 1-2-3 order."""
    found: list[tuple[str, str, Path]] = []
    for key, label, cfg_key in CRITIC_SPECS:
        path = Path(str(cfg.get(cfg_key, "") or ""))
        if path.is_file():
            found.append((key, label, path))
    return found


def blocking_verdict(text: str) -> tuple[str, list[str]]:
    """Keyword rule, deliberately dumb: the merge must not invent a judgement.

    Returns ``("blocking" | "clear" | "unclear", [matched marker, ...])``. A negated marker is
    removed before matching, so "not blocking" cannot be read as a veto.
    """
    lowered = (text or "").lower()
    negated = [phrase for phrase in NEGATED_BLOCKING if phrase in lowered]
    for phrase in NEGATED_BLOCKING:
        lowered = lowered.replace(phrase, " ")
    hits = [marker for marker in BLOCKING_MARKERS if marker in lowered]
    if hits:
        return "blocking", hits
    if negated:
        return "clear", []
    return "unclear", []


def merge_critiques(question: str, critics: list[dict]) -> str:
    """Deterministic merge: labels and a veto line from HAL, three bodies untouched."""
    one_line = " ".join((question or "").split())[:400]
    head = ["# Three-step review — HAL merge (deterministic)", ""]
    if one_line:
        head += [f"**Question:** {one_line}", ""]

    rows = []
    blocking_labels = []
    for critic in critics:
        verdict = critic.get("verdict", "unclear")
        markers = critic.get("markers") or []
        if critic.get("error"):
            detail = f"error: {str(critic['error']).splitlines()[0][:120]}"
        else:
            detail = f"{len(critic.get('text', ''))} chars"
        marker_note = f" (matched: {', '.join(markers[:3])})" if markers else ""
        rows.append(
            f"- **{critic.get('label', '?')}** · {detail} · "
            f"{float(critic.get('seconds', 0.0)):.1f} s · {verdict}{marker_note}"
        )
        if verdict == "blocking":
            blocking_labels.append(str(critic.get("label", "?")))
    head += rows + [""]

    if blocking_labels:
        head.append(
            f"**Verdict: BLOCKED** — {', '.join(blocking_labels)} matched a blocking marker. "
            "Any veto wins; fix that before queueing the rest."
        )
    elif all(critic.get("verdict") == "clear" for critic in critics):
        head.append("**Verdict: CLEAR** — no critique matched a blocking marker.")
    else:
        head.append(
            "**Verdict: UNCLEAR** — no blocking marker either way; read the sections and decide."
        )
    head.append("")

    for index, critic in enumerate(critics, start=1):
        head.append(f"## {index}. {critic.get('label', '?')}")
        head.append(f"`{critic.get('source', '')}`")
        head.append("")
        if critic.get("error"):
            head.append(f"_Failed:_ `{critic['error']}`")
        else:
            head.append(str(critic.get("text", "")).strip() or "_Empty answer._")
        head.append("")
    return "\n".join(head).rstrip() + "\n"


def run_three_step(
    cfg: dict,
    repo: Path,
    question: str,
    paths: list[Path] | None = None,
    frame: Path | None = None,
    *,
    backend: Backend | None = None,
    history_md: str = "",
    should_stop: Callable[[], bool] | None = None,
    on_chunk: Callable[[str, str], None] | None = None,
    max_workers: int = 3,
) -> tuple[str, list[dict]]:
    """Ask the three critics in parallel, then merge without an extra model.

    Each critic gets its own ACP session, so a hung or refused one cannot silence the others.
    `backend` is pre-resolved by the caller: probing three times at once would race the probe.
    """
    specs = critic_specs(cfg)
    if not specs:
        raise ValueError("no spec files configured: fill in auditor / builder / invariants first")
    repo = Path(repo)
    attach = list(paths or [])
    stop = should_stop or (lambda: False)

    def run_one(spec: tuple[str, str, Path]) -> tuple[str, dict]:
        key, label, source = spec
        started = time.time()
        entry = {
            "key": key,
            "label": label,
            "source": str(source),
            "text": "",
            "error": "",
            "seconds": 0.0,
            "verdict": "unclear",
            "markers": [],
        }
        session = None
        try:
            rubric = source.read_text(encoding="utf-8", errors="replace")
            thread = ChatThread(
                repo,
                rubric_md=rubric,
                transcript_dir=None,
                max_turns=int(cfg.get("chat_max_turns", DEFAULT_MAX_TURNS) or DEFAULT_MAX_TURNS),
            )
            session = ChatSession(cfg, repo, thread, should_stop=stop)
            if backend is not None:
                session.backend = backend
            plan = session.plan(question, attach, frame=frame, history_md=history_md)
            reply = session.send(
                plan,
                on_chunk=(lambda text: on_chunk(key, text)) if on_chunk else None,
            )
            entry["text"] = reply.text or ""
            entry["error"] = reply.error or ""
        except Exception as exc:  # one critic failing must not cancel the other two
            entry["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            # Three parallel sessions mean three agent subprocesses; closing here keeps them
            # from outliving the turn.
            if session is not None:
                try:
                    session.close()
                except Exception:
                    pass
        entry["seconds"] = time.time() - started
        entry["verdict"], entry["markers"] = blocking_verdict(entry["text"])
        return key, entry

    results: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(specs)))) as pool:
        futures = {pool.submit(run_one, spec): spec for spec in specs}
        for future in as_completed(futures):
            key, entry = future.result()
            results[key] = entry

    ordered = [results[spec[0]] for spec in specs if spec[0] in results]
    return merge_critiques(question, ordered), ordered


def promote_to_rubric(
    target: Path,
    text: str,
    history_dir: Path,
    stamp: str | None = None,
    append: bool = True,
) -> tuple[str, str]:
    """Write a promoted message into a prompt file, keeping the previous version.

    These files live in the tool directory, not in the measured repo, so this write cannot dirty
    the tree the gates depend on. It does invalidate the audit cache keyed on the rubric hash.
    """
    target = Path(target)
    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    old = target.read_text(encoding="utf-8") if target.is_file() else ""
    if old.strip():
        history_dir = Path(history_dir)
        atomic_write_text(history_dir / f"{target.stem}-{stamp}{target.suffix}", old)
    body = text.strip()
    new = f"{old.rstrip()}\n\n{body}\n" if append and old.strip() else f"{body}\n"
    atomic_write_text(target, new)
    return old, new


def unified_diff(old: str, new: str, label: str) -> str:
    return "".join(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=f"{label} (before)",
            tofile=f"{label} (after)",
            n=3,
        )
    )
