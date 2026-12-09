"""Drafting the six spec files with an agent (no Qt).

The chat agent is read-only, so it never writes: it proposes labelled blocks, HAL parses them into
`prompts/drafts/`, and the window shows a diff per file. Nothing is applied without a click, and an
applied draft keeps the previous version in `prompts/history/`.

Six artifacts, because the Prompts tab has six panes. Panes 4-6 (the per-role system prompts) are
optional: the agent may omit them, and an empty file still means "use HAL's built-in framing".
"""

from __future__ import annotations

import difflib
import re
import shutil
import time
from pathlib import Path

BLOCK_START = re.compile(r"^===\s*SPEC:\s*([a-z_]+)\s*===\s*$", re.MULTILINE)
BLOCK_END = re.compile(r"^===\s*END\s*===\s*$", re.MULTILINE)

# kind -> (pane label, config key, required)
SPEC_BLOCKS = {
    "auditor": ("Auditor rubric", "auditor_md_path", True),
    "builder": ("Builder contract", "builder_md_path", True),
    "invariants": ("Invariants", "invariants_md_path", True),
    "system_auditor": ("System: Auditor", "system_auditor_path", False),
    "system_builder": ("System: Builder", "system_builder_path", False),
    "system_chat": ("System: Chat", "system_chat_path", False),
}

REQUIRED_KINDS = tuple(kind for kind, (_label, _key, required) in SPEC_BLOCKS.items() if required)
OPTIONAL_KINDS = tuple(kind for kind, (_label, _key, required) in SPEC_BLOCKS.items() if not required)

DRAFT_DIRNAME = Path("prompts") / "drafts"
HISTORY_DIRNAME = Path("prompts") / "history"


def label_for(kind: str) -> str:
    return SPEC_BLOCKS.get(kind, (kind, "", False))[0]


def parse_blocks(reply: str) -> tuple[dict[str, str], list[str]]:
    """Strict parse: a labelled block per artifact, no prose outside blocks, no inventing.

    A reply that names an unknown artifact, repeats one, or closes a block it never opened is
    rejected whole - half-applied specs are worse than no specs.
    """
    text = (reply or "").replace("\r\n", "\n")
    errors: list[str] = []
    blocks: dict[str, str] = {}
    cursor = 0
    while True:
        start = BLOCK_START.search(text, cursor)
        if start is None:
            leftover = text[cursor:].strip()
            if leftover:
                errors.append(f"prose outside a block: {leftover.splitlines()[0][:80]!r}")
            break
        kind = start.group(1).strip()
        gap = text[cursor : start.start()].strip()
        if gap:
            errors.append(f"prose outside a block: {gap.splitlines()[0][:80]!r}")
        end = BLOCK_END.search(text, start.end())
        if end is None:
            errors.append(f"block '{kind}' is never closed with === END ===")
            break
        body = text[start.end() : end.start()].strip("\n")
        if kind not in SPEC_BLOCKS:
            errors.append(f"unknown artifact '{kind}' (expected one of {', '.join(SPEC_BLOCKS)})")
        elif kind in blocks:
            errors.append(f"artifact '{kind}' was returned twice")
        elif not body.strip():
            errors.append(f"artifact '{kind}' is empty")
        else:
            blocks[kind] = body.strip() + "\n"
        cursor = end.end()
    if not blocks:
        # Loud and first: a reply that produced nothing usable must not read as a partial success.
        errors.insert(0, "no === SPEC: <name> === blocks found")
    return blocks, errors


def missing_required(blocks: dict[str, str]) -> list[str]:
    return [label_for(kind) for kind in REQUIRED_KINDS if kind not in blocks]


def fact_lines(facts: dict) -> str:
    """Render the facts HAL cannot invent; empty values are named, not silently dropped."""
    rows = []
    for key, value in facts.items():
        shown = str(value or "").strip() or "(not configured)"
        rows.append(f"- {key}: {shown}")
    return "\n".join(rows)


def build_wizard_prompt(doc: str, facts: dict, kinds: list[str] | None = None) -> str:
    """One turn: the contract page, the repo facts, and the block protocol it must answer in."""
    kinds = list(kinds or SPEC_BLOCKS)
    names = "\n".join(f"- `{kind}` — {label_for(kind)}" for kind in kinds)
    return "\n\n".join(
        [
            "=== THE CONTRACT ===\n" + (doc or "").strip(),
            "=== FACTS ABOUT THIS REPOSITORY (HAL cannot invent these) ===\n" + fact_lines(facts),
            "=== WHAT TO RETURN ===\n"
            "Write the spec files for THIS repository, following the contract above. Return only "
            "labelled blocks, one per artifact, and nothing else - no introduction, no summary:\n\n"
            + names
            + "\n\nFormat, exactly:\n"
            "=== SPEC: <name> ===\n"
            "<the file contents, Markdown>\n"
            "=== END ===\n\n"
            "The system prompts are optional: omit a block you cannot justify for this repository "
            "rather than inventing one. Never write a CLEAN rule you cannot defend, and never put a "
            "measurement in the invariants that you have not been given.",
        ]
    )


def drafts_dir(app_dir: Path | str) -> Path:
    return Path(app_dir) / DRAFT_DIRNAME


def write_drafts(blocks: dict[str, str], base_dir: Path | str) -> dict[str, Path]:
    """Write the returned blocks to prompts/drafts, and drop drafts for artifacts not returned."""
    folder = drafts_dir(base_dir)
    folder.mkdir(parents=True, exist_ok=True)
    for stale in folder.glob("*.md"):
        if stale.stem not in blocks:
            stale.unlink()
    written: dict[str, Path] = {}
    for kind, body in blocks.items():
        path = folder / f"{kind}.md"
        path.write_text(body, encoding="utf-8")
        written[kind] = path
    return written


def draft_text(base_dir: Path | str, kind: str) -> str:
    path = drafts_dir(base_dir) / f"{kind}.md"
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def diff_for(kind: str, old: str, new: str) -> str:
    return "".join(
        difflib.unified_diff(
            (old or "").splitlines(keepends=True),
            (new or "").splitlines(keepends=True),
            fromfile=f"{kind}.md (current)",
            tofile=f"{kind}.md (draft)",
            n=3,
        )
    )


def apply_draft(
    kind: str,
    base_dir: Path | str,
    cfg: dict,
    stamp: str | None = None,
) -> tuple[Path | None, Path | None]:
    """Copy the current file into prompts/history, then replace it with the draft.

    Returns (target, backup). The specs live in the tool directory, never in the measured repo, so
    this write cannot dirty the tree the gates depend on - it does invalidate the rubric cache.
    """
    base_dir = Path(base_dir)
    draft = drafts_dir(base_dir) / f"{kind}.md"
    if not draft.is_file():
        return None, None
    raw = str(cfg.get(SPEC_BLOCKS[kind][1], "") or "").strip()
    target = Path(raw) if raw else None
    if target is None:
        return None, None
    backup: Path | None = None
    if target.is_file() and target.read_text(encoding="utf-8", errors="replace").strip():
        history = base_dir / HISTORY_DIRNAME
        history.mkdir(parents=True, exist_ok=True)
        stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
        backup = history / f"{target.stem}-{stamp}{target.suffix}"
        shutil.copy2(target, backup)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(draft.read_text(encoding="utf-8"), encoding="utf-8")
    draft.unlink()
    return target, backup
