"""A control surface for HAL itself: MCP over stdio, plus one-shot codemode (no Qt).

Two front doors, one dispatcher. **MCP** speaks JSON-RPC 2.0 line by line on stdin/stdout, which is
what an editor or an agent host expects: `initialize`, `tools/list`, `tools/call`, `ping`. **Codemode**
runs a Python snippet against the same read-only API, for the times a chat turn would take longer than
three lines of code.

Every tool reads the workspace it is given and nothing else. The one tool that starts work
(`hal_run`) is gated on an explicit `confirm: true`, because an audit spends tokens and a grind edits
files, and a control surface that can do that by accident is a foot-gun. Codemode executes code you
supply with the app's own permissions - it is a local developer tool, never a place to paste a
stranger's snippet.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

from .gate_registry import DEFAULT_GATE, gates
from .proc import no_window_flags
from .pipeline import RUNS_DIRNAME, latest_run, read_findings
from .stacks import format_stacks, load_stacks, stack_defaults, stack_for_gate

PROTOCOL_VERSION = "2025-06-18"
SERVER_NAME = "hal-1000"
RUNNABLE = ("audit", "grind", "doctor", "ledger", "check-specs", "stacks")

TOOLS: list[dict] = [
    {
        "name": "hal_status",
        "description": "Pipeline stage, run artifacts and queue counts for a workspace.",
        "inputSchema": {"type": "object", "properties": {"workspace": {"type": "string"}}},
    },
    {
        "name": "hal_queue",
        "description": "The audit queue: id, tranche, enabled, status and title per task.",
        "inputSchema": {"type": "object", "properties": {"workspace": {"type": "string"}}},
    },
    {
        "name": "hal_findings",
        "description": "Latest audit findings: stamp, intent, count and the first rows.",
        "inputSchema": {"type": "object", "properties": {"workspace": {"type": "string"}}},
    },
    {
        "name": "hal_stacks",
        "description": "The toolchain stacks this install can offer: gate, preset, audit globs.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "hal_run",
        "description": "Start one CLI command in the background. Needs confirm: true.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "enum": list(RUNNABLE)},
                "workspace": {"type": "string"},
                "confirm": {"type": "boolean"},
            },
            "required": ["command", "confirm"],
        },
    },
]


# -- workspace helpers ---------------------------------------------------------
def _workspace(root: str | Path | None) -> Path:
    """A control surface defaults to the folder it is run from, never to a guessed install."""
    return Path(root).expanduser() if root else Path.cwd()


def _read_json(path: Path, fallback):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback


def _config(root: Path) -> dict:
    return _read_json(root / "hal_config.json", {})


def _queue(root: Path) -> list[dict]:
    rows = _read_json(root / "HAL_QUEUE.json", [])
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


# -- tools ---------------------------------------------------------------------
def tool_status(params: dict, _app_dir=None) -> dict:
    root = _workspace(params.get("workspace"))
    cfg = _config(root)
    run = latest_run(root)
    tasks = _queue(root)
    enabled = [task for task in tasks if task.get("enabled") is not False]
    return {
        "workspace": str(root),
        "gate": cfg.get("gate_mode", DEFAULT_GATE),
        "preset": cfg.get("prompt_preset", ""),
        "ui_mode": cfg.get("ui_mode", "simple"),
        "run": run.stamp if run else "",
        "artifacts": {
            name: bool(run and getattr(run, name).is_file())
            for name in ("intent", "findings_json", "findings_md", "plan_md", "queue_json")
        }
        if run
        else {},
        "queue": {"total": len(tasks), "enabled": len(enabled)},
        "runs_dir": str(root / RUNS_DIRNAME),
    }


def tool_queue(params: dict, _app_dir=None) -> dict:
    root = _workspace(params.get("workspace"))
    rows = [
        {
            "id": task.get("id", ""),
            "tranche": task.get("tranche", "manual"),
            "enabled": task.get("enabled") is not False,
            "status": task.get("status", ""),
            "severity": task.get("severity", ""),
            "title": task.get("title", ""),
        }
        for task in _queue(root)
    ]
    return {"workspace": str(root), "count": len(rows), "tasks": rows}


def tool_findings(params: dict, _app_dir=None) -> dict:
    root = _workspace(params.get("workspace"))
    run = latest_run(root)
    if run is None:
        return {"workspace": str(root), "run": "", "count": 0, "findings": []}
    payload = _read_json(run.findings_json, {})
    findings = read_findings(run)
    rows = [
        {
            "id": row.get("id", ""),
            "severity": row.get("severity", ""),
            "location": row.get("location") or row.get("file", ""),
            "title": row.get("title", ""),
        }
        for row in findings[:20]
    ]
    intent = str(payload.get("intent") or "") if isinstance(payload, dict) else ""
    return {
        "workspace": str(root),
        "run": run.stamp,
        "intent": intent,
        "count": len(findings),
        "findings": rows,
    }


def tool_stacks(params: dict, app_dir: Path | str | None = None) -> dict:
    root = _workspace(params.get("workspace")) if params.get("workspace") else None
    base = Path(app_dir) if app_dir else Path(__file__).resolve().parent.parent
    catalog, problems = load_stacks(base, root, {spec.key for spec in gates()})
    return {
        "stacks": [
            {
                "key": key,
                "label": stack["label"],
                "gate": stack["gate"],
                "preset": stack["preset"],
                "include": stack["scanner"]["include"],
                "exclude": stack["scanner"]["exclude"],
            }
            for key, stack in sorted(catalog.items())
        ],
        "problems": problems,
        "text": format_stacks(catalog, problems),
        "current": stack_for_gate(catalog, str((_config(root) if root else {}).get("gate_mode", ""))),
        "defaults_for_gate": {
            key: stack_defaults(stack) for key, stack in sorted(catalog.items())
        },
    }


def tool_run(params: dict, _app_dir=None) -> dict:
    """Start one CLI command detached, with its own log: the surface can act, not just report."""
    command = str(params.get("command") or "").strip()
    if command not in RUNNABLE:
        return {"started": False, "reason": f"'{command}' is not one of {', '.join(RUNNABLE)}"}
    if params.get("confirm") is not True:
        return {
            "started": False,
            "reason": "hal_run needs confirm: true: an audit spends tokens and a grind edits files",
        }
    root = _workspace(params.get("workspace"))
    logs = root / "logs"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    log_path = logs / f"mcp-{command}-{stamp}.log"
    if params.get("dry_run") is True:
        return {
            "started": False,
            "dry_run": True,
            "argv": [sys.executable, "-m", "hal", command],
            "log": str(log_path),
        }
    logs.mkdir(parents=True, exist_ok=True)
    with log_path.open("w", encoding="utf-8") as handle:
        proc = subprocess.Popen(
            [sys.executable, "-m", "hal", command],
            cwd=str(root),
            stdout=handle,
            stderr=subprocess.STDOUT,
            creationflags=no_window_flags(),
        )
    return {"started": True, "pid": proc.pid, "log": str(log_path), "workspace": str(root)}


def tool_stacks_for(params: dict, app_dir: Path | str | None = None) -> dict:
    return tool_stacks(params, app_dir)


DISPATCH = {
    "hal_status": tool_status,
    "hal_queue": tool_queue,
    "hal_findings": tool_findings,
    "hal_stacks": tool_stacks_for,
    "hal_run": tool_run,
}


def call_tool(name: str, params: dict | None = None, app_dir: Path | str | None = None) -> dict:
    """Run one tool; unknown names and exceptions come back as a result, never as a crash."""
    handler = DISPATCH.get(str(name or ""))
    if handler is None:
        return {"isError": True, "content": f"unknown tool '{name}'"}
    try:
        return {"isError": False, "content": handler(dict(params or {}), app_dir)}
    except Exception as exc:  # a control surface reports, it does not die
        return {"isError": True, "content": f"{type(exc).__name__}: {exc}"}


# -- codemode ------------------------------------------------------------------
CODE_API = ("status", "queue", "findings", "stacks")


def run_code(source: str, workspace: str | Path | None = None, app_dir: Path | str | None = None) -> dict:
    """Run a snippet against the read-only API. `result` is whatever the snippet returns."""
    root = _workspace(workspace)
    api = {
        "status": lambda: tool_status({"workspace": str(root)}),
        "queue": lambda: tool_queue({"workspace": str(root)}),
        "findings": lambda: tool_findings({"workspace": str(root)}),
        "stacks": lambda: tool_stacks({"workspace": str(root)}, app_dir),
        "workspace": str(root),
        "hal": lambda name, **kwargs: call_tool(name, {**kwargs, "workspace": str(root)}, app_dir),
    }
    scope: dict = {"__builtins__": {}, **api}
    try:
        compiled = compile(source, "<codemode>", "exec")
        exec(compiled, scope)  # noqa: S102 - the caller supplied this code, on purpose
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "api": list(CODE_API)}
    result = scope.get("result", "")
    plain = isinstance(result, (str, int, float, dict, list, bool))
    return {"ok": True, "result": result if plain else str(result), "api": list(CODE_API)}


# -- MCP over stdio ------------------------------------------------------------
def handle(message: dict, app_dir: Path | str | None = None) -> dict | None:
    """One JSON-RPC message in, one out (or None for a notification)."""
    method = str(message.get("method") or "")
    ident = message.get("id")
    params = message.get("params") or {}

    def ok(result: dict) -> dict:
        return {"jsonrpc": "2.0", "id": ident, "result": result}

    if method == "initialize":
        return ok(
            {
                "protocolVersion": PROTOCOL_VERSION,
                "serverInfo": {"name": SERVER_NAME, "version": "1.0"},
                "capabilities": {"tools": {"listChanged": False}},
            }
        )
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        name = str(params.get("name") or "")
        outcome = call_tool(name, params.get("arguments") or {}, app_dir)
        text = json.dumps(outcome["content"], ensure_ascii=False, indent=2)
        return ok(
            {
                "content": [{"type": "text", "text": text}],
                "isError": bool(outcome["isError"]),
            }
        )
    if method == "":
        return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32600, "message": "missing method"}}
    return {
        "jsonrpc": "2.0",
        "id": ident,
        "error": {"code": -32601, "message": f"unknown method '{method}'"},
    }


def serve_stdio(app_dir: Path | str | None = None, stream_in=None, stream_out=None) -> int:
    """Line-delimited JSON-RPC until stdin closes; a bad line is answered, not fatal."""
    source = stream_in or sys.stdin
    sink = stream_out or sys.stdout
    for line in source:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError as exc:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}
        else:
            reply = handle(message, app_dir) if isinstance(message, dict) else None
        if reply is not None:
            sink.write(json.dumps(reply, ensure_ascii=False) + "\n")
            sink.flush()
    return 0
