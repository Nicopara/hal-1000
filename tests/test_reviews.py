"""Review records and rewrite prompts: plain data, strict parsing, no Qt."""

from __future__ import annotations

from pathlib import Path

from hal.reviews import (
    REVIEW_LIMIT,
    build_record,
    build_rewrite_prompt,
    load_latest,
    load_review,
    parse_rewrites,
    review_file,
    review_stamp,
    save_review,
)

CRITICS = [
    {
        "key": "rubric",
        "label": "AUDITOR RUBRIC",
        "source": "prompts/auditor_refuter.md",
        "text": "no CLEAN rule",
        "error": "",
        "verdict": "blocking",
        "markers": ["blocking"],
        "seconds": 3.2,
    },
    {"key": "contract", "label": "BUILDER CONTRACT", "text": "scope unclear", "verdict": "clear"},
    {"key": "invariants", "label": "INVARIANTS", "text": "", "error": "timeout", "verdict": "unclear"},
]


def test_record_keeps_every_critic_in_order():
    record = build_record(CRITICS, {"rubric": "new rubric"}, "merged body", stamp="20250101-010101")
    assert [row["key"] for row in record["rows"]] == ["rubric", "contract", "invariants"]
    assert record["rows"][0]["rewrite"] == "new rubric"
    assert record["rows"][0]["verdict"] == "blocking"
    assert record["rows"][2]["error"] == "timeout"
    assert record["merged"] == "merged body"


def test_save_and_load_round_trip(tmp_path):
    record = build_record(CRITICS, {}, "merged", stamp="20250101-010101")
    target = save_review(tmp_path, record)
    assert target == tmp_path / "reviews" / "20250101-010101.json"
    loaded = load_review(tmp_path, "20250101-010101")
    assert loaded["merged"] == "merged"
    assert load_latest(tmp_path)["stamp"] == "20250101-010101"


def test_latest_is_the_newest_file(tmp_path):
    for stamp in ("20250101-010101", "20250102-010101", "20250103-010101"):
        save_review(tmp_path, build_record(CRITICS, {}, stamp, stamp=stamp))
    assert load_latest(tmp_path)["stamp"] == "20250103-010101"
    assert review_file(tmp_path, "20250102-010101").is_file()


def test_save_prunes_to_the_limit(tmp_path):
    for index in range(REVIEW_LIMIT + 3):
        stamp = f"20250101-{index:06d}"
        save_review(tmp_path, build_record(CRITICS, {}, "x", stamp=stamp))
    assert len(list((tmp_path / "reviews").glob("*.json"))) == REVIEW_LIMIT
    assert not review_file(tmp_path, "20250101-000000").exists()


def test_stamp_is_sortable():
    stamp = review_stamp(1735689600)
    assert len(stamp) == 15 and stamp[8] == "-"


def test_rewrite_prompt_names_the_files_and_carries_the_critique():
    prompt = build_rewrite_prompt(
        {"rubric": {"spec": "old rubric", "critique": "no CLEAN rule"}},
        {"repository": "/repo"},
        merged="merged review",
    )
    assert "SPEC: auditor" in prompt
    assert "old rubric" in prompt
    assert "no CLEAN rule" in prompt
    assert "merged review" in prompt
    assert "never invent a measurement" in prompt


def test_parse_rewrites_maps_blocks_back_to_review_keys():
    reply = "=== SPEC: auditor ===\nnew rubric\n=== END ===\n"
    rewrites, errors = parse_rewrites(reply, ["rubric"])
    assert rewrites == {"rubric": "new rubric"}
    assert errors == []


def test_parse_rewrites_reports_a_missing_target():
    rewrites, errors = parse_rewrites("=== SPEC: builder ===\nnew contract\n=== END ===\n", ["contract", "rubric"])
    assert rewrites == {"contract": "new contract"}
    assert any("rubric" in issue for issue in errors)


def test_parse_rewrites_reports_prose_and_unknown_blocks():
    _rewrites, errors = parse_rewrites("hello\n=== SPEC: chat_system ===\nx\n=== END ===\n")
    assert any("prose outside" in issue for issue in errors)
    assert any("unknown artifact" in issue for issue in errors)


def test_review_file_is_under_the_workspace(tmp_path: Path):
    assert review_file(tmp_path, "x").parent == tmp_path / "reviews"
