"""Gate trend book: append, dedupe, tolerant load, markdown, and the engine hook."""

from __future__ import annotations

import json
from pathlib import Path

import hal.engine as engine_mod
import hal.gate_modes as gate_modes
from hal.engine import Engine, EngineCallbacks
from hal.history import GatePoint, append_point, history_path, load_points, render_trend_md, series
from hal.ledger import Ledger


def _engine(tmp_path: Path, **cfg) -> tuple[Engine, list[tuple[str, str]]]:
    base = {
        "repo_path": str(tmp_path),
        "gate_pin_file": str(tmp_path / "pins.json"),
        "godot_bin": "godot",
    }
    base.update(cfg)
    logs: list[tuple[str, str]] = []
    engine = Engine(
        "grind",
        base,
        [],
        {"builder_md": "", "auditor_md": "", "invariants_md": ""},
        EngineCallbacks(log=lambda level, text: logs.append((level, text))),
        base_dir=tmp_path / "app",
        profile={"name": "perf"},
    )
    return engine, logs


def _summary(**kw) -> dict:
    base = {
        "arm": "arm1",
        "median_ms": 12.5,
        "p50_ms": 4.6,
        "p99_ms": 12.5,
        "target_phase": "particles",
        "seeds": {"1001": {"p50Ms": 4.5, "p99Ms": 12.1}},
        "artifacts": ["a.json", "b.json"],
        "errors": [],
        "passed": True,
    }
    base.update(kw)
    return base


# --- bookkeeping -----------------------------------------------------------


def test_append_and_load_roundtrip(tmp_path):
    path = history_path(tmp_path)
    point = GatePoint(profile="perf", task="particles", arm="a1", p50_ms=4.6, p99_ms=12.0)
    assert append_point(path, point) is True
    rows = load_points(path)
    assert len(rows) == 1
    assert rows[0]["p50_ms"] == 4.6
    assert rows[0]["profile"] == "perf"
    assert rows[0]["timestamp"]


def test_same_attempt_is_booked_once(tmp_path):
    path = history_path(tmp_path)
    assert append_point(path, GatePoint(arm="a1", p50_ms=4.6)) is True
    assert append_point(path, GatePoint(arm="a1", p50_ms=9.9)) is False
    assert len(load_points(path)) == 1


def test_failures_without_a_median_are_kept(tmp_path):
    path = history_path(tmp_path)
    append_point(path, GatePoint(arm="a2", passed=False))
    rows = load_points(path)
    assert rows[0]["passed"] is False
    assert rows[0]["p50_ms"] is None
    assert series(rows) == []


def test_corrupt_line_is_skipped(tmp_path):
    path = history_path(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"arm": "a1", "p50_ms": 4.6}\nnot json\n\n', encoding="utf-8")
    assert [row["arm"] for row in load_points(path)] == ["a1"]


def test_series_and_limit(tmp_path):
    path = history_path(tmp_path)
    for index in range(5):
        append_point(path, GatePoint(arm=f"a{index}", p50_ms=4.0 + index))
    rows = load_points(path, limit=2)
    assert series(rows) == [7.0, 8.0]


# --- markdown --------------------------------------------------------------


def test_trend_markdown_is_empty_without_medians():
    assert render_trend_md([]) == ""
    assert render_trend_md([{"arm": "x", "p50_ms": None}]) == ""


def test_trend_markdown_shows_delta_and_best():
    rows = [
        {"arm": "a1", "task": "particles", "p50_ms": 5.0, "p99_ms": 12.0, "passed": True},
        {"arm": "a2", "task": "particles", "p50_ms": 4.5, "p99_ms": 11.0, "passed": False},
    ]
    md = render_trend_md(rows)
    assert "| When | Attempt | Task | p50 ms | Delta p50 | p99 ms | Verdict |" in md
    assert "-0.50" in md
    assert "FAILED" in md
    assert "Best p50 so far: 4.50 ms (a2)." in md


def test_trend_markdown_filters_by_profile():
    rows = [
        {"profile": "perf", "arm": "a1", "p50_ms": 5.0},
        {"profile": "other", "arm": "a2", "p50_ms": 9.0},
    ]
    md = render_trend_md(rows, profile="perf")
    assert "a1" in md and "a2" not in md


def test_ledger_markdown_carries_the_trend(tmp_path):
    ledger = Ledger(tmp_path / "Documentation" / "audit" / "ledger.jsonl")
    ledger.sync_markdown(trend_md="## Gate trend\n\n| a |\n")
    text = ledger.markdown_path.read_text(encoding="utf-8")
    assert "## Gate trend" in text
    ledger.sync_markdown()
    assert "## Gate trend" not in ledger.markdown_path.read_text(encoding="utf-8")


# --- engine hook -----------------------------------------------------------


def test_passing_gate_is_booked_with_medians(tmp_path, monkeypatch):
    engine, _logs = _engine(tmp_path)
    monkeypatch.setattr(gate_modes, "run_gate", lambda **kw: (True, _summary()))
    ok, artifact = engine.run_verification_gate(
        tmp_path, [], "task1_r1_1", task_title="Reduce particles cost"
    )
    assert ok is True
    assert json.loads(artifact)["p50_ms"] == 4.6

    rows = load_points(history_path(tmp_path / "app"))
    assert len(rows) == 1
    point = rows[0]
    assert point["arm"] == "task1_r1_1"
    assert point["task"] == "Reduce particles cost"
    assert point["profile"] == "perf"
    assert point["passed"] is True
    assert point["p50_ms"] == 4.6
    assert point["p99_ms"] == 12.5
    assert point["target_phase"] == "particles"
    assert point["artifact_count"] == 2


def test_failing_gate_is_booked_as_failed(tmp_path, monkeypatch):
    engine, _logs = _engine(tmp_path)
    monkeypatch.setattr(
        gate_modes, "run_gate", lambda **kw: (False, _summary(passed=False, p50_ms=None, p99_ms=None))
    )
    ok, _detail = engine.run_verification_gate(tmp_path, [], "task1_r2_2")
    assert ok is False
    rows = load_points(history_path(tmp_path / "app"))
    assert rows[0]["passed"] is False
    assert rows[0]["p50_ms"] is None


def test_gate_book_is_refreshed_into_the_repo_ledger(tmp_path, monkeypatch):
    engine, _logs = _engine(tmp_path)
    monkeypatch.setattr(gate_modes, "run_gate", lambda **kw: (True, _summary()))
    engine.run_verification_gate(tmp_path, [], "task1_r1_7", task_title="particles")
    ledger_md = tmp_path / "Documentation" / "audit" / "ledger.md"
    assert "## Gate trend" in ledger_md.read_text(encoding="utf-8")


def test_history_can_be_switched_off(tmp_path, monkeypatch):
    engine, _logs = _engine(tmp_path, gate_history=False)
    monkeypatch.setattr(gate_modes, "run_gate", lambda **kw: (True, _summary()))
    engine.run_verification_gate(tmp_path, [], "task1_r1_3")
    assert load_points(history_path(tmp_path / "app")) == []
