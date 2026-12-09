"""Text-to-ACP shim: expose any text CLI as an ACP agent over stdio (no Qt).

    python -m hal.acp_shim -- <command...>

Honest capability advert: prompt only. No fs/*, no terminal, no permission callbacks — the wrapped
CLI does its own I/O, so scope safety remains the engine's post-hoc git diff jail check.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import uuid
from pathlib import Path

from . import __version__
from .proc import no_window_flags

_SEND_LOCK = threading.Lock()
_ACTIVE: dict[str, subprocess.Popen] = {}


def _send(payload: dict) -> None:
    with _SEND_LOCK:
        sys.stdout.write(json.dumps(payload) + "\n")
        sys.stdout.flush()


def _result(request_id, result: dict) -> None:
    _send({"jsonrpc": "2.0", "id": request_id, "result": result})


def _error(request_id, code: int, message: str) -> None:
    _send({"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}})


def _stream(session_id: str, text: str) -> None:
    if not text:
        return
    _send(
        {
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": session_id,
                "update": {
                    "sessionUpdate": "agent_message_chunk",
                    "content": {"type": "text", "text": text},
                },
            },
        }
    )


def _run_prompt(command: list[str], cwd: Path, prompt: str, session_id: str) -> tuple[int, str]:
    try:
        proc = subprocess.Popen(
            command,
            cwd=str(cwd),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=no_window_flags(),
        )
    except FileNotFoundError as exc:
        return 127, f"command not found: {command[0]} ({exc})"
    _ACTIVE[session_id] = proc
    tail: list[str] = []

    def pump() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            tail.append(line)
            _stream(session_id, line)

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    try:
        if proc.stdin:
            proc.stdin.write(prompt)
            proc.stdin.close()
    except (BrokenPipeError, OSError, ValueError):
        pass
    rc = proc.wait()
    reader.join(timeout=10)
    _ACTIVE.pop(session_id, None)
    return rc, "".join(tail[-40:])


def serve(command: list[str]) -> int:
    sessions: dict[str, Path] = {}
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        method = message.get("method")
        request_id = message.get("id")
        params = message.get("params") or {}
        if method == "initialize":
            _result(
                request_id,
                {
                    "protocolVersion": 1,
                    "agentCapabilities": {},
                    "authMethods": [],
                    "agentInfo": {"name": "hal-text-shim", "version": __version__},
                },
            )
        elif method == "session/new":
            session_id = str(uuid.uuid4())
            sessions[session_id] = Path(params.get("cwd") or Path.cwd())
            _result(request_id, {"sessionId": session_id})
        elif method == "session/prompt":
            session_id = str(params.get("sessionId") or "")
            if session_id not in sessions:
                _error(request_id, -32602, "unknown session")
                continue
            prompt = "".join(
                part.get("text", "")
                for part in params.get("prompt") or []
                if isinstance(part, dict)
            )
            rc, tail = _run_prompt(command, sessions[session_id], prompt, session_id)
            if rc == 0:
                _result(request_id, {"stopReason": "end_turn"})
            else:
                _error(request_id, -32000, f"wrapped CLI exited with {rc}: {tail}")
        elif method == "session/cancel":
            proc = _ACTIVE.get(str(params.get("sessionId") or ""))
            if proc and proc.poll() is None:
                proc.terminate()
        elif request_id is not None:
            _error(request_id, -32601, f"unsupported method: {method}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--" in args:
        command = args[args.index("--") + 1 :]
    else:
        command = args
    if not command:
        sys.stderr.write("usage: python -m hal.acp_shim -- <command...>\n")
        return 2
    return serve(command)


if __name__ == "__main__":
    raise SystemExit(main())
