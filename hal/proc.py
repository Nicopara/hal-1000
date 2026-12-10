"""Subprocess plumbing shared by the engine and providers (no Qt).

Hardened relative to a plain ``subprocess`` wrapper:

- child environments are build from an allowlist (plus explicit extras), so
  provider and bench processes do not inherit every secret in the shell;
- every invocation has a wall-clock timeout (killed as a process tree);
- stdout is drained on a thread while stdin is written on another, so a
  chatty child cannot deadlock against a large prompt;
- captured output is bounded — a runaway child cannot grow memory without
  limit (the tail is kept, which is what every consumer actually reads).
"""

import os
import shlex
import shutil
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable

# Environment keys a child legitimately needs. Anything else (API keys for
# unrelated services, tokens, …) stays in the parent unless the caller passes
# it explicitly via ``env_extra`` / an explicit ``env`` mapping.
ENV_ALLOWLIST = (
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC",
    "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
    "LANG", "LC_ALL", "TZ", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
    "PYTHONPATH", "PYTHONHOME", "CARGO_HOME", "RUSTUP_HOME", "DOTNET_ROOT",
    "DOTNET_CLI_HOME", "NUGET_PACKAGES", "GIT_CONFIG_NOSYSTEM", "XDG_CONFIG_HOME",
    "XDG_DATA_HOME", "XDG_CACHE_HOME", "TERM",
    # Windows install locations a build toolchain may consult (MSBuild, the
    # .NET SDK, Vulkan loaders). Locations, not credentials.
    "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "COMMONPROGRAMFILES",
    "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432", "OS", "USERNAME",
)
# Toolchain settings a measured build legitimately varies on (an opt-in
# profiler, a disabled telemetry switch). Matched by prefix, upper-cased, so
# ``DOTNET_CLI_TELEMETRY_OPTOUT`` and ``GODOT_SILENCE_ROOT_WARNING`` ride
# along while ``AWS_SECRET_ACCESS_KEY`` does not.
ENV_PREFIX_ALLOWLIST = (
    "GODOT_", "DOTNET_", "MSBUILD_", "CARGO_", "RUSTUP_", "VULKAN_", "NUGET",
)
# Provider credentials a text/ACP agent may need to reach its own API. These
# are passed only to provider processes (see ``provider_env``), never to the
# builder's bench/gate subprocesses the builder's code can influence.
PROVIDER_ENV_KEYS = (
    "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY",
    "GOOGLE_CLOUD_PROJECT", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_ENDPOINT",
    "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN",
    "AWS_REGION", "AWS_DEFAULT_REGION", "CODEX_API_KEY", "VIBE_API_KEY",
    "NTFY_TOPIC", "NTFY_SERVER", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
    "NO_PROXY", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE",
)
# Provider settings matched by prefix: a custom endpoint such as
# ``ANTHROPIC_BASE_URL`` or ``OPENAI_BASE_URL`` is how many private installs
# reach their model at all, and dropping it would break them silently.
PROVIDER_ENV_PREFIXES = (
    "ANTHROPIC_", "OPENAI_", "GEMINI_", "GOOGLE_", "AZURE_OPENAI_", "AWS_",
    "CODEX_", "VIBE_", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
)

DEFAULT_TIMEOUT_S = 600.0
MAX_OUTPUT_CHARS = 2_000_000
MAX_OUTPUT_LINES = 20_000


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


def child_env(extra: dict | None = None, provider: bool = False, passthrough=()) -> dict:
    """Allowlisted child environment; ``extra`` wins over the allowlist.

    ``passthrough`` names further keys (``NAME`` or ``PREFIX_``) the user has
    opted in to with ``child_env_passthrough`` in the config.
    """
    keys = ENV_ALLOWLIST + (PROVIDER_ENV_KEYS if provider else ())
    prefixes = ENV_PREFIX_ALLOWLIST + (PROVIDER_ENV_PREFIXES if provider else ())
    for item in passthrough or ():
        text = str(item or "").strip().upper()
        if not text:
            continue
        if text.endswith("_"):
            prefixes = (*prefixes, text)
        else:
            keys = (*keys, text)
    env = {}
    for key, value in os.environ.items():
        upper = key.upper()
        if upper in keys or any(upper.startswith(prefix) for prefix in prefixes):
            env[key] = value
    if extra:
        env.update({str(k): str(v) for k, v in extra.items() if v is not None})
    return env


def passthrough_from_config(cfg: dict | None) -> tuple[str, ...]:
    """``child_env_passthrough`` ("NAME, PREFIX_") as a tuple; blank when unset."""
    raw = (cfg or {}).get("child_env_passthrough", "")
    if isinstance(raw, (list, tuple)):
        return tuple(str(item).strip() for item in raw if str(item).strip())
    return tuple(part.strip() for part in str(raw or "").split(",") if part.strip())


