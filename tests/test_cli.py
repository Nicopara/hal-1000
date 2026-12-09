import json
import sys
from pathlib import Path

import hal.engine as engine_module
from hal.cli import build_parser, main
from hal.engine import Engine, EngineCallbacks
from hal.providers import ProviderResult


def _write_config(tmp_path: Path, **overrides) -> Path:
    cfg = {
        "repo_path": str(tmp_path),
        "allowed_folders": "Game",
        "provider_auditor": "text",
        "agent_command_auditor": f'"{sys.executable}" -c "print(\'OK\')"',
        "notify_enabled": False,
        "power_action": "none",
    }
    cfg.update(overrides)
    path = tmp_path / "cfg.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    return path


def test_parser_requires_a_command():
    parser = build_parser()
    args = parser.parse_args(["audit", "--limit", "5"])
    assert args.command == "audit" and args.limit == 5


def test_doctor_subcommand_reports_ok(tmp_path, capsys):
    cfg_path = _write_config(tmp_path)
    assert main(["doctor", "--role", "auditor", "--config", str(cfg_path)]) == 0
    out = capsys.readouterr().out
    assert "auditor/text OK" in out


def test_doctor_subcommand_fails_for_broken_agent(tmp_path):
    cfg_path = _write_config(
        tmp_path, agent_command_auditor=f'"{sys.executable}" -c "import sys; sys.exit(3)"'
    )
    assert main(["doctor", "--role", "auditor", "--config", str(cfg_path)]) == 1


def test_ledger_subcommand_renders_markdown(tmp_path, capsys):
    audit_dir = tmp_path / "Documentation" / "audit"
    audit_dir.mkdir(parents=True)
    (audit_dir / "ledger.jsonl").write_text(
        '{"task": "Fix particles", "commit": "abc123", "verdict": "CLEAN"}\n', encoding="utf-8"
    )
    cfg_path = _write_config(tmp_path)
    assert main(["ledger", "--render", "--config", str(cfg_path)]) == 0
    assert "Fix particles" in capsys.readouterr().out
    assert (audit_dir / "ledger.md").is_file()


def test_power_subcommand_dry_run(tmp_path, capsys):
    cfg_path = _write_config(tmp_path)
    assert main(["power", "--action", "lock", "--dry-run", "--config", str(cfg_path)]) == 0
    assert "would run" in capsys.readouterr().out


def test_engine_records_the_ledger_once(tmp_path):
    engine = Engine(
        "grind",
        {"repo_path": str(tmp_path), "ledger_enabled": True},
        [],
        {"auditor_md": "", "invariants_md": ""},
        EngineCallbacks(),
        base_dir=tmp_path,
    )
    engine.metrics["baseline_ms"] = 4.7
    engine.metrics["latest_ms"] = 3.9
    engine._record_ledger({"title": "Fix particles", "severity": "HIGH"}, commit="abc123")
    engine._record_ledger({"title": "Fix particles", "severity": "HIGH"}, commit="abc123")
    ledger_path = tmp_path / "Documentation" / "audit" / "ledger.jsonl"
    rows = [json.loads(line) for line in ledger_path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1
    assert rows[0]["after_ms"] == 3.9
    assert (tmp_path / "Documentation" / "audit" / "ledger.md").is_file()


def test_run_end_skips_power_when_tasks_pending(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(engine_module, "perform", lambda *a, **k: calls.append(1) or (True, "ran"))
    logs = []
    engine = Engine(
        "grind",
        {
            "repo_path": str(tmp_path),
            "power_action": "sleep",
            "sleep_armed": True,
            "sleep_countdown": 0,
            "notify_enabled": False,
        },
        [{"status": "pending", "title": "later"}],
        {"auditor_md": "", "invariants_md": ""},
        EngineCallbacks(log=lambda level, text: logs.append((level, text))),
        base_dir=tmp_path,
    )
    engine._on_run_end("CONVERGED")
    assert calls == []
    assert any("pending" in text for _level, text in logs)


def test_run_end_performs_power_when_armed_and_safe(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(engine_module, "perform", lambda *a, **k: calls.append(1) or (True, "ran"))
    engine = Engine(
        "grind",
        {
            "repo_path": str(tmp_path),
            "power_action": "sleep",
            "sleep_armed": True,
            "sleep_countdown": 0,
            "notify_enabled": False,
        },
        [],
        {"auditor_md": "", "invariants_md": ""},
        EngineCallbacks(),
        base_dir=tmp_path,
    )
    engine._on_run_end("CONVERGED")
    assert calls == [1]


def test_run_end_does_nothing_without_arming(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(engine_module, "perform", lambda *a, **k: calls.append(1) or (True, "ran"))
    engine = Engine(
        "grind",
        {"repo_path": str(tmp_path), "power_action": "sleep", "notify_enabled": False},
        [],
        {"auditor_md": "", "invariants_md": ""},
        EngineCallbacks(),
        base_dir=tmp_path,
    )
    engine._on_run_end("CONVERGED")
    assert calls == []


def test_check_specs_exits_zero_when_all_three_are_complete(tmp_path, capsys):
    auditor = tmp_path / "auditor.md"
    auditor.write_text(chr(10).join(["NEVER praise. CLEAN", "---FINDING---", "SEVERITY: HIGH", "LOCATION: a:L1", "VERBATIM: x"]), encoding="utf-8")
    builder = tmp_path / "builder.md"
    builder.write_text("WRITE SCOPE: Game/. BLOCKED: <reason>", encoding="utf-8")
    invariants = tmp_path / "invariants.md"
    invariants.write_text("p99 spread 25.3 ms", encoding="utf-8")
    cfg = _write_config(
        tmp_path,
        auditor_md_path=str(auditor),
        builder_md_path=str(builder),
        invariants_md_path=str(invariants),
    )
    assert main(["--config", str(cfg), "check-specs"]) == 0
    out = capsys.readouterr().out
    assert out.count("[OK ]") == 3


def test_check_specs_exits_one_and_names_the_problem_file(tmp_path, capsys):
    cfg = _write_config(
        tmp_path,
        auditor_md_path=str(tmp_path / "missing.md"),
        builder_md_path="",
        invariants_md_path="",
    )
    assert main(["--config", str(cfg), "check-specs"]) == 1
    out = capsys.readouterr().out
    assert "[ERR] Auditor rubric" in out
    assert "see docs/THE_THREE_SPECS.md" in out
