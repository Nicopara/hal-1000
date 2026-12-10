"""Toolchain stacks as data: a `stack.json`, never code (no Qt).

A stack says which registered gate to dispatch to, which prompt preset it ships, which globs the audit
should read and which Setup fields matter. Nothing here imports or executes a manifest, because a gate
runner is registered in code and pinned - the same reason `gate_registry` refuses to load plugins yet.
A stack therefore *describes* a toolchain HAL already knows how to measure; it cannot invent one.

Two folders are read, bundled first and workspace second, so a project can override a shipped stack
without editing the install: `stacks/<key>/stack.json` beside the app, and `stacks/<key>/stack.json`
inside the workspace.
"""

from __future__ import annotations

import fnmatch
import json
import re
from pathlib import Path

STACK_FILE = "stack.json"
REQUIRED_KEYS = ("key", "label", "gate")
KNOWN_KEYS = REQUIRED_KEYS + ("preset", "tools", "scanner", "fields", "summary")
SCANNER_KEYS = ("include", "exclude")
FIELD_KEYS = ("key", "label", "kind", "default", "placeholder")
FIELD_KINDS = ("text", "int", "choice")
SLUG = re.compile(r"^[a-z0-9][a-z0-9_]*$")


def _strings(value) -> list[str] | None:
    if not isinstance(value, list):
        return None
    rows = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            return None
        rows.append(item.strip())
    return rows


def _safe_glob(pattern: str) -> bool:
    """A glob is a pattern inside the repo; anything that could climb out is a mistake, not a feature."""
    text = pattern.replace("\\", "/")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        return False
    return ".." not in text.split("/")


def first_problem(stack: dict, gate_keys: set[str] | None = None) -> str:
    """The first thing wrong with a manifest, or '' when it is usable."""
    if not isinstance(stack, dict):
        return "the manifest must be a JSON object"
    for key in REQUIRED_KEYS:
        if not isinstance(stack.get(key), str) or not stack.get(key, "").strip():
            return f"'{key}' must be a non-empty string"
    if not SLUG.match(stack["key"].strip()):
        return f"'{stack['key']}' is not a stack key: use lowercase letters, digits and underscores"
    unknown = sorted(set(stack) - set(KNOWN_KEYS))
    if unknown:
        return f"unknown field(s): {', '.join(unknown)}"
    if gate_keys is not None and stack["gate"] not in gate_keys:
        return f"gate '{stack['gate']}' is not registered"
    if stack.get("preset") is not None and not isinstance(stack["preset"], str):
        return "'preset' must be a string naming a folder under presets/"
    if stack.get("summary") is not None and not isinstance(stack["summary"], str):
        return "'summary' must be a string"
    tools = stack.get("tools")
    if tools is not None and _strings(tools) is None:
        return "'tools' must be a list of non-empty strings"
    scanner = stack.get("scanner")
    if scanner is not None:
        if not isinstance(scanner, dict):
            return "'scanner' must be an object"
        extra = sorted(set(scanner) - set(SCANNER_KEYS))
        if extra:
            return f"unknown scanner field(s): {', '.join(extra)}"
        include = _strings(scanner.get("include"))
        if not include:
            return "'scanner.include' needs at least one glob"
        for pattern in include + (_strings(scanner.get("exclude")) or []):
            if not _safe_glob(pattern):
                return f"scanner glob '{pattern}' must stay inside the repo"
    fields = stack.get("fields")
    if fields is not None:
        if not isinstance(fields, list):
            return "'fields' must be a list"
        seen: set[str] = set()
        for row in fields:
            if not isinstance(row, dict):
                return "each field must be an object"
            if not isinstance(row.get("key"), str) or not row["key"].strip():
                return "each field needs a 'key'"
            if not isinstance(row.get("label"), str) or not row["label"].strip():
                return f"field '{row['key']}' needs a 'label'"
            extra = sorted(set(row) - set(FIELD_KEYS))
            if extra:
                return f"field '{row['key']}' has unknown key(s): {', '.join(extra)}"
            if row.get("kind", "text") not in FIELD_KINDS:
                return f"field '{row['key']}' kind must be one of {', '.join(FIELD_KINDS)}"
            if row["key"] in seen:
                return f"field '{row['key']}' is declared twice"
            seen.add(row["key"])
    return ""


def normalize(stack: dict) -> dict:
    """The manifest with every optional part filled in, so callers never branch on absence."""
    scanner = stack.get("scanner") or {}
    return {
        "key": stack["key"].strip(),
        "label": stack["label"].strip(),
        "gate": stack["gate"].strip(),
        "preset": str(stack.get("preset") or "").strip(),
        "summary": str(stack.get("summary") or "").strip(),
        "tools": _strings(stack.get("tools")) or [],
        "scanner": {
            "include": _strings(scanner.get("include")) or [],
            "exclude": _strings(scanner.get("exclude")) or [],
        },
        "fields": [
            {
                "key": row["key"].strip(),
                "label": row["label"].strip(),
                "kind": row.get("kind", "text"),
                "default": str(row.get("default", "") or ""),
                "placeholder": str(row.get("placeholder", "") or ""),
            }
            for row in (stack.get("fields") or [])
        ],
    }


