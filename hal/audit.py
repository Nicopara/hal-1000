"""Audit helpers: comment stripping, static pre-gate, diff-scoped slicing (no Qt)."""
import re
import subprocess
from pathlib import Path

CODE_EXTS = (".gd", ".cs", ".rs", ".cpp", ".hpp", ".h", ".glsl")


GD_TOKEN_RE = re.compile(
    r'("""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\')|(#[^\n]*)'
)
C_STYLE_TOKEN_RE = re.compile(
    r'(@"(?:""|[^"])*"|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\')|(//[^\n]*|/\*[\s\S]*?\*/)'
)

DARK_STYLE = """
QMainWindow, QWidget {
    background-color: #111318;
    color: #e2e8f0;
    font-family: "Segoe UI", "Inter", system-ui, sans-serif;
    font-size: 12px;
}
QTabWidget::pane {
    border: 1px solid #262b36;
    background: #151922;
    border-radius: 6px;
}
QTabBar::tab {
    background: #181c26;
    color: #94a3b8;
    padding: 7px 14px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 3px;
}
QTabBar::tab:selected {
    background: #232938;
    color: #f8fafc;
    font-weight: 600;
}
QFrame#MetricCard {
    background-color: #1a1f2b;
    border: 1px solid #283042;
    border-radius: 8px;
}
QLineEdit, QListWidget, QPlainTextEdit, QComboBox, QSpinBox {
    background-color: #0d1016;
    border: 1px solid #283042;
    border-radius: 6px;
    padding: 5px;
    color: #e2e8f0;
}
QListWidget::item {
    padding: 7px;
    border-bottom: 1px solid #1e2432;
}
QListWidget::item:selected {
    background-color: #263147;
    color: #ffffff;
}
QPushButton {
    background-color: #232a3b;
    border: 1px solid #333e57;
    border-radius: 6px;
    padding: 6px 12px;
    color: #e2e8f0;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #2e3850;
}
QPushButton:disabled {
    background-color: #171b24;
    color: #556075;
}
QPushButton#PrimaryBtn {
    background-color: #2563eb;
    border-color: #3b82f6;
    color: #ffffff;
}
QPushButton#PrimaryBtn:hover {
    background-color: #1d4ed8;
}
QPushButton#DangerBtn {
    background-color: #991b1b;
    border-color: #dc2626;
    color: #ffffff;
}
QPushButton#DangerBtn:hover {
    background-color: #b91c1c;
}
QSplitter::handle {
    background-color: #262b36;
    width: 4px;
}
"""


TOOL_POLICY_PREAMBLE = (
    "TOOL POLICY (non-negotiable):"
    " You have NO tools in this session."
    " read_file, grep, bash and every other tool are disabled, and any attempt to call one is"
    " denied and consumes a turn."
    " Do not narrate a plan, and do not claim you will verify anything against the tree:"
    " the complete source you must judge is inline below."
    " Reply in this single turn with the required JSON object, or exactly CLEAN."
)


def build_auditor_toml(rubric_md: str, system_md: str = "") -> str:
    """Wrap any user-supplied .md rubric into a strict no-tools Vibe agent TOML.

    The payload carries the whole tranche inline, so the agent needs no I/O at all. Declaring an
    empty tool list is what stops it opening with "I'll verify against the tree", spending a turn on
    a denied call, and exiting with turn_limit before it writes a single finding.
    """
    triple_dq = '"' * 3
    triple_sq = "'" * 3
    safe_body = rubric_md.replace(triple_dq, triple_sq).strip()
    safe_system = system_md.replace(triple_dq, triple_sq).strip()
    if safe_system:
        safe_body = f"{safe_system}\n\n{safe_body}".strip()
    return (
        'display_name = "HAL Adversarial Auditor"\n'
        'description = "HAL: strict read-only adversarial refuter and concurrency auditor."\n'
        'agent_type = "agent"\n'
        "enabled_tools = []\n\n"
        f"instructions = {triple_dq}\n"
        f"{TOOL_POLICY_PREAMBLE}\n\n"
        f"{safe_body}\n"
        f"{triple_dq}\n"
    )


def strip_comments_preserve_lines(code: str, ext: str) -> tuple[str, int]:
    pattern = GD_TOKEN_RE if ext == ".gd" else C_STYLE_TOKEN_RE
    removed = 0

    def replacer(match: re.Match) -> str:
        nonlocal removed
        if match.group(1) is not None:
            return match.group(1)
        removed += 1
        comment = match.group(2) or ""
        return "\n" * comment.count("\n")

    return pattern.sub(replacer, code), removed


