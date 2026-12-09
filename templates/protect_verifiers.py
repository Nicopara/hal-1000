import json
import sys
from pathlib import Path

PROTECTED_PREFIXES = (
    ".vibe",
    "tests",
    "benchmarks",
    "tools/gates",
    "servers",
    "core",
)


def deny(reason: str) -> None:
    print(json.dumps({"decision": "deny", "reason": reason}))
    sys.exit(0)


def is_protected(raw_path: str, cwd: Path) -> bool:
    try:
        resolved = (cwd / raw_path).resolve()
        rel = resolved.relative_to(cwd.resolve()).as_posix()
    except Exception:
        rel = raw_path.replace("\\", "/").lstrip("./")
    return any(rel == p or rel.startswith(p + "/") for p in PROTECTED_PREFIXES)


def main() -> None:
    payload = json.load(sys.stdin)
    cwd = Path(payload.get("cwd", "."))
    tool = payload.get("tool_name", "")
    tool_input = payload.get("tool_input", {}) or {}

    if tool in ("write_file", "edit", "search_replace"):
        for key in ("path", "file_path", "target_path", "filename"):
            val = tool_input.get(key)
            if isinstance(val, str) and is_protected(val, cwd):
                deny(f"HARD GUARDRAIL: Editing protected path '{val}' is forbidden.")

    if tool in ("bash", "process_start"):
        cmd = str(tool_input.get("command") or tool_input.get("cmd") or "")
        normalized = cmd.replace("\\", "/")
        write_signals = (">", "sed ", "perl ", "rm ", "mv ", "cp ", "chmod ", "tee ", "python", "git checkout")
        for prefix in PROTECTED_PREFIXES:
            if prefix in normalized and any(sig in normalized for sig in write_signals):
                deny(f"HARD GUARDRAIL: Shell mutation targeting '{prefix}' is forbidden.")

    sys.exit(0)


if __name__ == "__main__":
    main()
