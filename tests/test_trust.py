"""Gate pins, the builder's shell policy and the HEAD guard."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import hal_app as ec
from hal.acp import sandboxed_builder_policy
from hal.engine import Engine, EngineCallbacks
from hal.integrity import PinStore, describe_targets, gate_targets, pin_store_path


def _engine(tmp_path: Path, **cfg) -> tuple[Engine, list[tuple[str, str]]]:
    base = {"repo_path": str(tmp_path), "gate_pin_file": str(tmp_path / "pins.json")}
    base.update(cfg)
    logs: list[tuple[str, str]] = []
    engine = Engine(
        "grind", base, [], {"builder_md": "", "auditor_md": "", "invariants_md": ""},
        EngineCallbacks(log=lambda level, text: logs.append((level, text))), base_dir=tmp_path / "app",
    )
    return engine, logs


# --- pins -----------------------------------------------------------------


def test_pin_store_roundtrip(tmp_path):
    target = tmp_path / "gate.py"
    target.write_text("print('gate')\n", encoding="utf-8")
    store = PinStore.load(tmp_path / "pins.json")
    assert store.verify([target])[0]["status"] == "unpinned"
    store.pin([target])
    assert PinStore.load(tmp_path / "pins.json").verify([target])[0]["status"] == "ok"


def test_changed_file_is_blocking(tmp_path):
    target = tmp_path / "gate.py"
    target.write_text("print('gate')\n", encoding="utf-8")
    store = PinStore.load(tmp_path / "pins.json")
    store.pin([target])
    target.write_text("print('tampered')\n", encoding="utf-8")
    blocking = store.blocking([target])
    assert [item["status"] for item in blocking] == ["changed"]


def test_missing_file_after_pinning_is_blocking(tmp_path):
    target = tmp_path / "gate.py"
    target.write_text("x", encoding="utf-8")
    store = PinStore.load(tmp_path / "pins.json")
    store.pin([target])
    target.unlink()
    assert store.blocking([target])[0]["status"] == "missing"


def test_pins_live_in_appdata_unless_overridden(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    assert pin_store_path("") == tmp_path / "roaming" / "HAL" / "gate_pins.json"
    assert pin_store_path(str(tmp_path / "x.json")) == tmp_path / "x.json"


def test_gate_targets_include_the_gate_and_the_bench(tmp_path):
    targets = gate_targets(tmp_path, str(tmp_path / "bench.gd"))
    names = [path.name for path in targets]
    assert "godot_csharp_gate.py" in names and "gates.py" in names and "bench.gd" in names


def test_engine_refuses_when_the_gate_tooling_drifted(tmp_path, monkeypatch):
    engine, logs = _engine(tmp_path)
    fake_target = tmp_path / "tools_godot_csharp_gate.py"
    fake_target.write_text("v1", encoding="utf-8")
    monkeypatch.setattr(engine, "gate_paths", lambda: [fake_target])
    PinStore.load(tmp_path / "pins.json").pin([fake_target])
    assert engine.verify_gate_trust("pre-flight") is True

    fake_target.write_text("v2", encoding="utf-8")
    assert engine.verify_gate_trust("artifact") is False
    assert any(level == "refuse" for level, _text in logs)


def test_engine_trust_check_can_be_disabled(tmp_path, monkeypatch):
    engine, _ = _engine(tmp_path, gate_pin_enforce=False)
    monkeypatch.setattr(engine, "gate_paths", lambda: [tmp_path / "nothing.py"])
    assert engine.verify_gate_trust("pre-flight") is True


# --- builder policy -------------------------------------------------------


def _request(kind: str, title: str = "", raw: str = "") -> dict:
    return {"tool_call": {"kind": kind, "title": title, "rawInput": raw}}


def test_builder_policy_allows_edits_and_reads():
    assert sandboxed_builder_policy(_request("edit", "write Game/A.cs")) == "allow"
    assert sandboxed_builder_policy(_request("read", "open Game/A.cs")) == "allow"


def test_builder_policy_denies_shell_and_network():
    assert sandboxed_builder_policy(_request("execute", "run dotnet build")) is None
    assert sandboxed_builder_policy(_request("edit", "curl https://example.com")) is None
    assert sandboxed_builder_policy(_request("execute", "terminal: git push")) is None


def test_builder_policy_denies_unknown_tools():
    assert sandboxed_builder_policy({"tool_call": {"kind": "mystery"}}) is None


# --- HEAD guard -----------------------------------------------------------


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    for args in (
        ("init", "-b", "main"), ("config", "user.email", "t@e.com"), ("config", "user.name", "T"),
    ):
        subprocess.run(["git", *args], cwd=str(repo), check=True, capture_output=True)
    (repo / "A.cs").write_text("class A {}\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), check=True, capture_output=True)
    return repo


def test_pass_is_void_when_head_moved(tmp_path):
    repo = _repo(tmp_path)
    engine, logs = _engine(tmp_path)
    engine._run_baseline = {**engine.git_snapshot(repo), "expected_head": engine._git_head(repo)}
    assert engine.verify_git_state(repo) is True

    (repo / "B.cs").write_text("class B {}\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "agent"], cwd=str(repo), check=True, capture_output=True)

    assert engine.verify_git_state(repo) is False
    assert any(level == "refuse" and "HEAD moved" in text for level, text in logs)


def test_pass_is_void_when_the_branch_changed(tmp_path):
    repo = _repo(tmp_path)
    engine, _ = _engine(tmp_path)
    engine._run_baseline = {**engine.git_snapshot(repo), "expected_head": engine._git_head(repo)}
    subprocess.run(["git", "checkout", "-b", "other"], cwd=str(repo), check=True, capture_output=True)
    assert engine.verify_git_state(repo) is False


# --- UI -------------------------------------------------------------------


def test_setup_exposes_trust_controls(qapp, monkeypatch, tmp_path):
    win = ec.CompanionApp()
    try:
        win.cfg["gate_pin_file"] = str(tmp_path / "pins.json")
        monkeypatch.setattr(win, "_gate_targets", lambda: [Path(__file__)])
        win.on_pin_gate_scripts()
        assert "pinned and unchanged" in win.lbl_gate_pin.text()
        assert win.chk_deny_shell.isChecked() is True
        assert win.chk_gate_pin.isChecked() is True

        Path(__file__).write_text  # untouched; simulate drift instead
        monkeypatch.setattr(win, "_gate_targets", lambda: [tmp_path / "missing.py"])
        win.refresh_gate_pin_label()
        assert "drifted" in win.lbl_gate_pin.text()
    finally:
        win.deleteLater()


def test_save_config_persists_the_trust_switches(qapp):
    win = ec.CompanionApp()
    try:
        win.chk_deny_shell.setChecked(False)
        win.chk_gate_pin.setChecked(False)
        win.save_config()
        saved = json.loads(win.ws.config_file.read_text(encoding="utf-8"))
        assert saved["builder_deny_shell"] is False
        assert saved["gate_pin_enforce"] is False
    finally:
        win.deleteLater()