def provider_env(extra: dict | None = None, passthrough=()) -> dict:
    return child_env(extra, provider=True, passthrough=passthrough)


def kill_process_tree(proc: subprocess.Popen) -> None:
    """Terminate a child and, on Windows, its whole tree; escalate to kill."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True, timeout=10, creationflags=no_window_flags(),
            )
            return
        except Exception:
            pass
    try:
        proc.terminate()
    except Exception:
        pass
    try:
        proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def run_once(
    cmd: list[str],
    cwd: Path,
    stdin_text: str | None,
    env: dict | None,
    emit: Callable[[str, str], None],
    stop: Callable[[], bool],
    on_proc: Callable[[object], None] | None,
    timeout_s: float | None = None,
    provider_env_flag: bool = False,
) -> tuple[int, str, bool, bool]:
    """One child invocation.

    Returns (rc, output, transport_failed, produced_output). ``transport_failed`` marks a child
    that never consumed its input or could not be started; ``produced_output`` protects against
    retrying a child that already answered (model refusal, context overflow).
    """
    if stop():
        return 130, "Stopped by user.", False, False
    if not cmd:
        return 127, "empty command", True, False
    resolved_cmd = [resolve_bin(cmd[0])] + cmd[1:]
    effective_env = env if env is not None else child_env(provider=provider_env_flag)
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
            env=effective_env,
            creationflags=no_window_flags(),
        )
    except FileNotFoundError as exc:
        emit("err", f"Command not found: {resolved_cmd[0]} ({exc})")
        return 127, str(exc), True, False
    except OSError as exc:
        emit("err", f"Command could not start: {resolved_cmd[0]} ({exc})")
        return 126, str(exc), True, False
    if on_proc:
        on_proc(proc)

    deadline = None if not timeout_s else time.monotonic() + max(1.0, float(timeout_s))
    timed_out = False
    stdin_failed = False

    def write_stdin() -> None:
        nonlocal stdin_failed
        if stdin_text is None or not proc.stdin:
            return
        try:
            proc.stdin.write(stdin_text)
            proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError) as exc:
            stdin_failed = True
            emit(
                "err",
                f"{Path(resolved_cmd[0]).name} closed stdin after {len(stdin_text):,} chars of "
                f"payload ({exc.__class__.__name__}); reading its output for the reason.",
            )
        finally:
            try:
                if proc.stdin:
                    proc.stdin.close()
            except (BrokenPipeError, OSError, ValueError):
                pass

    writer = threading.Thread(target=write_stdin, daemon=True)
    writer.start()

    out_lines: deque[str] = deque(maxlen=MAX_OUTPUT_LINES)
    total_chars = 0
    truncated = False
    assert proc.stdout is not None
    try:
        for line in proc.stdout:
            total_chars += len(line)
            if total_chars > MAX_OUTPUT_CHARS:
                truncated = True
                out_lines.clear()
                total_chars = len(line)
            out_lines.append(line)
            clean = line.rstrip()
            if clean:
                emit("raw", clean)
            if stop():
                emit("warn", "Stop requested; terminating child process tree.")
                kill_process_tree(proc)
                break
            if deadline is not None and time.monotonic() > deadline:
                timed_out = True
                emit("err", f"{Path(resolved_cmd[0]).name} timed out after {timeout_s:.0f}s; killing it.")
                kill_process_tree(proc)
                break
    except (BrokenPipeError, OSError, ValueError):
        pass

    try:
        rc = proc.wait(timeout=15 if (timed_out or stop()) else None)
    except subprocess.TimeoutExpired:
        kill_process_tree(proc)
        try:
            rc = proc.wait(timeout=10)
        except Exception:
            rc = -1
    writer.join(timeout=2)
    if on_proc:
        on_proc(None)
    out = "".join(out_lines)
    if truncated:
        out = "[output truncated: child produced more than the capture bound]\n" + out
    produced_output = bool(out.strip())
    if timed_out:
        out += f"\n[HAL: child killed after {timeout_s:.0f}s timeout]"
        return 124, out, True, produced_output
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
    timeout_s: float | None = None,
    provider_env_flag: bool = False,
) -> tuple[int, str]:
    """Run a child, retrying only transport failures that produced no output."""
    emit = log or (lambda _level, _text: None)
    stop = should_stop or (lambda: False)
    effective_timeout = DEFAULT_TIMEOUT_S if timeout_s is None else timeout_s

    rc, out, transport_failed, produced_output = run_once(
        cmd, cwd, stdin_text, env, emit, stop, on_proc,
        timeout_s=effective_timeout, provider_env_flag=provider_env_flag,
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
            cmd, cwd, stdin_text, env, emit, stop, on_proc,
            timeout_s=effective_timeout, provider_env_flag=provider_env_flag,
        )
    return rc, out
