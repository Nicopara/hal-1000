"""Content-addressed per-file audit cache (no Qt).

Lives beside the app, never inside the audited repo: writing there would dirty the git tree the
pre-flight depends on. The key is the file's content hash plus a salt of auditor rubric + model,
so a rubric or model change invalidates everything at once.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

CACHE_VERSION = 1


def file_digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def identity_salt(rubric: str, model: str) -> str:
    return hashlib.sha256(f"v{CACHE_VERSION}\n{rubric}\n{model}".encode("utf-8")).hexdigest()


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
        path = self._path(rel, digest)
        if not path.is_file():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None
        return payload if isinstance(payload, list) else None

    def put(self, rel: str, digest: str, findings: list[dict]) -> None:
        if not self.enabled:
            return
        try:
            self._path(rel, digest).write_text(
                json.dumps(findings, indent=2), encoding="utf-8"
            )
        except OSError:
            pass
