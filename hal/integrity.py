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
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from .storage import load_json

PINS_FILENAME = "gate_pins.json"


def appdata_dir() -> Path:
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME") or str(Path.home())
    return Path(base) / "HAL"


def pin_store_path(explicit: str = "") -> Path:
    raw = str(explicit or "").strip()
    if raw:
        return Path(raw)
    return appdata_dir() / PINS_FILENAME


def protected_roots(cfg: dict | None = None, app_dir: Path | str | None = None, repo: Path | str | None = None) -> list[Path]:
    """HAL's own surfaces, which no agent tool call may touch.

    The app code, the prompt specs, the gate pins and the stack catalog are
    what decide pass/fail; an agent that can edit them can edit its own
    judge. When the install directory does not contain the repository the
    whole directory is denied; when HAL lives *inside* the user's repo (a
    clone in a subfolder, or the repo root itself) only HAL's own paths are,
    so the builder can still work on the project around them.
    """
    cfg = cfg or {}
    app = Path(app_dir) if app_dir else Path(__file__).resolve().parent.parent
    own = [
        app / "hal",
        app / "tools",
        app / "prompts",
        app / "presets",
        app / "stacks",
        app / "workspaces",
        app / "hal_app.py",
    ]
    for key in (
        "auditor_md_path", "builder_md_path", "invariants_md_path",
        "system_auditor_path", "system_builder_path", "system_chat_path",
    ):
        raw = str(cfg.get(key, "") or "").strip()
        if raw:
            own.append(Path(raw))
    # When HAL lives inside the user's repo only HAL's own paths can be
    # denied (the project around them is the builder's workplace); otherwise
    # the whole install directory is off limits as well.
    roots = [app, *own] if not _contains(app, repo) else list(own)
    roots.append(pin_store_path(str(cfg.get("gate_pin_file", "") or "")))
    return [root for root in roots if str(root)]


def _contains(parent: Path, child: Path | str | None) -> bool:
    """True when ``child`` exists and lies inside (or equals) ``parent``."""
    if child is None or not str(child).strip():
        return False
    try:
        parent_resolved = Path(parent).resolve(strict=False)
        child_resolved = Path(child).resolve(strict=False)
        child_resolved.relative_to(parent_resolved)
        return True
    except (OSError, ValueError):
        return False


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
    # Set by ``load``: a corrupt pin file is backed up and reported here, and
    # the store loads empty, which makes every gate "unpinned" and therefore
    # blocking instead of quietly trusting whatever is on disk.
    errors: list = field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> "PinStore":
        path = Path(path)
        errors: list[str] = []
        payload = load_json(path, {}, on_error=errors.append)
        pins: dict = {}
        if isinstance(payload, dict):
            pins = dict(payload.get("pins") or {})
        return cls(path=path, pins=pins, errors=errors)

    def save(self) -> None:
        from .storage import atomic_write_json

        payload = {
            "version": 1,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "pins": self.pins,
        }
        atomic_write_json(self.path, payload)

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
    """The files a trustworthy pass depends on: the gate implementations, the
    dispatcher that selects them, the standalone tools wrappers, and any
    external bench script. Pinning only the bridge (as before) left
    ``gate_modes.py``/``gate_registry.py`` — the code that decides pass/fail —
    editable without tripping a pin."""
    app_dir = Path(app_dir)
    targets = [
        app_dir / "hal" / "godot_gate_impl.py",
        app_dir / "hal" / "cargo_gate_impl.py",
        app_dir / "hal" / "crlf_guard_impl.py",
        app_dir / "hal" / "gates.py",
        app_dir / "hal" / "gate_modes.py",
        app_dir / "hal" / "gate_registry.py",
        app_dir / "tools" / "godot_csharp_gate.py",
        app_dir / "tools" / "cargo_gate.py",
        app_dir / "tools" / "crlf_guard.py",
    ]
    bench = str(bench_path or "").strip()
    if bench:
        targets.append(Path(bench))
    return targets
