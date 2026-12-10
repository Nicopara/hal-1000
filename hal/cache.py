"""Content-addressed per-file audit cache (no Qt).

Lives beside the app, never inside the audited repo: writing there would dirty the git tree the
pre-flight depends on. The key is the file's content hash plus a salt over everything that
changes what the auditor would say — rubric, invariants, system prompt, intent, model,
transport/command, stripping version and stack scanner. Changing any of them invalidates the
cache at once instead of quietly reusing findings computed under different rules.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .storage import atomic_write_json, load_json

CACHE_VERSION = 2


def file_digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def identity_salt(
    rubric: str,
    model: str,
    invariants: str = "",
    system_prompt: str = "",
    intent: str = "",
    transport: str = "",
    command: str = "",
    stripping_version: int | str = 0,
    scanner: str = "",
) -> str:
    parts = [
        f"v{CACHE_VERSION}",
        f"rubric={rubric or ''}",
        f"model={model or ''}",
        f"invariants={invariants or ''}",
        f"system={system_prompt or ''}",
        f"intent={intent or ''}",
        f"transport={transport or ''}",
        f"command={command or ''}",
        f"stripping={stripping_version}",
        f"scanner={scanner or ''}",
    ]
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


class AuditCache:
    def __init__(self, base_dir: Path, salt: str, enabled: bool = True):
        self.enabled = enabled
        self.root = Path(base_dir) / "cache" / "audit" / salt[:16]
        if self.enabled:
            self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, rel: str, digest: str) -> Path:
        key = hashlib.sha256(f"{rel}\n{digest}".encode("utf-8")).hexdigest()
        return self.root / f"{key}.json"

    def get(self, rel: str, digest: str) -> list[dict] | None:
        if not self.enabled:
            return None
        payload = load_json(self._path(rel, digest), None)
        return payload if isinstance(payload, list) else None

    def put(self, rel: str, digest: str, findings: list[dict]) -> None:
        if not self.enabled:
            return
        try:
            atomic_write_json(self._path(rel, digest), findings)
        except OSError:
            pass
