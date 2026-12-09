from pathlib import Path

from hal.specs import (
    builder_issues,
    first_problem,
    format_report,
    invariants_issues,
    spec_report,
)

GOOD_AUDITOR = """You are an adversarial refuter. NEVER praise.
If the tranche survives with zero verified defects, output ONLY: CLEAN
OUTPUT FORMAT (repeat per finding):
---FINDING---
SEVERITY: CRITICAL | HIGH | MEDIUM
TITLE: Short Title
LOCATION: path/to/file:L12-L18
VERBATIM: exact lines copied from file
COST: the failure mode
FIX: one sentence
"""

GOOD_BUILDER = """STRICT BUILDER CONTRACT:
1. WRITE SCOPE: edit only Packages/.
7. LEGAL ESCAPE HATCH: start your reply with BLOCKED: <reason>
"""

GOOD_INVARIANTS = """# Trusted invariants
- Noise baseline on this machine: single-run p99 spread is 25.3 ms; p50 spread is 3.9 ms.
"""


def write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def cfg_for(tmp_path: Path, auditor: str = GOOD_AUDITOR, builder: str = GOOD_BUILDER, invariants: str = GOOD_INVARIANTS) -> dict:
    return {
        "auditor_md_path": str(write(tmp_path / "auditor.md", auditor)),
        "builder_md_path": str(write(tmp_path / "builder.md", builder)),
        "invariants_md_path": str(write(tmp_path / "invariants.md", invariants)),
    }


def test_complete_specs_pass(tmp_path):
    rows = spec_report(cfg_for(tmp_path))
    assert [row["ok"] for row in rows] == [True, True, True]
    assert first_problem(cfg_for(tmp_path)) is None
    assert "incomplete" not in format_report(rows)


def test_auditor_without_a_clean_rule_is_rejected(tmp_path):
    issues = spec_report(cfg_for(tmp_path, auditor=GOOD_AUDITOR.replace("CLEAN", "clean-ish")))
    assert any("CLEAN" in issue for issue in issues[0]["issues"])


def test_auditor_without_the_finding_block_is_rejected(tmp_path):
    text = GOOD_AUDITOR.replace("---FINDING---", "findings:")
    issues = spec_report(cfg_for(tmp_path, auditor=text))[0]["issues"]
    assert any("---FINDING---" in issue for issue in issues)


def test_auditor_output_fields_are_required(tmp_path):
    for field in ("LOCATION", "VERBATIM", "SEVERITY"):
        text = GOOD_AUDITOR.replace(f"{field}:", "X:")
        issues = spec_report(cfg_for(tmp_path, auditor=text))[0]["issues"]
        assert any(field in issue for issue in issues), field


def test_auditor_needs_an_anti_praise_rule(tmp_path):
    text = GOOD_AUDITOR.replace("NEVER praise.", "Be constructive.")
    issues = spec_report(cfg_for(tmp_path, auditor=text))[0]["issues"]
    assert any("anti-praise" in issue for issue in issues)


def test_builder_without_the_escape_hatch_is_rejected(tmp_path):
    issues = spec_report(cfg_for(tmp_path, builder="Edit what you need. No scope, no escape."))
    assert any("BLOCKED" in issue for issue in issues[1]["issues"])


def test_builder_without_a_scope_is_rejected(tmp_path):
    issues = builder_issues("7. LEGAL ESCAPE HATCH: reply with BLOCKED: <reason>")
    assert any("scope" in issue for issue in issues)


def test_invariants_need_a_number_with_units(tmp_path):
    issues = invariants_issues("# Trusted invariants\n- Everything is fast.\n")
    assert any("noise baseline" in issue for issue in issues)
    assert invariants_issues(GOOD_INVARIANTS) == []


def test_missing_file_and_unset_path_are_issues_not_crashes(tmp_path):
    rows = spec_report(
        {
            "auditor_md_path": str(tmp_path / "nope.md"),
            "builder_md_path": "",
            "invariants_md_path": "",
        }
    )
    assert rows[0]["issues"] == [f"file not found: {tmp_path / 'nope.md'}"]
    assert rows[1]["issues"] == ["no file configured"]
    assert rows[2]["issues"] == ["no file configured"]


def test_empty_file_is_one_clear_issue(tmp_path):
    rows = spec_report(cfg_for(tmp_path, builder="   \n"))
    assert rows[1]["issues"] == ["file is empty"]


def test_report_lists_every_problem_and_the_pointer(tmp_path):
    rows = spec_report(cfg_for(tmp_path, builder="no rules here"))
    text = format_report(rows)
    assert "[OK ] Auditor rubric" in text
    assert "[ERR] Builder contract" in text
    assert "1 spec file(s) incomplete - see docs/THE_THREE_SPECS.md" in text
