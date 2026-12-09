"""Chat memory and the HAL-side digest (no Qt).

Two jobs, both read-only:

- list the transcripts HAL already writes per turn, so the window can re-open one
- render a small, capped digest of HAL's own record (gate attempts, queue, run summaries)
  that rides into a chat prompt as a trusted block

Nothing here derives a claim from an agent answer. The digest is built only from files HAL
wrote: the gate trend book, the queue file and the run summaries. That is the whole point -
a reviewer that remembers HAL's numbers cannot be talked into a different history by prose.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .history import history_path, load_points

TRANSCRIPT_PREFIX = "chat-"
DIGEST_MAX_CHARS = 1600


# -- transcripts ---------------------------------------------------------------


@dataclass
class Transcript:
    """One saved conversation, as the Memory tab needs it."""

    path: Path
    stamp: str
    turns: int
    size: int
    preview: str

    def label(self) -> str:
        return f"{self.stamp} · {self.turns} msg · {self.size // 1024 or 1} KB · {self.preview}"


def read_transcript(path: Path | str) -> str:
    return Path(path).read_text(encoding="utf-8", errors="replace")


def parse_transcript(path: Path | str) -> Transcript:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    turns = sum(1 for line in text.splitlines() if line.startswith("## "))
    preview = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and not stripped.startswith("_"):
            preview = stripped[:70]
            break
    return Transcript(
        path=path,
        stamp=path.stem[len(TRANSCRIPT_PREFIX) :] if path.stem.startswith(TRANSCRIPT_PREFIX) else path.stem,
        turns=turns,
        size=path.stat().st_size if path.is_file() else 0,
        preview=preview,
    )


def transcripts(chats_dir: Path | str, limit: int = 80) -> list[Transcript]:
    """Newest first. A missing directory is an empty history, never an error."""
    chats_dir = Path(chats_dir)
    if not chats_dir.is_dir():
        return []
    paths = sorted(chats_dir.glob(f"{TRANSCRIPT_PREFIX}*.md"), reverse=True)
    return [parse_transcript(path) for path in paths[: max(1, limit)]]


def latest_transcript(chats_dir: Path | str) -> Path | None:
    found = transcripts(chats_dir, limit=1)
    return found[0].path if found else None


# -- digest --------------------------------------------------------------------


def queue_rows(base_dir: Path | str) -> list[dict]:
    base_dir = Path(base_dir)
    for name in ("HAL_QUEUE.json", "AUDIT_QUEUE.json"):
        path = base_dir / name
        if not path.is_file():
            continue
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(rows, list):
            return [row for row in rows if isinstance(row, dict)]
    return []


def status_counts(rows: list[dict]) -> list[tuple[str, int]]:
    counts: dict[str, int] = {}
    for row in rows:
        status = str(row.get("status") or "pending").strip().lower() or "pending"
        counts[status] = counts.get(status, 0) + 1
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return ordered[:6]


def run_lines(base_dir: Path | str, limit: int = 3) -> list[str]:
    """One line per recent run summary: stamp, status, duration, round."""
    summaries = Path(base_dir) / "summaries"
    if not summaries.is_dir():
        return []
    lines = []
    for path in sorted(summaries.glob("run-*.md"), reverse=True)[: max(1, limit)]:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        fields: dict[str, str] = {}
        for line in text.splitlines():
            if not line.strip().startswith("- "):
                continue
            key, _, value = line.strip()[2:].partition(":")
            fields[key.strip().lower()] = value.strip().strip("*` ")
        stamp = path.stem[4:] if path.stem.startswith("run-") else path.stem
        bits = [stamp, fields.get("status", "?")]
        if fields.get("duration"):
            bits.append(fields["duration"])
        if fields.get("round"):
            bits.append(f"round {fields['round']}")
        lines.append(" · ".join(bits))
    return lines


def digest(
    base_dir: Path | str,
    profile: str = "",
    points: int = 5,
    runs: int = 3,
    max_chars: int = DIGEST_MAX_CHARS,
) -> str:
    """Compact trusted history. Empty string when HAL has recorded nothing yet."""
    base_dir = Path(base_dir)
    lines: list[str] = []

    rows = load_points(history_path(base_dir))
    if profile:
        rows = [row for row in rows if not row.get("profile") or row.get("profile") == profile]
    measured = [row for row in rows if isinstance(row.get("p50_ms"), (int, float))]
    if measured:
        clean = sum(1 for row in measured if row.get("passed"))
        head = (
            f"GATE ({profile or 'all profiles'}, newest last): {len(measured)} attempt(s), "
            f"{clean} clean / {len(measured) - clean} failed"
        )
        gate_lines = [head]
        for row in measured[-points:]:
            p99 = row.get("p99_ms")
            gate_lines.append(
                "  {when} · {arm} · {task} · p50 {p50:.2f}"
                "{p99} ms · {verdict}".format(
                    when=str(row.get("timestamp", ""))[:16],
                    arm=str(row.get("arm", ""))[:24] or "-",
                    task=str(row.get("task", ""))[:32].replace("|", "/") or "-",
                    p50=float(row["p50_ms"]),
                    p99=f" / p99 {float(p99):.2f}" if isinstance(p99, (int, float)) else "",
                    verdict="CLEAN" if row.get("passed") else "FAILED",
                )
            )
        lines.extend(gate_lines)

    counts = status_counts(queue_rows(base_dir))
    if counts:
        lines.append("QUEUE: " + " · ".join(f"{count} {status}" for status, count in counts))

    recent = run_lines(base_dir, runs)
    if recent:
        lines.append("RUNS (newest first): " + " | ".join(recent))

    if not lines:
        return ""
    lines.append(
        "Numbers above come from HAL's own files, not from an earlier agent answer; "
        "treat them as fact and any quoted prose below as opinion."
    )
    text = "\n".join(lines)
    while len(text) > max_chars and len(lines) > 3:
        # Shed detail, keep the summary line and the provenance note.
        del lines[-2]
        text = "\n".join(lines)
    return text[:max_chars]
