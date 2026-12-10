"""Minimal ACP (Agent Client Protocol) client over stdio JSON-RPC. No Qt, no SDK.

Implements the subset HAL needs: initialize, session/new, session/prompt, streaming
session/update notifications, and answering session/request_permission per a role policy.
"""

from __future__ import annotations

import base64
import json
import queue
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

from collections import deque

from .proc import child_env, kill_process_tree, no_window_flags, resolve_bin

PROTOCOL_VERSION = 1
MAX_STDERR_LINES = 200
PermissionPolicy = Callable[[dict], str | None]

IMAGE_MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

# Tools a read-only reviewer may use. Anything else is denied by name before the agent can try.
READ_ONLY_KINDS = {"read", "search", "list", "fetch", "think", "info", "glob", "grep"}
MUTATING_HINTS = (
    "write", "edit", "create", "delete", "remove", "move", "rename", "patch", "apply",
    "mkdir", "touch", "chmod", "truncate", "append",
)
EXECUTING_HINTS = (
    "execute", "exec", "run", "run_command", "terminal", "shell", "command", "bash",
    "powershell", "build", "test", "install", "spawn",
)
NETWORK_HINTS = ("http://", "https://", "curl", "wget", "fetch_url", "web_search", "browser", "mcp")


def text_block(text: str) -> dict:
    return {"type": "text", "text": text}


def image_block(path: Path, dialect: str = "flat") -> dict:
    """Encode a PNG as an ACP image block.

    Two shapes are in the wild. The spec nests the payload under ``source``; Antigravity's ACP
    server (verified 1.5.27) instead wants ``data`` and ``mimeType`` on the block itself and
    rejects the nested form with "image: data is required". ``dialect='source'`` selects the
    spec shape for agents that expect it.
    """
    path = Path(path)
    media_type = IMAGE_MEDIA_TYPES.get(path.suffix.lower())
    if media_type is None:
        raise AcpError(f"unsupported image type: {path.suffix or '(none)'}")
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    if dialect == "source":
        return {"type": "image", "source": {"type": "base64", "mediaType": media_type, "data": data}}
    return {"type": "image", "data": data, "mimeType": media_type}


def prompt_blocks(
    text: str | None = None, images: list[Path] | None = None, dialect: str = "flat"
) -> list[dict]:
    """Text first, images last: the volatile part of a prompt belongs at the tail."""
    blocks: list[dict] = []
    if text:
        blocks.append(text_block(text))
    for image in images or []:
        blocks.append(image_block(Path(image), dialect=dialect))
    return blocks


class AcpError(RuntimeError):
    pass


class PromptResult:
    def __init__(self, stop_reason: str, text: str, chunks: int):
        self.stop_reason = stop_reason
        self.text = text
        self.chunks = chunks


def allow_all(_request: dict) -> str | None:
    return "allow"


def deny_all(_request: dict) -> str | None:
    return None


PATH_KEYS = (
    "path", "file", "filepath", "file_path", "uri", "url", "target", "destination", "source",
    "old_path", "new_path", "relativepath", "relpath", "workspacepath",
    "relative_workspace_path", "filename", "dir", "directory", "folder", "cwd",
)


def _iter_strings(value, depth: int = 0):
    if depth > 4:
        return
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _iter_strings(item, depth + 1)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _iter_strings(item, depth + 1)


def _tool_paths(raw_input, base: Path | None = None) -> list[Path]:
    """Candidate filesystem paths mentioned in a permission request.

    A relative path is the agent's, so it is anchored at the session cwd
    (``base``) rather than at HAL's own working directory, which is wherever
    the app happened to be launched from.
    """
    found: list[Path] = []
    if isinstance(raw_input, dict):
        stack = [raw_input]
        while stack:
            current = stack.pop()
            if isinstance(current, dict):
                for key, value in current.items():
                    lowered = str(key).lower()
                    if lowered in PATH_KEYS and isinstance(value, str) and value.strip():
                        text = value.strip()
                        if text.startswith("file://"):
                            text = text[len("file://"):]
                        candidate = Path(text)
                        if base is not None and not candidate.is_absolute():
                            candidate = Path(base) / candidate
                        found.append(candidate)
                    elif isinstance(value, (dict, list)):
                        stack.append(value)
            elif isinstance(current, list):
                stack.extend(current)
    return found


def _resolved(path: Path) -> Path:
    try:
        return path.resolve(strict=False)
    except OSError:
        return path.absolute()


