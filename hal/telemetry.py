"""Live telemetry arithmetic (no Qt).

The window polls state that lives in three places - the engine's live spans, the UI's own chat
workers, and files HAL already wrote - and this module turns that into the handful of numbers the
header chip and the Mission cards print. Keeping the maths out of the Qt file is what makes it
testable without a window.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

ADVERSARY_PREFIXES = ("auditor", "audit", "refuter", "critic", "probe")
AUTHOR_ROLES = ("builder", "chat", "author", "writer")


def is_adversary(role: str) -> bool:
    lowered = str(role or "").strip().lower()
    return any(lowered.startswith(prefix) for prefix in ADVERSARY_PREFIXES)


def split_live(live: dict[str, int] | None, extra: dict[str, int] | None = None) -> dict:
    """Merge role counts into totals the chip can show in one line.

    ``adversaries`` means anything whose job is to find defects - auditor, refuter panel, chat
    critics. ``authors`` means the model that is allowed to write. Everything else is counted in
    the total but belongs to neither bucket.
    """
    roles: dict[str, int] = {}
    for source in (live or {}, extra or {}):
        for role, count in source.items():
            try:
                value = int(count)
            except (TypeError, ValueError):
                continue
            if value > 0:
                roles[str(role)] = roles.get(str(role), 0) + value
    adversaries = sum(count for role, count in roles.items() if is_adversary(role))
    # A chat turn is the user's own author-side agent, not an adversary.
    authors = sum(
        count for role, count in roles.items() if role.strip().lower() in AUTHOR_ROLES
    )
    return {
        "total": sum(roles.values()),
        "adversaries": adversaries,
        "authors": authors,
        "roles": dict(sorted(roles.items())),
    }


def role_breakdown(roles: dict[str, int]) -> str:
    if not roles:
        return "nothing running"
    return " · ".join(f"{count} {role}" for role, count in roles.items())


def format_age(seconds: float | None) -> str:
    if seconds is None:
        return "never"
    seconds = max(0.0, float(seconds))
    if seconds < 90:
        return f"{seconds:.0f}s ago"
    if seconds < 5400:
        return f"{seconds / 60:.0f}m ago"
    if seconds < 172800:
        return f"{seconds / 3600:.1f}h ago"
    return f"{seconds / 86400:.1f}d ago"


def parse_stamp(value: str) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            return datetime.strptime(text[:19], fmt)
        except ValueError:
            continue
    return None


def gate_cadence(points: list[dict], window_seconds: int = 3600, now: datetime | None = None) -> dict:
    """Attempts per hour over the recent window, plus how old the newest attempt is."""
    now = now or datetime.now()
    stamps = [parse_stamp(row.get("timestamp", "")) for row in points]
    stamps = [stamp for stamp in stamps if stamp is not None]
    if not stamps:
        return {"per_hour": 0.0, "last_age_s": None, "last_stamp": ""}
    newest = max(stamps)
    recent = sum(1 for stamp in stamps if (now - stamp).total_seconds() <= window_seconds)
    return {
        "per_hour": round(recent * (3600.0 / max(1, window_seconds)), 2),
        "last_age_s": max(0.0, (now - newest).total_seconds()),
        "last_stamp": newest.strftime("%Y-%m-%dT%H:%M:%S"),
    }


PHASE_COLORS = {
    "refuter": "#f472b6",
    "auditor": "#c084fc",
    "builder": "#60a5fa",
    "gate": "#22c55e",
    "bench": "#22c55e",
    "audit": "#38bdf8",
    "chat": "#fbbf24",
}
FALLBACK_COLORS = ("#94a3b8", "#e879f9", "#facc15", "#2dd4bf", "#fb7185")


def phase_split(timings: dict | None, limit: int = 6) -> list[tuple[str, float]]:
    """Seconds per phase, biggest first, zero/negative dropped."""
    rows: list[tuple[str, float]] = []
    for phase, seconds in (timings or {}).items():
        try:
            value = float(seconds)
        except (TypeError, ValueError):
            continue
        if value > 0:
            rows.append((str(phase), value))
    rows.sort(key=lambda item: item[1], reverse=True)
    return rows[: max(1, limit)]


def phase_color(phase: str, index: int = 0) -> str:
    return PHASE_COLORS.get(str(phase).strip().lower(), FALLBACK_COLORS[index % len(FALLBACK_COLORS)])


def spend_rate(total_usd: float | None, previous_usd: float | None, dt_seconds: float) -> float | None:
    """Dollars per hour between two samples; None until both a delta and a window exist."""
    if total_usd is None or previous_usd is None or dt_seconds <= 0:
        return None
    delta = float(total_usd) - float(previous_usd)
    if delta < 0:
        return None
    return round(delta * (3600.0 / dt_seconds), 2)


def history_mtime(base_dir: Path | str) -> float:
    from .history import history_path

    path = history_path(base_dir)
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0
