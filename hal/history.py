"""Gate trend book (no Qt).

A gate result used to survive only as one sparkline point and, if the task passed, one ledger row.
This keeps every attempt - pass or fail, medians or not - so a profile reads as a line across rounds
instead of a single number. HAL writes it from numbers the gate produced; the builder and the blind
refuter never read or write it.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

HISTORY_DIRNAME = "audits"
HISTORY_FILENAME = "gate-history.jsonl"


@dataclass
class GatePoint:
    """One gate attempt. `p50_ms` / `p99_ms` stay empty when the gate never produced a median."""

    profile: str = ""
    mode: str = ""
    task: str = ""
    arm: str = ""
    commit: str = ""
    gate_mode: str = ""
    target_phase: str = ""
    passed: bool = False
    p50_ms: float | None = None
    p99_ms: float | None = None
    seeds: dict = field(default_factory=dict)
    artifact_count: int = 0
    concurrent_chat: bool = False
    timestamp: str = field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%S"))


def opt_float(value: Any) -> float | None:
    try:
        return round(float(value), 3)
    except (TypeError, ValueError):
        return None


def history_path(base_dir: Path | str) -> Path:
    return Path(base_dir) / HISTORY_DIRNAME / HISTORY_FILENAME


def load_points(path: Path | str, limit: int = 0) -> list[dict]:
    """Tolerant read: a half-written or hand-edited line is skipped, never fatal."""
    path = Path(path)
    if not path.is_file():
        return []
    rows: list[dict] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows[-limit:] if limit > 0 else rows


def append_point(path: Path | str, point: GatePoint) -> bool:
    """Append unless this attempt (same `arm`) is already booked. Returns True when written."""
    path = Path(path)
    record = asdict(point)
    if point.arm:
        if any(row.get("arm") == point.arm for row in load_points(path)):
            return False
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return True


def series(points: list[dict], key: str = "p50_ms") -> list[float]:
    return [float(row[key]) for row in points if isinstance(row.get(key), (int, float))]


def render_trend_md(points: list[dict], profile: str = "", limit: int = 25) -> str:
    """Markdown view for the repo ledger. Empty when nothing was measured yet."""
    rows = [row for row in points if isinstance(row.get("p50_ms"), (int, float))]
    if profile:
        rows = [row for row in rows if not row.get("profile") or row.get("profile") == profile]
    if not rows:
        return ""
    rows = rows[-limit:]
    lines = [
        "## Gate trend",
        "",
        "p50 / p99 in ms, newest last. One row per gate attempt, failures included. HAL-side data; "
        "the builder never sees it and the refuter is checked against the artifact, not this table.",
        "",
        "| When | Attempt | Task | p50 ms | Delta p50 | p99 ms | Verdict |",
        "|---|---|---|---|---|---|---|",
    ]
    previous: float | None = None
    for row in rows:
        p50 = float(row["p50_ms"])
        delta = "" if previous is None else f"{p50 - previous:+.2f}"
        previous = p50
        p99 = row.get("p99_ms")
        lines.append(
            "| {when} | {arm} | {task} | {p50:.2f} | {delta} | {p99} | {verdict} |".format(
                when=str(row.get("timestamp", ""))[:16],
                arm=str(row.get("arm", ""))[:32],
                task=str(row.get("task", ""))[:40].replace("|", "/"),
                p50=p50,
                delta=delta,
                p99=f"{float(p99):.2f}" if isinstance(p99, (int, float)) else "-",
                verdict="CLEAN" if row.get("passed") else "FAILED",
            )
        )
    best = min(rows, key=lambda row: float(row["p50_ms"]))
    lines.append("")
    lines.append(f"Best p50 so far: {float(best['p50_ms']):.2f} ms ({best.get('arm', '')}).")
    return "\n".join(lines) + "\n"
