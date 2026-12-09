"""Mechanical checks for the three spec files (no Qt).

`docs/THE_THREE_SPECS.md` is the contract; this module enforces the parts of it a machine can judge:
the CLEAN gate, the finding block HAL parses, the builder's escape hatch, and the noise baseline a
blind reviewer cannot invent. It never grades the prose - only the blocks the machinery depends on.
"""

from __future__ import annotations

import re
from pathlib import Path

SPEC_KEYS = (
    ("auditor", "auditor_md_path", "Auditor rubric"),
    ("builder", "builder_md_path", "Builder contract"),
    ("invariants", "invariants_md_path", "Invariants"),
)

NOISE_BASELINE = re.compile(r"\d+(?:[.,]\d+)?\s*ms\b", re.IGNORECASE)
FINDING_BLOCK = "---FINDING---"


def read_spec(path: Path | str) -> str:
    path = Path(path)
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def auditor_issues(text: str) -> list[str]:
    issues: list[str] = []
    if "CLEAN" not in text:
        issues.append("no CLEAN rule: state when a tranche may be called clean")
    if FINDING_BLOCK not in text and '"findings"' not in text:
        issues.append(f"no {FINDING_BLOCK} block (or JSON findings) for HAL to parse")
    for field in ("LOCATION", "VERBATIM", "SEVERITY"):
        if field not in text:
            issues.append(f"output format is missing the {field} field")
    if "PRAISE" not in text.upper() and "NEVER" not in text.upper():
        issues.append("no anti-praise rule: a refuter must not compliment")
    return issues


def builder_issues(text: str) -> list[str]:
    issues: list[str] = []
    if "BLOCKED" not in text:
        issues.append("no BLOCKED: escape hatch, so a bad target will be faked instead")
    upper = text.upper()
    if "SCOPE" not in upper and "ALLOWED" not in upper:
        issues.append("no write scope: the builder cannot tell what is out of bounds")
    return issues


def invariants_issues(text: str) -> list[str]:
    issues: list[str] = []
    if not NOISE_BASELINE.search(text):
        issues.append("no noise baseline with units (ms): single-run deltas stay unfalsifiable")
    return issues


CHECKERS = {
    "auditor": auditor_issues,
    "builder": builder_issues,
    "invariants": invariants_issues,
}


def spec_report(cfg: dict) -> list[dict]:
    """One row per spec: kind, label, path, issues, ok. A missing file is an issue, not a crash."""
    rows: list[dict] = []
    for kind, key, label in SPEC_KEYS:
        raw = str(cfg.get(key, "") or "").strip()
        path = Path(raw) if raw else None
        if path is None:
            issues = ["no file configured"]
        elif not path.is_file():
            issues = [f"file not found: {path}"]
        else:
            text = read_spec(path)
            issues = ["file is empty"] if not text.strip() else CHECKERS[kind](text)
        rows.append(
            {
                "kind": kind,
                "label": label,
                "path": str(path) if path else "",
                "issues": issues,
                "ok": not issues,
            }
        )
    return rows


def first_problem(cfg: dict) -> dict | None:
    for row in spec_report(cfg):
        if not row["ok"]:
            return row
    return None


def format_report(rows: list[dict]) -> str:
    lines: list[str] = []
    for row in rows:
        lines.append(f"[{'OK ' if row['ok'] else 'ERR'}] {row['label']}: {row['path'] or '(unset)'}")
        lines.extend(f"      - {issue}" for issue in row["issues"])
    broken = sum(1 for row in rows if not row["ok"])
    if broken:
        lines.append("")
        lines.append(f"{broken} spec file(s) incomplete - see docs/THE_THREE_SPECS.md")
    return "\n".join(lines)