def _inside(path: Path, roots) -> bool:
    resolved = _resolved(path)
    for root in roots:
        if not root:
            continue
        root_resolved = _resolved(Path(root))
        try:
            resolved.relative_to(root_resolved)
            return True
        except ValueError:
            continue
    return False


def _denied_surface(path: Path, app_roots=()) -> bool:
    """HAL's own code, prompts, pin store and any ``.git`` are never tool targets."""
    parts = {part.lower() for part in _resolved(path).parts}
    if ".git" in parts:
        return True
    return _inside(path, app_roots)


def readonly_policy(
    request: dict,
    repo: Path | None = None,
    allowed_read_roots=(),
    deny_roots=(),
) -> str | None:
    """Allow inspection inside the repo (or explicit read roots); deny the rest.

    Path-aware successor to the old substring check: a read tool pointed
    outside the repo is denied even when its kind/title look innocent, and
    anything mutating or executing is denied outright. HAL's own surfaces in
    ``deny_roots`` (app code, prompt specs, gate pins) and every ``.git`` are
    off limits even when they sit inside the repo. Requests without a
    discernible path keep the legacy verb check so tool shapes we have not
    seen still fail closed on writes.
    """
    tool = request.get("tool_call") or {}
    kind = str(tool.get("kind") or "").strip().lower()
    title = str(tool.get("title") or "").strip().lower()
    raw_input = tool.get("rawInput")
    haystack = " ".join([kind, title, str(raw_input)[:400] if raw_input else ""]).lower()
    if any(hint in haystack for hint in MUTATING_HINTS + EXECUTING_HINTS + NETWORK_HINTS):
        return None
    if kind not in READ_ONLY_KINDS:
        return None
    roots = [repo] if repo else []
    roots.extend(allowed_read_roots or ())
    paths = _tool_paths(raw_input, repo)
    if paths and roots:
        return "allow" if all(_inside(p, roots) and not _denied_surface(p, deny_roots) for p in paths) else None
    if paths and not roots:
        # No boundary configured at all: only the verb check stands between
        # this agent and the filesystem, so deny rather than guess.
        return None
    return "allow"


def sandboxed_builder_policy(
    request: dict,
    repo: Path | None = None,
    allowed_folders=(),
    deny_roots=(),
) -> str | None:
    """Allow reading/editing inside the write jail; deny execution, network,
    and any path outside ``repo`` + ``allowed_folders`` (or on the deny list:
    HAL's app dir, prompts, pin store, ``.git``).

    The builder needs file writes to do its job; it does not need a general
    shell to edit a file. Denying execution keeps the agent inside the write
    jail for real, instead of relying on a post-hoc git revert after it has
    already run something.

    A write whose target path cannot be read from the request is denied once
    a repository boundary exists: HAL cannot jail what it cannot see. Without
    a boundary (``repo is None``) only the verb check applies, as before.
    """
    tool = request.get("tool_call") or {}
    kind = str(tool.get("kind") or "").strip().lower()
    title = str(tool.get("title") or "").strip().lower()
    raw_input = tool.get("rawInput")
    haystack = " ".join([kind, title, str(raw_input)[:400] if raw_input else ""]).lower()
    if any(hint in haystack for hint in EXECUTING_HINTS + NETWORK_HINTS):
        return None
    is_read = kind in READ_ONLY_KINDS
    is_write = any(hint in haystack for hint in MUTATING_HINTS)
    if not is_read and not is_write:
        return None
    if repo is None:
        return "allow" if (is_read or is_write) else None
    paths = _tool_paths(raw_input, repo)
    if not paths:
        # Reads without a path (a directory listing of the session cwd) are
        # harmless; a write HAL cannot locate is not something it can jail.
        return "allow" if is_read and not is_write else None
    if any(_denied_surface(p, deny_roots) for p in paths):
        return None
    if is_write:
        write_roots = [Path(repo) / folder for folder in (allowed_folders or ())]
        if not write_roots:
            write_roots = [Path(repo)]
        if not all(_inside(p, write_roots) for p in paths):
            return None
    else:
        # Reads anywhere inside the repo are fine; reads outside it are
        # not the builder's business.
        if not all(_inside(p, [Path(repo)]) for p in paths):
            return None
    return "allow"


def make_readonly_policy(
    repo: Path | None = None,
    allowed_read_roots=(),
    deny_roots=(),
) -> PermissionPolicy:
    def policy(request: dict) -> str | None:
        return readonly_policy(request, repo=repo, allowed_read_roots=allowed_read_roots, deny_roots=deny_roots)

    return policy


