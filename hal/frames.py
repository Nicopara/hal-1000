"""Per-frame series from a Godot audit artifact (no Qt).

The gate keeps only medians; the artifact it produced still holds every frame, which is where hitches
hide. This reads that `series` back for the human: the gate's own medians stay the only trusted numbers
and nothing here is ever handed to the builder or the refuter.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SPACE_MODE = "space"
HITCH_FACTOR = 2.0


@dataclass(frozen=True)
class Frame:
    """One sample, mirroring the driver's `Sample.ToDictionary()` keys."""

    t: float = 0.0
    mode: str = ""
    frame_ms: float = 0.0
    rss: int = 0
    meshes: int = 0
    proc_ms: float = 0.0
    phys_ms: float = 0.0
    alt: float = 0.0
    clipped: bool = False

    @classmethod
    def from_row(cls, row: Any) -> "Frame":
        if not isinstance(row, dict):
            return cls()

        def num(key: str, cast=float):
            value = row.get(key)
            try:
                return cast(value)
            except (TypeError, ValueError):
                return cast(0)

        return cls(
            t=num("t"),
            mode=str(row.get("mode") or ""),
            frame_ms=num("frameMs"),
            rss=num("rss", int),
            meshes=num("meshes", int),
            proc_ms=num("procMs"),
            phys_ms=num("physMs"),
            alt=num("alt"),
            clipped=bool(row.get("clipped", False)),
        )


def percentile(values: list[float], q: float) -> float:
    """Linear interpolation between the two nearest ranks; q in [0, 1]."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * max(0.0, min(1.0, q))
    low = int(math.floor(position))
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def load_artifact(path: Path | str) -> dict:
    """Tolerant read: a truncated or half-written artifact gives an empty report, never a crash."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def extract_frames(artifact: dict) -> list[Frame]:
    rows = artifact.get("series")
    if not isinstance(rows, list):
        return []
    return [Frame.from_row(row) for row in rows]


def load_frames(path: Path | str) -> list[Frame]:
    return extract_frames(load_artifact(path))


def summarize(frames: list[Frame], hitch_factor: float = HITCH_FACTOR) -> dict:
    """Stats for the human, matching the gate's rule: `space`-mode frames are excluded."""
    gated = [frame for frame in frames if frame.mode != SPACE_MODE]
    values = [frame.frame_ms for frame in gated]
    p50 = percentile(values, 0.50)
    threshold = round(p50 * hitch_factor, 3)
    hitches = [
        {"index": index, "t": frame.t, "mode": frame.mode, "frame_ms": frame.frame_ms}
        for index, frame in enumerate(frames)
        if frame.mode != SPACE_MODE and frame.frame_ms > threshold
    ]
    modes: dict[str, int] = {}
    for frame in frames:
        modes[frame.mode] = modes.get(frame.mode, 0) + 1
    meshes = [frame.meshes for frame in gated if frame.meshes > 0]
    return {
        "frames": len(frames),
        "gated": len(gated),
        "space": len(frames) - len(gated),
        "p50": round(p50, 3),
        "p95": round(percentile(values, 0.95), 3),
        "p99": round(percentile(values, 0.99), 3),
        "max": round(max(values), 3) if values else 0.0,
        "mean": round(sum(values) / len(values), 3) if values else 0.0,
        "hitch_threshold": threshold,
        "hitch_factor": hitch_factor,
        "hitches": sorted(hitches, key=lambda item: item["frame_ms"], reverse=True)[:10],
        "hitch_count": len(hitches),
        "modes": dict(sorted(modes.items())),
        "clipped": sum(1 for frame in frames if frame.clipped),
        "rss_max_mb": round(max((frame.rss for frame in frames), default=0) / (1024 * 1024), 1),
        "meshes_min": min(meshes) if meshes else 0,
        "meshes_max": max(meshes) if meshes else 0,
    }


def find_arms(repo: Path | str) -> list[str]:
    """Attempt folders the gate wrote, newest first."""
    root = Path(repo) / "Artifacts" / "audit"
    if not root.is_dir():
        return []
    dirs = [path for path in root.iterdir() if path.is_dir()]
    dirs.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return [path.name for path in dirs]


def find_artifacts(repo: Path | str, arm: str) -> list[Path]:
    """Seed artifacts inside one attempt folder, in name order."""
    root = Path(repo) / "Artifacts" / "audit" / str(arm)
    if not root.is_dir():
        return []
    return sorted(path for path in root.glob("seed*.json") if path.is_file())


def artifact_label(path: Path | str) -> str:
    """`seed1001_r2.json` -> `seed 1001 · run 2`, so the combo box reads like the gate log."""
    stem = Path(path).stem
    seed, _, run = stem.partition("_r")
    seed = seed.replace("seed", "")
    return f"seed {seed} · run {run}" if run else f"seed {seed}"
