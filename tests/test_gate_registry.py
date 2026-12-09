"""Gate registry and prompt presets: the seams that make a new toolchain data, not code."""

from __future__ import annotations

from pathlib import Path

import hal.engine as engine_mod
from hal.engine import Engine, EngineCallbacks
from hal.gate_registry import DEFAULT_GATE, GateSpec, gate_spec, gates, register
from hal.presets import (
    DEFAULT_PRESET,
    apply_preset,
    available,
    ensure_prompts,
    matching_preset,
    preset_files,
)


# --- registry --------------------------------------------------------------


def test_registry_offers_the_known_gates():
    keys = [spec.key for spec in gates()]
    assert DEFAULT_GATE in keys
    assert {"godot_csharp", "cargo_bench", "generic_script"} <= set(keys)


def test_every_spec_is_complete():
    for spec in gates():
        assert spec.label and spec.key
        assert spec.preset
        assert spec.run is not None
        assert spec.summary
        assert isinstance(spec.tools, tuple)


def test_unknown_gate_has_no_spec():
    assert gate_spec("nope") is None
    assert gate_spec("") is None


def test_a_new_gate_only_needs_a_spec(tmp_path, monkeypatch):
    called: list[tuple] = []

    def fake_run(engine, repo, code_files, arm_tag, task_title, latest_mtime):
        called.append((arm_tag, task_title, latest_mtime))
        return True, '{"ok": true}'

    spec = GateSpec(
        key="fake_gate",
        label="Fake Gate",
        preset="generic",
        tools=("fake",),
        run=fake_run,
        summary="does nothing, loudly",
    )
    register(spec)
    try:
        engine = Engine(
            "grind",
            {"repo_path": str(tmp_path), "gate_mode": "fake_gate"},
            [],
            {"builder_md": "", "auditor_md": "", "invariants_md": ""},
            EngineCallbacks(),
            base_dir=tmp_path / "app",
        )
        ok, detail = engine.run_verification_gate(tmp_path, [], "arm1", "a task")
        assert ok is True
        assert detail == '{"ok": true}'
        assert called and called[0][0] == "arm1"
    finally:
        from hal import gate_registry

        gate_registry._REGISTRY.pop("fake_gate", None)


def test_unknown_gate_mode_refuses_instead_of_guessing(tmp_path):
    engine = Engine(
        "grind",
        {"repo_path": str(tmp_path), "gate_mode": "typo"},
        [],
        {"builder_md": "", "auditor_md": "", "invariants_md": ""},
        EngineCallbacks(),
        base_dir=tmp_path / "app",
    )
    ok, detail = engine.run_verification_gate(tmp_path, [], "arm1")
    assert ok is False
    assert "Unknown gate mode" in detail


# --- presets ---------------------------------------------------------------


def _presets(tmp_path: Path) -> Path:
    root = tmp_path / "presets"
    (root / "generic").mkdir(parents=True)
    (root / "godot_csharp").mkdir(parents=True)
    (root / "generic" / "builder_contract.md").write_text("generic builder", encoding="utf-8")
    (root / "generic" / "invariants.md").write_text("generic invariants", encoding="utf-8")
    (root / "godot_csharp" / "builder_contract.md").write_text("godot builder", encoding="utf-8")
    return root


def test_available_lists_preset_folders(tmp_path):
    assert available(_presets(tmp_path)) == ["generic", "godot_csharp"]


def test_missing_presets_folder_is_empty(tmp_path):
    assert available(tmp_path / "nope") == []
    assert preset_files(tmp_path / "nope", "generic") == []


def test_apply_preset_copies_the_markdown(tmp_path):
    root = _presets(tmp_path)
    prompts = tmp_path / "prompts"
    written = apply_preset(root, prompts, "godot_csharp")
    assert written == ["builder_contract.md"]
    assert (prompts / "builder_contract.md").read_text(encoding="utf-8") == "godot builder"


def test_apply_preset_keeps_user_edits_until_asked(tmp_path):
    root = _presets(tmp_path)
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / "builder_contract.md").write_text("mine", encoding="utf-8")
    apply_preset(root, prompts, "generic")
    assert (prompts / "builder_contract.md").read_text(encoding="utf-8") == "generic builder"


def test_ensure_prompts_seeds_an_empty_folder(tmp_path):
    root = _presets(tmp_path)
    prompts = tmp_path / "prompts"
    assert ensure_prompts(root, prompts, "generic") == ["builder_contract.md", "invariants.md"]
    assert (prompts / "invariants.md").is_file()
    assert ensure_prompts(root, prompts, "generic") == []


def test_ensure_prompts_fills_gaps_without_clobbering(tmp_path):
    root = _presets(tmp_path)
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / "builder_contract.md").write_text("mine", encoding="utf-8")
    assert ensure_prompts(root, prompts, "generic") == ["invariants.md"]
    assert (prompts / "builder_contract.md").read_text(encoding="utf-8") == "mine"


def test_ensure_prompts_falls_back_to_the_default(tmp_path):
    root = _presets(tmp_path)
    prompts = tmp_path / "prompts"
    assert ensure_prompts(root, prompts, "does-not-exist") == ["builder_contract.md", "invariants.md"]


def test_matching_preset_spots_a_pristine_copy(tmp_path):
    root = _presets(tmp_path)
    prompts = tmp_path / "prompts"
    apply_preset(root, prompts, "generic")
    assert matching_preset(root, prompts) == "generic"


def test_matching_preset_gives_up_after_an_edit(tmp_path):
    root = _presets(tmp_path)
    prompts = tmp_path / "prompts"
    apply_preset(root, prompts, "generic")
    (prompts / "invariants.md").write_text("my own rules", encoding="utf-8")
    assert matching_preset(root, prompts) == ""


def test_matching_preset_of_an_empty_folder_is_empty(tmp_path):
    assert matching_preset(_presets(tmp_path), tmp_path / "prompts") == ""


def test_default_preset_is_generic():
    assert DEFAULT_PRESET == "generic"
