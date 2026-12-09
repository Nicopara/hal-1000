"""HAL's refusal, the refuter panel, phase timings and the throughput view."""

from __future__ import annotations

from pathlib import Path

import hal_app as ec
from hal.engine import HAL_REFUSAL, Engine, EngineCallbacks


def _engine(tmp_path: Path, **cfg) -> tuple[Engine, list[tuple[str, str]]]:
    base = {"repo_path": str(tmp_path)}
    base.update(cfg)
    logs: list[tuple[str, str]] = []
    engine = Engine(
        "grind",
        base,
        [],
        {"builder_md": "", "auditor_md": "", "invariants_md": ""},
        EngineCallbacks(log=lambda level, text: logs.append((level, text))),
        base_dir=tmp_path / "app",
    )
    return engine, logs


def test_refusal_counts_and_names_the_reason(tmp_path):
    engine, logs = _engine(tmp_path)
    engine.refuse("the builder edited outside the allowed scope.", ["Game/A.cs"])
    assert engine.metrics["refusals"] == 1
    assert any(level == "refuse" and HAL_REFUSAL in text for level, text in logs)
    assert "Game/A.cs" in logs[-1][1]


def test_panel_defaults_to_the_single_auditor_model(tmp_path):
    engine, _ = _engine(tmp_path, auditor_model="one/model")
    assert engine.refuter_models() == ["one/model"]


def test_panel_parses_and_dedupes_the_model_list(tmp_path):
    engine, _ = _engine(tmp_path, refuter_models=" a , b ,a, ")
    assert engine.refuter_models() == ["a", "b"]


def test_panel_is_any_veto_with_provenance(tmp_path, monkeypatch):
    engine, logs = _engine(tmp_path, refuter_models="alpha,beta")
    seen: list[str | None] = []

    def fake(repo, files, diff_scoped=False, gate_artifact_json="", model=None):
        seen.append(model)
        if model == "beta":
            return False, "missing lock in Game/A.cs"
        return True, "CLEAN"

    monkeypatch.setattr(engine, "run_blind_audit_on_files", fake)
    ok, report = engine.run_refuter_panel(tmp_path, ["Game/A.cs"])
    assert ok is False
    assert seen == ["alpha", "beta"]
    assert "[alpha] CLEAN" in report and "[beta] DEFECTS" in report
    assert "any-veto" in report
    assert engine.metrics.get("refuter_models") == 2


def test_panel_clean_only_when_every_refuter_is_clean(tmp_path, monkeypatch):
    engine, _ = _engine(tmp_path, refuter_models="alpha,beta")
    monkeypatch.setattr(
        engine, "run_blind_audit_on_files",
        lambda repo, files, diff_scoped=False, gate_artifact_json="", model=None: (True, "CLEAN"),
    )
    assert engine.run_refuter_panel(tmp_path, ["Game/A.cs"]) == (True, "CLEAN")


def test_transport_failure_is_retried_then_counts_as_a_veto(tmp_path, monkeypatch):
    engine, logs = _engine(tmp_path, refuter_models="alpha,beta")
    attempts: list[str | None] = []

    def fake(repo, files, diff_scoped=False, gate_artifact_json="", model=None):
        attempts.append(model)
        if model == "beta":
            return False, "Auditor exited with 1.\nrate limited"
        return True, "CLEAN"

    monkeypatch.setattr(engine, "run_blind_audit_on_files", fake)
    ok, report = engine.run_refuter_panel(tmp_path, ["Game/A.cs"])
    assert ok is False
    assert attempts.count("beta") == 2  # one retry
    assert "DEGRADED" in report
    assert engine.metrics["refuter_degraded"] is True


def test_phase_timings_accumulate_and_reach_metrics(tmp_path):
    engine, _ = _engine(tmp_path)
    engine.record_phase("gate", 1.5)
    engine.record_phase("gate", 2.25)
    engine.record_phase("builder", 0.5)
    assert engine.timings["gate"] == 3.75
    assert engine.metrics["timings"] == {"gate": 3.75, "builder": 0.5}


def test_parallel_chunks_are_announced_and_complete(tmp_path, monkeypatch):
    (tmp_path / "Game").mkdir()
    files = []
    for index in range(4):
        rel = f"Game/A{index}.cs"
        (tmp_path / rel).write_text("void A()\n{\n    lock (_x) { }\n}\n", encoding="utf-8")
        files.append(rel)
    engine, logs = _engine(
        tmp_path,
        audit_chunk_files=1,
        audit_parallel_chunks=2,
        audit_cache=False,
        enable_static_pregate=False,
    )

    from hal.providers import ProviderResult

    def fake(role, prompt, model=None):
        return ProviderResult(text="[]", rc=0)

    monkeypatch.setattr(engine, "run_agent", fake)
    ok, report = engine.run_blind_audit_on_files(tmp_path, files)
    assert ok is True
    assert any("concurrent calls" in text for _level, text in logs)
    assert engine.metrics["audit_calls"] == 4


# --- UI -----------------------------------------------------------------


def test_refusal_reaches_banner_eye_and_console(qapp):
    win = ec.CompanionApp()
    try:
        win.append_log("refuse", f"{HAL_REFUSAL} the builder edited outside the allowed scope.")
        win._finish_reveals()
        assert "I'm afraid I can't do that" in win.lbl_banner.text()
        assert win.eye.state() == "warn"
        assert "HAL" in win.console.toPlainText()
    finally:
        win.deleteLater()


def test_throughput_tab_shows_phase_share(qapp):
    win = ec.CompanionApp()
    try:
        tabs = [win.tabs.tabText(i) for i in range(win.tabs.count())]
        assert "Throughput" in tabs
        win.refresh_throughput(
            {"timings": {"builder": 10.0, "gate": 30.0}, "audit_calls": 5, "refusals": 2}
        )
        assert win.card_t_builder.lbl_val.text() == "10.0s"
        assert win.card_t_gate.lbl_val.text() == "30.0s"
        assert win.card_t_calls.lbl_val.text() == "5"
        assert win.card_t_refuse.lbl_val.text() == "2"
        assert "slowest phase: gate" in win.lbl_throughput.text()
    finally:
        win.deleteLater()
