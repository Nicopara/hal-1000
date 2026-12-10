"""One git helper for the whole package (no Qt).

Engine, sandbox, capture, chat, audit and the tools scripts each grew their
own ``_git`` wrapper with slightly different timeout/flag behaviour. This is
the single implementation: bounded runtime, no console window on Windows,
UTF-8 output whatever the console code page is, and paths that are never
octal-quoted (``core.quotePath=false``), so a non-ASCII file name is the same
string here and on disk.

Failure semantics matter as much as convenience. ``git status`` that cannot
run (no repository, no git, a timeout) returns ``""`` from ``git_text``, which
a caller can easily misread as "nothing is dirty". ``git_result`` therefore
reports such failures as a non-zero exit code (124 timeout, 127 could not
start) and ``git_status`` hands back an explicit ``ok`` flag; the clean-tree
pre-flight and the power-action guard both refuse on it instead of passing.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from .proc import no_window_flags, resolve_bin

GIT_TIMEOUT_S = 30.0


def _command(*args: str) -> list[str]:
    return [resolve_bin("git"), "-c", "core.quotePath=false", *args]


def git_text(repo: Path | str, *args: str, timeout: float = GIT_TIMEOUT_S) -> str:
    """Stripped stdout of one git command (``""`` when it produced nothing or failed)."""
    return (git_result(repo, *args, timeout=timeout).stdout or "").strip()


def git_result(repo: Path | str, *args: str, timeout: float = GIT_TIMEOUT_S) -> subprocess.CompletedProcess:
    """Run one git command and return its exit code, stdout and stderr.

    Never raises: a git that cannot start or does not answer in time comes
    back as ``returncode`` 127 / 124 with the reason on stderr.
    """
    command = _command(*args)
    try:
        return subprocess.run(
            command,
            cwd=str(repo),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=max(1.0, float(timeout)),
            creationflags=no_window_flags(),
        )
    except subprocess.TimeoutExpired as exc:
        label = args[0] if args else ""
        return subprocess.CompletedProcess(
            command, 124, exc.stdout or "", f"git {label} timed out after {float(timeout):.0f}s"
        )
    except OSError as exc:
        return subprocess.CompletedProcess(command, 127, "", str(exc))


def git_head(repo: Path | str) -> str:
    return git_text(repo, "rev-parse", "HEAD")


def git_branch(repo: Path | str) -> str:
    return git_text(repo, "rev-parse", "--abbrev-ref", "HEAD")


def git_snapshot(repo: Path | str) -> dict:
    return {"head": git_head(repo), "branch": git_branch(repo)}


def parse_porcelain(out: str) -> list[tuple[str, str]]:
    """``(XY status, repo-relative path)`` per ``git status --porcelain`` line.

    A rename or copy reports its *destination*; the source is only history.
    """
    entries: list[tuple[str, str]] = []
    for line in (out or "").splitlines():
        if len(line) <= 3:
            continue
        path = line[3:].strip().strip('"').replace("\\", "/")
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        entries.append((line[:2], path))
    return entries


def git_status(repo: Path | str, timeout: float = GIT_TIMEOUT_S) -> tuple[bool, list[tuple[str, str]]]:
    """``(ok, entries)`` for ``git status --porcelain``.

    ``ok`` is false when git could not answer, which callers must treat as
    "unknown", never as "clean".
    """
    proc = git_result(repo, "status", "--porcelain", timeout=timeout)
    if proc.returncode != 0:
        return False, []
    return True, parse_porcelain(proc.stdout or "")


def changed_files(repo: Path | str, timeout: float = GIT_TIMEOUT_S) -> list[str]:
    """``git status --porcelain`` paths, rename targets only.

    An empty list here can also mean git failed; anything that *decides* on
    cleanliness must use ``git_status`` and check its ``ok`` flag.
    """
    _ok, entries = git_status(repo, timeout=timeout)
    return [path for _status, path in entries]