def stack_from_manifest(
    payload: dict, gate_keys: set[str] | None = None
) -> tuple[dict, list[str]]:
    """Validate and normalize one manifest; problems are returned, never raised."""
    problem = first_problem(payload, gate_keys)
    if problem:
        return {}, [problem]
    stack = normalize(payload)
    if not stack["scanner"]["include"]:
        stack["scanner"]["include"] = ["**/*"]
    return stack, []


def load_stack(path: Path | str, gate_keys: set[str] | None = None) -> tuple[dict, list[str]]:
    path = Path(path)
    if path.is_dir():
        path = path / STACK_FILE
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        return {}, [f"{path.name}: {exc}"]
    except ValueError as exc:
        return {}, [f"{path.name}: not JSON ({exc})"]
    stack, problems = stack_from_manifest(payload, gate_keys)
    if stack:
        stack["path"] = str(path)
    return stack, problems


def stack_dirs(app_dir: Path | str, workspace_root: Path | str | None = None) -> list[Path]:
    roots = [Path(app_dir) / "stacks"]
    if workspace_root:
        roots.append(Path(workspace_root) / "stacks")
    found: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        found.extend(sorted(path for path in root.iterdir() if (path / STACK_FILE).is_file()))
    return found


def load_stacks(
    app_dir: Path | str,
    workspace_root: Path | str | None = None,
    gate_keys: set[str] | None = None,
) -> tuple[dict[str, dict], dict[str, list[str]]]:
    """Every readable stack by key (workspace wins), plus the problems each bad folder reported."""
    stacks: dict[str, dict] = {}
    problems: dict[str, list[str]] = {}
    for folder in stack_dirs(app_dir, workspace_root):
        stack, found = load_stack(folder, gate_keys)
        key = str(stack.get("key") or folder.name)
        if found:
            problems[key] = found
            continue
        stacks[key] = stack
    return stacks, problems


def stack_defaults(stack: dict) -> dict:
    """What applying a stack writes into the config: gate, prompt preset and field defaults."""
    cfg = {"gate_mode": stack.get("gate", ""), "prompt_preset": stack.get("preset", "")}
    for field in stack.get("fields") or []:
        if field.get("default"):
            cfg[field["key"]] = field["default"]
    return {key: value for key, value in cfg.items() if value not in ("", None)}


def scanner_matches(rel_path: str, include: list[str], exclude: list[str]) -> bool:
    """True when ``rel_path`` (posix, repo-relative) survives the stack scanner.

    Patterns are matched with ``Path.match`` semantics so the same glob the
    Setup tab displays is the glob collection enforces.
    """
    rel = rel_path.replace("\\", "/")
    if include:
        if not any(_glob_hit(rel, p.replace("\\", "/")) for p in include):
            return False
    for pattern in exclude:
        if _glob_hit(rel, pattern.replace("\\", "/")):
            return False
    return True


def _glob_hit(rel: str, pattern: str) -> bool:
    """``fnmatch`` with ``**/`` treated as "any leading directories".

    ``fnmatch`` already lets ``*`` cross ``/`` on POSIX targets here (we match
    against the whole posix path), so ``**/*.cs`` works directly; the explicit
    handling keeps ``Cargo.toml`` matching at the repo root and ``**/bin/**``
    excluding anything under a ``bin`` directory on every platform.
    """
    if fnmatch.fnmatchcase(rel, pattern):
        return True
    if pattern.startswith("**/"):
        suffix = pattern[3:]
        if "/" not in suffix and fnmatch.fnmatchcase(rel.rsplit("/", 1)[-1], suffix):
            return True
        if suffix.endswith("/**") and ("/" + suffix[:-3] + "/") in ("/" + rel + "/"):
            return True
    if pattern.endswith("/**"):
        head = pattern[:-3]
        if fnmatch.fnmatchcase(rel, head) or rel.startswith(head.rstrip("/") + "/"):
            return True
    if "/" not in pattern:
        return fnmatch.fnmatchcase(rel.rsplit("/", 1)[-1], pattern)
    return False


def stack_scanner_for_gate(stacks: dict[str, dict], gate_key: str) -> dict:
    """The scanner of the stack that names this gate ({} when none does)."""
    for stack in stacks.values():
        if stack.get("gate") == gate_key:
            return stack.get("scanner") or {}
    return {}


def stack_for_gate(stacks: dict[str, dict], gate_key: str) -> str:
    """The stack a gate belongs to, for preselecting the picker."""
    for key, stack in stacks.items():
        if stack.get("gate") == gate_key:
            return key
    return ""


def format_stacks(stacks: dict[str, dict], problems: dict[str, list[str]]) -> str:
    lines = []
    for key in sorted(stacks):
        stack = stacks[key]
        lines.append(f"{key:16} gate={stack['gate']:15} preset={stack['preset'] or '-':15} {stack['label']}")
    for key in sorted(problems):
        lines.append(f"{key:16} REFUSED: {problems[key][0]}")
    if not lines:
        lines.append("no stacks found")
    return "\n".join(lines)