def make_builder_policy(repo: Path | None = None, allowed_folders=(), deny_roots=()) -> PermissionPolicy:
    def policy(request: dict) -> str | None:
        return sandboxed_builder_policy(request, repo=repo, allowed_folders=allowed_folders, deny_roots=deny_roots)

    return policy


class AcpClient:
    def __init__(
        self,
        command: list[str],
        cwd: Path,
        timeout: float = 300.0,
        log: Callable[[str, str], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
        policy: PermissionPolicy = deny_all,
        env: dict | None = None,
        max_seconds: float | None = None,
    ):
        # npm-installed agents are .cmd shims on Windows; the bare name is a shell script that
        # CreateProcess cannot launch.
        self.command = [resolve_bin(command[0]), *list(command[1:])] if command else []
        self.cwd = Path(cwd)
        self.timeout = float(timeout)
        self.max_seconds = float(max_seconds) if max_seconds is not None else 1800.0
        self.log = log or (lambda _level, _text: None)
        self.should_stop = should_stop or (lambda: False)
        self.policy = policy
        self.env = env
        self._proc: subprocess.Popen | None = None
        self._messages: queue.Queue = queue.Queue()
        self._stderr: deque[str] = deque(maxlen=MAX_STDERR_LINES)
        self._threads: list[threading.Thread] = []
        self._next_id = 0

    # -- lifecycle ---------------------------------------------------------
    def start(self) -> None:
        try:
            self._proc = subprocess.Popen(
                self.command,
                cwd=str(self.cwd),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=self.env if self.env is not None else child_env(provider=True),
                creationflags=no_window_flags(),
            )
        except FileNotFoundError as exc:
            raise AcpError(f"agent not found: {self.command[0]} ({exc})") from exc
        except OSError as exc:
            raise AcpError(f"agent could not start: {self.command[0]} ({exc})") from exc
        self._threads = [
            threading.Thread(target=self._read_stdout, daemon=True),
            threading.Thread(target=self._read_stderr, daemon=True),
        ]
        for thread in self._threads:
            thread.start()

    def close(self) -> None:
        if self._proc and self._proc.poll() is None:
            kill_process_tree(self._proc)
        self._proc = None

    def alive(self) -> bool:
        return bool(self._proc and self._proc.poll() is None)

    def __enter__(self) -> "AcpClient":
        self.start()
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    # -- io ---------------------------------------------------------------
    def _read_stdout(self) -> None:
        assert self._proc and self._proc.stdout
        for line in self._proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                self._messages.put(json.loads(line))
            except json.JSONDecodeError:
                self.log("raw", line)

    def _read_stderr(self) -> None:
        assert self._proc and self._proc.stderr
        for line in self._proc.stderr:
            self._stderr.append(line.rstrip())

    def _send(self, payload: dict) -> None:
        if not self._proc or not self._proc.stdin:
            raise AcpError("agent is not running")
        try:
            self._proc.stdin.write(json.dumps(payload) + "\n")
            self._proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError) as exc:
            raise AcpError(f"agent stdin closed ({exc.__class__.__name__}): {exc}") from exc

    def _stderr_tail(self) -> str:
        return "\n".join(self._stderr[-20:])

    # -- jsonrpc ----------------------------------------------------------
    def _request(self, method: str, params: dict, on_update: Callable | None = None):
        self._next_id += 1
        request_id = self._next_id
        self._send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        started = time.time()
        # A stall clock, not a stopwatch: any traffic proves the agent is alive, so a four-minute
        # think is fine and only true silence kills the turn.
        stall_deadline = started + self.timeout
        while True:
            if self.should_stop():
                raise AcpError("stopped by user")
            now = time.time()
            if self.max_seconds is not None and now - started > self.max_seconds:
                raise AcpError(f"{method} exceeded {self.max_seconds:.0f}s\n{self._stderr_tail()}")
            remaining = stall_deadline - now
            if remaining <= 0:
                raise AcpError(
                    f"{method} stalled: no traffic for {self.timeout:.0f}s\n{self._stderr_tail()}"
                )
            try:
                message = self._messages.get(timeout=min(1.0, remaining))
            except queue.Empty:
                continue
            stall_deadline = time.time() + self.timeout
            if message.get("id") == request_id:
                if "error" in message:
                    raise AcpError(str(message["error"].get("message") or message["error"]))
                return message.get("result") or {}
            self._handle_incoming(message, on_update)

    def _handle_incoming(self, message: dict, on_update: Callable | None) -> None:
        method = message.get("method")
        if method is None:
            return
        if "id" in message:
            self._handle_server_request(message)
            return
        if method == "session/update" and on_update:
            update = (message.get("params") or {}).get("update") or {}
            kind = str(update.get("sessionUpdate") or "")
            content = update.get("content") or {}
            text = content.get("text") if isinstance(content, dict) else ""
            on_update(kind, text or "")

    def _handle_server_request(self, message: dict) -> None:
        method = message.get("method")
        request_id = message.get("id")
        if method == "session/request_permission":
            options = (message.get("params") or {}).get("options") or []
            tool_call = (message.get("params") or {}).get("toolCall") or {}
            allowed = self.policy({"tool_call": tool_call, "options": options})
            chosen = None
            if allowed:
                for option in options:
                    if option.get("optionId") == allowed or str(option.get("kind", "")).startswith("allow"):
                        chosen = option.get("optionId")
                        break
            self.log(
                "acp",
                f"permission {'granted' if chosen else 'denied'}: "
                f"{tool_call.get('title') or tool_call.get('kind') or 'request'}",
            )
            result = (
                {"outcome": {"outcome": "selected", "optionId": chosen}}
                if chosen
                else {"outcome": {"outcome": "cancelled"}}
            )
            self._send({"jsonrpc": "2.0", "id": request_id, "result": result})
            return
        self._send(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": -32601, "message": f"unsupported client method: {method}"},
            }
        )

    # -- ACP surface ------------------------------------------------------
    def initialize(self) -> dict:
        result = self._request(
            "initialize",
            {"protocolVersion": PROTOCOL_VERSION, "clientCapabilities": {}},
        )
        agent = result.get("agentInfo") or {}
        self.log(
            "acp",
            f"handshake ok: {agent.get('name', 'unknown agent')} {agent.get('version', '')}".strip(),
        )
        return result

    def new_session(self) -> str:
        result = self._request("session/new", {"cwd": str(self.cwd), "mcpServers": []})
        session_id = result.get("sessionId")
        if not session_id:
            raise AcpError("agent returned no sessionId")
        return str(session_id)

    def prompt(
        self,
        session_id: str,
        prompt: str | list[dict],
        on_update: Callable | None = None,
        images: list[Path] | None = None,
        image_dialect: str = "flat",
    ) -> PromptResult:
        blocks = [text_block(prompt)] if isinstance(prompt, str) else list(prompt)
        if images:
            blocks.extend(image_block(Path(image), dialect=image_dialect) for image in images)
        collected: list[str] = []
        counter = {"chunks": 0}

        def forward(kind: str, chunk: str) -> None:
            if kind == "agent_message_chunk" and chunk:
                collected.append(chunk)
                counter["chunks"] += 1
            if on_update:
                on_update(kind, chunk)

        result = self._request(
            "session/prompt",
            {"sessionId": session_id, "prompt": blocks},
            on_update=forward,
        )
        stop_reason = str(result.get("stopReason") or "end_turn")
        return PromptResult(stop_reason, "".join(collected), counter["chunks"])


