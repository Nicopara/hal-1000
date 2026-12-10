"""The intent reaches the auditor, but a pasted dump only reaches it in head + pointer form."""

from __future__ import annotations

from pathlib import Path

from hal.engine import INTENT_INLINE_CHARS, Engine, EngineCallbacks, inline_intent


def make_engine(tmp_path: Path, intent: str) -> Engine:
    return Engine(
        "audit",
        {"repo_path": str(tmp_path), "intent": intent},
        [],
        {},
        EngineCallbacks(),
        base_dir=tmp_path,
    )


def test_a_short_intent_rides_in_the_payload_whole(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    engine = make_engine(tmp_path, "look for allocation churn")
    payload, _ = engine.build_stripped_payload(tmp_path, ["a.py"])
    assert "=== INTENT (what to look for) ===" in payload
    assert "look for allocation churn" in payload
    assert "read it there" not in payload


def test_the_intent_sits_after_the_invariants_so_the_cache_prefix_survives(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    engine = make_engine(tmp_path, "look for churn")
    engine.md_specs["invariants_md"] = "never hold a lock across a yield"
    payload, _ = engine.build_stripped_payload(tmp_path, ["a.py"])
    assert (
        payload.index("TRUSTED HUMAN INVARIANTS")
        < payload.index("=== INTENT")
        < payload.index("=== FILE: a.py ===")
    )


def test_a_pasted_dump_is_capped_and_points_at_intent_md(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    engine = make_engine(tmp_path, "trace:\n" + "frame line\n" * 400)
    payload, _ = engine.build_stripped_payload(tmp_path, ["a.py"])
    assert "INTENT.md" in payload
    assert "frame line" in payload
    assert payload.count("frame line") < 400


def test_no_intent_means_no_chunk(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    engine = make_engine(tmp_path, "   ")
    payload, _ = engine.build_stripped_payload(tmp_path, ["a.py"])
    assert "=== INTENT" not in payload


def test_inline_intent_cuts_on_a_line_break():
    head, cut = inline_intent("first\n" + "x" * (INTENT_INLINE_CHARS + 50))
    assert cut is True
    assert head.endswith("first")
    assert inline_intent("short line") == ("short line", False)
