"""Capture store: frames live beside the app, never in the measured repo (no Qt).

Pixels are acquired by the UI layer (Qt screen grab, and later the game's own viewport hook);
this module owns what happens after a frame exists: the PNG, its provenance sidecar, retention,
and the explicit promotion of one frame into the repo as committed evidence.
"""

from __future__ import annotations

import json
import re
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .proc import no_window_flags, resolve_bin

DEFAULT_KEEP = 100
DEFAULT_DAYS = 30
EVIDENCE_SUBDIR = Path("Documentation") / "audit" / "captures"


def _slug(text: str, limit: int = 40) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", str(text or "").strip()).strip("-")
    return (cleaned[:limit] or "frame").lower()


def repo_meta(repo: Path) -> dict:
    """Commit, branch and dirty state at capture time: the frame's provenance."""
    repo = Path(repo)
    meta: dict = {"repo": str(repo)}
    for key, args in (("commit", ["rev-parse", "HEAD"]), ("branch", ["rev-parse", "--abbrev-ref", "HEAD"])):
        try:
            proc = subprocess.run(
                [resolve_bin("git"), *args],
                cwd=str(repo),
                capture_output=True,
                text=True,
                check=False,
                timeout=15,
                creationflags=no_window_flags(),
            )
            meta[key] = (proc.stdout or "").strip()
        except (OSError, subprocess.SubprocessError):
            meta[key] = ""
    try:
        dirty = subprocess.run(
            [resolve_bin("git"), "status", "--porcelain"],
            cwd=str(repo),
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
            creationflags=no_window_flags(),
        )
        meta["dirty"] = bool((dirty.stdout or "").strip())
    except (OSError, subprocess.SubprocessError):
        meta["dirty"] = None
    return meta


@dataclass
class Capture:
    path: Path
    meta: dict = field(default_factory=dict)

    @property
    def sidecar(self) -> Path:
        return self.path.with_suffix(".json")

    @property
    def stamp(self) -> str:
        return str(self.meta.get("captured_at", ""))

    @property
    def instant(self) -> float:
        """Capture time in epoch seconds; sidecars win, file mtime is the fallback."""
        try:
            return float(self.meta.get("captured_at_unix"))
        except (TypeError, ValueError):
            try:
                return self.path.stat().st_mtime
            except OSError:
                return 0.0

    def label(self) -> str:
        bits = [self.path.name]
        if self.meta.get("commit"):
            bits.append(f"@{str(self.meta['commit'])[:8]}")
        if self.meta.get("task"):
            bits.append(f"task={self.meta['task']}")
        return " ".join(bits)


class CaptureStore:
    """PNG + JSON sidecar under ``base_dir``, pruned by count and age."""

    def __init__(self, base_dir: Path, keep: int = DEFAULT_KEEP, days: int = DEFAULT_DAYS):
        self.base_dir = Path(base_dir)
        self.keep = int(keep)
        self.days = int(days)

    def save(self, png_bytes: bytes, meta: dict | None = None) -> Capture:
        if not png_bytes:
            raise ValueError("empty frame")
        self.base_dir.mkdir(parents=True, exist_ok=True)
        now = time.time()
        # Filenames sort in local time like the run logs; the sidecar keeps an exact UTC instant.
        stamp = datetime.fromtimestamp(now).strftime("%Y%m%dT%H%M%S")
        payload = dict(meta or {})
        payload.setdefault("captured_at", datetime.fromtimestamp(now, timezone.utc).isoformat())
        payload.setdefault("captured_at_unix", round(now, 3))
        name = f"{stamp}-{_slug(payload.get('task') or payload.get('label') or 'frame')}.png"
        path = self.base_dir / name
        counter = 1
        while path.exists():
            counter += 1
            path = self.base_dir / f"{stamp}-{_slug(payload.get('task') or 'frame')}-{counter}.png"
        path.write_bytes(png_bytes)
        capture = Capture(path=path, meta=payload)
        capture.sidecar.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        self.prune()
        return capture

    def list(self) -> list[Capture]:
        if not self.base_dir.exists():
            return []
        frames: list[Capture] = []
        for path in sorted(self.base_dir.glob("*.png")):
            meta: dict = {}
            sidecar = path.with_suffix(".json")
            if sidecar.exists():
                try:
                    meta = json.loads(sidecar.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    meta = {}
            frames.append(Capture(path=path, meta=meta))
        frames.sort(key=lambda frame: (frame.instant, frame.path.name))
        return frames

    def latest(self) -> Capture | None:
        frames = self.list()
        return frames[-1] if frames else None

    def prune(self) -> list[Path]:
        """Drop frames beyond ``keep`` or older than ``days``; the newest frame always survives."""
        removed: list[Path] = []
        frames = self.list()
        if not frames:
            return removed
        keep = max(self.keep, 1)
        cutoff = time.time() - self.days * 86400
        excess = {frame.path for frame in frames[:-keep]} if len(frames) > keep else set()
        newest = frames[-1].path
        for frame in frames:
            if frame.path == newest:
                continue
            if frame.path not in excess and frame.instant >= cutoff:
                continue
            for path in (frame.path, frame.sidecar):
                try:
                    if path.exists():
                        path.unlink()
                        removed.append(path)
                except OSError:
                    pass
        return removed

    def promote(self, capture: Capture, repo: Path, subdir: Path = EVIDENCE_SUBDIR) -> Path:
        """Copy one frame into the repo as committed evidence. This dirties the tree on purpose."""
        target_dir = Path(repo) / subdir
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / capture.path.name
        target.write_bytes(capture.path.read_bytes())
        meta = dict(capture.meta)
        meta["promoted_from"] = str(capture.path)
        meta["promoted_at"] = datetime.now(timezone.utc).isoformat()
        target.with_suffix(".json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return target


def in_engine_capture_task() -> dict:
    """The queued task that adds a viewport hook to the game itself.

    Capture of the real frame needs ``get_viewport().get_texture()`` inside the target Godot project, and
    tool code may not write into the measured repo, so it ships as a task for the gates.
    """
    severity = "LOW"
    title = "Add a debug screenshot hook for external capture"
    location = "Game/ (autoload or debug command) -> viewport.save_png"
    verbatim = (
        "Companion capture falls back to an OS window grab because the game cannot be asked for a "
        "frame; Game/Labs/PhysXDemo/common/vehicle_swap.gd:143 already proves "
        "get_viewport().get_texture() + save_png works."
    )
    cost = "No runtime cost when idle: the hook must only act on an explicit trigger."
    fix = (
        "Add a debug-only capture entry point that writes one PNG to a path handed in by the "
        "caller (file watch or command-line switch), guarded so it never runs in shipping builds "
        "and never touches the frame budget while idle."
    )
    return {
        "severity": severity,
        "title": title,
        "location": location,
        "details": (
            f"SEVERITY: {severity}\nTITLE: {title}\nLOCATION: {location}\n"
            f"VERBATIM: {verbatim}\nCOST: {cost}\nFIX: {fix}"
        ),
        "verbatim": verbatim,
        "cost": cost,
        "fix": fix,
        "status": "pending",
    }
