"""Launchers, frozen-mode paths, the console toggle, the crash log and the exe build command."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import hal_app as ec

ROOT = Path(__file__).resolve().parent.parent


def _load_build_exe():
    spec = importlib.util.spec_from_file_location("hal_build_exe", ROOT / "tools" / "build_exe.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


# --- launchers -------------------------------------------------------------


def test_windows_launcher_runs_the_real_entry_point():
    text = (ROOT / "run_companion.bat").read_text(encoding="utf-8")
    assert "hal_app.py" in text
    assert "ecs_companion.py" not in text
    assert (ROOT / "hal_app.py").is_file()


def test_posix_launcher_runs_the_real_entry_point():
    text = (ROOT / "run_companion.sh").read_text(encoding="utf-8")
    assert "hal_app.py" in text
    assert "ecs_companion.py" not in text


# --- args and console ------------------------------------------------------


def test_console_flag_parsing():
    assert ec._parse_args([]).console is False
    assert ec._parse_args(["--console"]).console is True
    assert ec._parse_args(["--no-console"]).console is False
    args = ec._parse_args(["--workspace", "C:/w", "--profile", "perf", "--handoff", "h.json"])
    assert args.workspace == "C:/w"
    assert args.profile == "perf"
    assert args.handoff == "h.json"


def test_console_is_a_no_op_off_windows(monkeypatch):
    monkeypatch.setattr(ec.os, "name", "posix")
    assert ec.ensure_console(True) is False
    assert ec.ensure_console(False) is False


# --- frozen paths ----------------------------------------------------------


def test_frozen_dirs_split_state_from_bundle(tmp_path, monkeypatch):
    monkeypatch.setattr(ec.sys, "frozen", True, raising=False)
    monkeypatch.setattr(ec.sys, "executable", str(tmp_path / "HAL-1000.exe"))
    monkeypatch.setattr(ec.sys, "_MEIPASS", str(tmp_path / "bundle"), raising=False)
    state, assets = ec._frozen_dirs()
    assert state == tmp_path
    assert assets == tmp_path / "bundle"


def test_unfrozen_dirs_are_one_folder(tmp_path, monkeypatch):
    monkeypatch.delattr(ec.sys, "frozen", raising=False)
    state, assets = ec._frozen_dirs()
    assert state == assets


def test_assets_are_seeded_once(tmp_path):
    bundle = tmp_path / "bundle"
    state = tmp_path / "state"
    (bundle / "prompts").mkdir(parents=True)
    (bundle / "prompts" / "invariants.md").write_text("x", encoding="utf-8")
    (bundle / "tools").mkdir()
    (bundle / "tools" / "godot_csharp_gate.py").write_text("x", encoding="utf-8")
    state.mkdir()

    ec._seed_assets(state, bundle)
    assert (state / "prompts" / "invariants.md").is_file()
    assert (state / "tools" / "godot_csharp_gate.py").is_file()

    (bundle / "prompts" / "invariants.md").write_text("changed", encoding="utf-8")
    ec._seed_assets(state, bundle)
    assert (state / "prompts" / "invariants.md").read_text(encoding="utf-8") == "x"


def test_seeding_a_non_frozen_tree_does_nothing(tmp_path):
    ec._seed_assets(tmp_path, tmp_path)
    assert list(tmp_path.iterdir()) == []


# --- crash log -------------------------------------------------------------


def test_crash_log_keeps_the_traceback(tmp_path, monkeypatch):
    monkeypatch.setattr(ec, "APP_DIR", tmp_path)
    try:
        raise RuntimeError("boom in paint")
    except RuntimeError:
        path = ec._log_crash()
    assert path is not None and path.is_file()
    assert "boom in paint" in path.read_text(encoding="utf-8")


# --- exe build -------------------------------------------------------------


def test_build_command_is_a_windowed_onedir_build():
    module = _load_build_exe()
    command = module.build_command(windowed=True, onefile=False)
    joined = " ".join(command)
    assert "--onedir" in command
    assert "--windowed" in command
    assert "--onefile" not in command
    assert command[-1].endswith("hal_app.py")
    assert "presets" in joined and "generic" in joined
    assert "godot_csharp_gate.py" in joined and "cargo_gate.py" in joined
    # The shipped build must not carry the Godot/C# specs.
    assert "prompts" not in joined
    assert "--exclude-module" in command


def test_build_command_variants():
    module = _load_build_exe()
    single = module.build_command(onefile=True, windowed=False, name="HalTest", clean=False)
    assert "--onefile" in single
    assert "--console" in single
    assert "--clean" not in single
    assert "HalTest" in single
