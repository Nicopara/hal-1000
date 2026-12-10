"""Atomic state persistence shared by the UI, CLI and engine (no Qt).

Every HAL state file (config, queue, profiles, pins, cache entries, run
artifacts) goes through here: write to a sibling temp file, fsync, then
``os.replace`` over the target. A crash mid-save can therefore never truncate
the only copy. Corrupt JSON is backed up to ``<name>.corrupt-<stamp>.bak``
and reported through ``on_error`` instead of being silently replaced with
defaults on the next save.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Callable

_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(path: Path) -> threading.Lock:
    key = str(Path(path).resolve())
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _LOCKS[key] = lock
        return lock


def atomic_write_text(path: Path | str, text: str, encoding: str = "utf-8") -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    with _lock_for(path):
        try:
            with tmp.open("w", encoding=encoding, newline="") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, path)
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
    return path


def atomic_write_json(path: Path | str, payload, indent: int = 2) -> Path:
    return atomic_write_text(path, json.dumps(payload, indent=indent, ensure_ascii=False) + "\n")


def backup_corrupt(path: Path | str) -> Path | None:
    path = Path(path)
    if not path.is_file():
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = path.with_name(f"{path.name}.corrupt-{stamp}.bak")
    try:
        backup.write_bytes(path.read_bytes())
        return backup
    except OSError:
        return None


def load_json(
    path: Path | str,
    default,
    on_error: Callable[[str], None] | None = None,
):
    """Load JSON, returning ``default`` on absence.

    On a parse error the corrupt file is backed up next to the original and
    ``on_error`` (if given) is told, so the caller can surface it instead of
    quietly overwriting the user's state on the next save.
    """
    path = Path(path)
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        backup = backup_corrupt(path)
        message = f"corrupt JSON in {path}: {exc}"
        if backup is not None:
            message += f" (backup: {backup})"
        if on_error is not None:
            on_error(message)
        return default


def append_line(path: Path | str, line: str) -> None:
    """Append one line with a single write under a per-path lock."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock_for(path):
        with path.open("a", encoding="utf-8", newline="") as handle:
            handle.write(line if line.endswith("\n") else line + "\n")
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass


def jsonl_keys(path: Path | str, key_fields: tuple[str, ...]) -> set[tuple]:
    """Stream a JSONL file collecting only the dedupe key tuples.

    Falls back to a small in-process cache keyed by (path, mtime, size) so
    repeated appends in one process do not rescan the whole file each time.
    """
    path = Path(path)
    if not path.is_file():
        return set()
    try:
        stat = path.stat()
        cache_key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size)
    except OSError:
        cache_key = None
    if cache_key is not None:
        cached = _KEY_CACHE.get(cache_key)
        if cached is not None:
            return cached
    keys: set[tuple] = set()
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    keys.add(tuple(row.get(field) for field in key_fields))
    except OSError:
        return keys
    if cache_key is not None:
        _KEY_CACHE.clear()
        _KEY_CACHE[cache_key] = keys
    return keys


_KEY_CACHE: dict[tuple, set[tuple]] = {}
