"""Gate pins and run baselines (no Qt).

Hashing here is *not* a comparison against GitHub. It is a local trust-on-first-use pin: when the
human accepts the gate tooling, HAL records its digest in the user profile; a later run refuses if
the file differs. A second check runs at artifact time, because a file can change *during* a run.

This raises the bar against accidents and prompt-injected edits. It does not stop an agent that can
write to these paths: same user, same permissions. That requires an OS boundary, which HAL does not
pretend to have.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

PINS_FILENAME = "gate_pins.json"


def appdata_dir() -> Path:
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME") or str(Path.home())
    return Path(base) / "HAL"


def pin_store_path(explicit: str = "") -> Path:
    raw = str(explicit or "").strip()
    if raw:
        return Path(raw)
    return appdata_dir() / PINS_FILENAME


def file_digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def describe_targets(paths: list[Path]) -> list[dict]:
    described = []
    for path in paths:
        path = Path(path)
        if not path.is_file():
            described.append({"path": str(path), "digest": "", "exists": False})
            continue
        described.append({"path": str(path), "digest": file_digest(path), "exists": True})
    return described


@dataclass
class PinStore:
    """Digests of the files a gate pass depends on, kept outside the workspace."""

    path: Path
    pins: dict = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> "PinStore":
        path = Path(path)
        pins: dict = {}
        if path.is_file():
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                payload = {}
            if isinstance(payload, dict):
                pins = dict(payload.get("pins") or {})
        return cls(path=path, pins=pins)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "pins": self.pins,
        }
        self.path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def pin(self, paths: list[Path]) -> dict:
        """Record the current digests. Only an explicit human action should call this."""
        self.pins = {item["path"]: item["digest"] for item in describe_targets(paths) if item["exists"]}
        self.save()
        return dict(self.pins)

    def verify(self, paths: list[Path]) -> list[dict]:
        findings = []
        for item in describe_targets(paths):
            expected = self.pins.get(item["path"])
            if expected is None:
                findings.append({**item, "expected": "", "status": "unpinned"})
            elif not item["exists"]:
                findings.append({**item, "expected": expected, "status": "missing"})
            elif item["digest"] != expected:
                findings.append({**item, "expected": expected, "status": "changed"})
            else:
                findings.append({**item, "expected": expected, "status": "ok"})
        return findings

    def blocking(self, paths: list[Path]) -> list[dict]:
        """Anything a pass must not be trusted on: drift, a vanished file, or an unpinned gate."""
        return [finding for finding in self.verify(paths) if finding["status"] != "ok"]


def gate_targets(app_dir: Path, bench_path: str = "") -> list[Path]:
    """The files a trustworthy pass depends on: the gate module and any external bench script."""
    app_dir = Path(app_dir)
    targets = [
        app_dir / "tools" / "godot_csharp_gate.py",
        app_dir / "tools" / "cargo_gate.py",
        app_dir / "hal" / "gates.py",
    ]
    bench = str(bench_path or "").strip()
    if bench:
        targets.append(Path(bench))
    return targets
