"""Handing one item to another window (no Qt).

A handoff is a small JSON file: what was sent, which profile the sibling should adopt, and which
workspace it came from. The file survives the spawn, so a crash on either side leaves an audit trail
instead of an orphaned command line.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

HANDOFF_KINDS = ("task", "finding", "message")


@dataclass
class Handoff:
    kind: str
    payload: dict = field(default_factory=dict)
    profile: dict = field(default_factory=dict)
    source_workspace: str = ""
    created_at: str = ""

    def __post_init__(self) -> None:
        if self.kind not in HANDOFF_KINDS:
            raise ValueError(f"unknown handoff kind: {self.kind}")
        if not self.created_at:
            self.created_at = time.strftime("%Y-%m-%dT%H:%M:%S")

    def to_dict(self) -> dict:
        return asdict(self)


def write_handoff(folder: Path, handoff: Handoff) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = folder / f"{stamp}-{handoff.kind}.json"
    path.write_text(json.dumps(handoff.to_dict(), indent=2) + "\n", encoding="utf-8")
    return path


def read_handoff(path: str | Path) -> Handoff | None:
    raw = str(path or "").strip()
    if not raw:
        return None
    candidate = Path(raw)
    if not candidate.is_file():
        return None
    try:
        payload = json.loads(candidate.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    kind = str(payload.get("kind") or "")
    if kind not in HANDOFF_KINDS:
        return None
    return Handoff(
        kind=kind,
        payload=dict(payload.get("payload") or {}),
        profile=dict(payload.get("profile") or {}),
        source_workspace=str(payload.get("source_workspace") or ""),
        created_at=str(payload.get("created_at") or ""),
    )


def handoff_task(handoff: Handoff) -> dict | None:
    """The queue task a handoff turns into, or None when it belongs in the chat composer."""
    if handoff.kind == "message":
        return None
    item = dict(handoff.payload)
    item.setdefault("status", "pending")
    item.setdefault("severity", "HIGH")
    if not str(item.get("title") or "").strip():
        first = str(item.get("details") or "").strip().splitlines()
        item["title"] = (first[0][:80] if first else "Handed-off finding")
    for transient in ("status_history",):
        item.pop(transient, None)
    item["source"] = f"window:{Path(handoff.source_workspace).name}" if handoff.source_workspace else "window"
    return item


def handoff_message(handoff: Handoff) -> str:
    if handoff.kind != "message":
        return ""
    return str(handoff.payload.get("text") or "").strip()