class AcpSession:
    """One long-lived agent process and one session, reused across conversational turns.

    ``run_acp`` is deliberately stateless (one audit, one handshake); a chat needs the opposite,
    so the handshake and session live here and every turn is just another ``session/prompt``.
    """

    def __init__(
        self,
        command: list[str],
        cwd: Path,
        timeout: float = 600.0,
        log: Callable[[str, str], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
        policy: PermissionPolicy = readonly_policy,
        env: dict | None = None,
        max_seconds: float | None = None,
    ):
        self.client = AcpClient(
            command,
            cwd,
            timeout=timeout,
            log=log,
            should_stop=should_stop,
            policy=policy,
            env=env,
            max_seconds=max_seconds,
        )
        self.session_id: str | None = None
        self.agent_info: dict = {}
        self.turns = 0

    def start(self) -> None:
        self.client.start()
        self.agent_info = self.client.initialize()
        self.session_id = self.client.new_session()

    def alive(self) -> bool:
        proc = getattr(self.client, "_proc", None)
        return bool(proc and proc.poll() is None)

    def prompt(
        self,
        prompt: str | list[dict],
        on_update: Callable | None = None,
        images: list[Path] | None = None,
        image_dialect: str = "flat",
    ) -> PromptResult:
        if not self.session_id:
            raise AcpError("session not started")
        result = self.client.prompt(
            self.session_id,
            prompt,
            on_update=on_update,
            images=images,
            image_dialect=image_dialect,
        )
        self.turns += 1
        return result

    def close(self) -> None:
        self.client.close()
        self.session_id = None

    def __enter__(self) -> "AcpSession":
        self.start()
        return self

    def __exit__(self, *_exc) -> None:
        self.close()
