"""Subprocess plumbing shared by the engine and providers (no Qt)."""

import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable


def resolve_bin(name: str) -> str:
    return shutil.which(name) or name


def split_command(raw: str) -> list[str]:
    r"""Split a user-supplied command line without eating Windows path separators.

    ``shlex.split`` treats ``\`` as an escape, so ``C:\Python\python.exe x.py`` becomes
    ``C:Pythonpython.exe``. On Windows, backslashes are path separators and only quotes group.
    """
    raw = (raw or "").strip()
    if not raw:
        return []
    if os.name != "nt":
        return shlex.split(raw)
    parts: list[str] = []
    buffer: list[str] = []
    quote: str | None = None
    for char in raw:
        if quote:
            if char == quote:
                quote = None
            else:
                buffer.append(char)
        elif char in ('"', "'"):
            quote = char
        elif char.isspace():
            if buffer:
                parts.append("".join(buffer))
                buffer = []
        else:
            buffer.append(char)
    if buffer:
        parts.append("".join(buffer))
    return parts


def no_window_flags() -> int:
    if os.name == "nt":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0


def run_once(
    cmd: list[str],
    cwd: Path,
    stdin_text: str | None,
    env: dict | None,
    emit: Callable[[str, str], None],
    stop: Callable[[], bool],
    on_proc: Callable[[object], None] | None,
) -> tuple[int, str, bool, bool]:
    """One child invocation.

    Returns (rc, output, transport_failed, produced_output). ``transport_failed`` marks a child
    that never consumed its input or could not be started; ``produced_output`` protects against
    retrying a child that already answered (model refusal, context overflow).
    """
    if stop():
        return 130, "Stopped by user.", False, False
    resolved_cmd = [resolve_bin(cmd[0])] + cmd[1:]
    try:
        proc = subprocess.Popen(
            resolved_cmd,
            cwd=str(cwd),
            stdin=subprocess.PIPE if stdin_text is not None else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            creationflags=no_window_flags(),
        )
    except FileNotFoundError as exc:
        emit("err", f"Command not found: {resolved_cmd[0]} ({exc})")
        return 127, str(exc), True, False
    if on_proc:
        on_proc(proc)

    out_chunks: list[str] = []
    stdin_failed = False
    if stdin_text is not None and proc.stdin:
        try:
            proc.stdin.write(stdin_text)
            proc.stdin.close()
        except (BrokenPipeError, OSError, ValueError) as exc:
            # The child exited before consuming the whole payload. Its output still explains
            # why, so keep draining stdout instead of letting the write kill the worker.
            stdin_failed = True
            emit(
                "err",
                f"{Path(resolved_cmd[0]).name} closed stdin after {len(stdin_text):,} chars of "
                f"payload ({exc.__class__.__name__}); reading its output for the reason.",
            )
            try:
                proc.stdin.close()
            except (BrokenPipeError, OSError, ValueError):
                pass

    assert proc.stdout is not None
    for line in proc.stdout:
        out_chunks.append(line)
        clean = line.rstrip()
        if clean:
            emit("raw", clean)
        if stop():
            proc.terminate()
            break

    rc = proc.wait()
    if on_proc:
        on_proc(None)
    out = "".join(out_chunks)
    produced_output = bool(out.strip())
    if stdin_failed and not produced_output:
        out = f"Child exited with {rc} before reading the full payload."
    return rc, out, (stdin_failed or rc in (126, 127)), produced_output


def run_process(
    cmd: list[str],
    cwd: Path,
    stdin_text: str | None = None,
    env: dict | None = None,
    retries: int = 0,
    log: Callable[[str, str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    on_proc: Callable[[object], None] | None = None,
) -> tuple[int, str]:
    """Run a child, retrying only transport failures that produced no output."""
    emit = log or (lambda _level, _text: None)
    stop = should_stop or (lambda: False)

    rc, out, transport_failed, produced_output = run_once(
        cmd, cwd, stdin_text, env, emit, stop, on_proc
    )
    attempt = 0
    while transport_failed and not produced_output and attempt < retries and not stop():
        attempt += 1
        emit(
            "warn",
            f"{Path(cmd[0]).name} never started cleanly (rc={rc}); retry {attempt}/{retries}...",
        )
        time.sleep(2)
        rc, out, transport_failed, produced_output = run_once(
            cmd, cwd, stdin_text, env, emit, stop, on_proc
        )
    return rc, out