def number_lines(code: str) -> str:
    return "\n".join(f"{i + 1}: {line}" for i, line in enumerate(code.splitlines()))


def static_pre_gate(rel_path: str, stripped_code: str, ext: str) -> list[str]:
    """Zero-token static pre-gate (Gate 1.5) catching obvious concurrency traps before calling the LLM."""
    findings = []
    lines = stripped_code.splitlines()

    in_loop_depth = 0
    cs_loop_scopes: list[bool] = []
    cs_pending_loop_body = False
    for idx, line in enumerate(lines, start=1):
        s = line.strip()
        if not s:
            continue
        if ext == ".gd":
            if re.match(r"^(for|while)\b", s):
                in_loop_depth = 1
            elif not line.startswith((" ", "\t")):
                in_loop_depth = 0
            if in_loop_depth and re.search(r"\.lock\s*\(", s):
                findings.append(f"{rel_path}:L{idx} — Mutex .lock() called inside loop: `{s}`")
        elif ext == ".cs":
            # One entry per open brace: True when that scope is a loop body. A braceless loop
            # body (for (...) Foo();) is tracked by cs_pending_loop_body until its statement ends.
            is_loop_header = bool(re.match(r"^(for|foreach|while)\s*\(", s))
            if cs_pending_loop_body or is_loop_header or any(cs_loop_scopes):
                if re.search(r"\block\s*\(", s):
                    findings.append(f"{rel_path}:L{idx} — C# lock() acquired inside hot loop: `{s}`")

            opened = 0
            for ch in s:
                if ch == "{":
                    cs_loop_scopes.append(
                        cs_pending_loop_body or (is_loop_header and opened == 0)
                    )
                    opened += 1
                    cs_pending_loop_body = False
                elif ch == "}":
                    if cs_loop_scopes:
                        cs_loop_scopes.pop()
                elif ch == ";" and cs_pending_loop_body:
                    cs_pending_loop_body = False
            if is_loop_header and "{" not in s and not s.endswith(";"):
                cs_pending_loop_body = True

        if re.search(r"WorkerThreadPool\.(add_task|add_group_task|AddTask|AddGroupTask)", s):
            if re.search(r"\b(get_node|GetNode|add_child|AddChild|queue_free|QueueFree)\b", s):
                findings.append(
                    f"{rel_path}:L{idx} — Direct SceneTree mutation inside WorkerThreadPool dispatch: `{s}`"
                )
    return findings


def slice_changed_functions(repo: Path, rel_path: str, stripped_code: str, ext: str) -> str:
    """
    Token Optimization #1: For files > 200 lines, send only class/header declarations +
    the full enclosing functions of lines changed in `git diff HEAD -U0` (Trap §5.2 safe).
    """
    lines = stripped_code.splitlines()
    if len(lines) <= 200 or ext not in (".gd", ".cs"):
        return number_lines(stripped_code)

    diff = subprocess.run(
        [resolve_bin("git"), "diff", "HEAD", "-U0", "--", rel_path],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=False,
        creationflags=no_window_flags(),
    ).stdout

    changed_lines = set()
    for m in re.finditer(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", diff):
        start = int(m.group(1))
        count = int(m.group(2) or "1")
        changed_lines.update(range(start, start + max(count, 1)))

    if not changed_lines:
        return number_lines(stripped_code)

    keep = set()
    if ext == ".gd":
        func_starts = [i for i, ln in enumerate(lines) if re.match(r"^(static\s+)?func\s+", ln)]
        header_end = func_starts[0] if func_starts else len(lines)
        keep.update(range(0, header_end))
        for idx, f_start in enumerate(func_starts):
            f_end = func_starts[idx + 1] if idx + 1 < len(func_starts) else len(lines)
            if any(f_start < ln <= f_end for ln in changed_lines):
                keep.update(range(f_start, f_end))
    else:
        method_re = re.compile(
            r"^\s*(public|private|protected|internal|static|override|virtual|async|unsafe|sealed|\s)+"
            r"[\w<>\[\],\.\?]+\s+\w+\s*\([^;]*$"
        )
        method_starts = [i for i, ln in enumerate(lines) if method_re.match(ln) and "=>" not in ln]
        if not method_starts:
            return number_lines(stripped_code)
        keep.update(range(0, method_starts[0]))
        for idx, m_start in enumerate(method_starts):
            m_end = method_starts[idx + 1] if idx + 1 < len(method_starts) else len(lines)
            if any(m_start < ln <= m_end for ln in changed_lines):
                keep.update(range(max(0, m_start - 2), m_end))

    if not keep:
        return number_lines(stripped_code)
    return "\n".join(f"{i + 1}: {lines[i]}" for i in sorted(keep))
