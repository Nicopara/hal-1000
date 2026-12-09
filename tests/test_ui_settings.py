"""Setup & Gate: the Rust gate option, cargo fields, and the ntfy test button."""

from __future__ import annotations

import json

import hal_app as ec


def _win(qapp):
    return ec.CompanionApp()


def test_gate_mode_combo_offers_the_rust_gate(qapp):
    win = _win(qapp)
    try:
        assert win.cmb_gate.findData("cargo_bench") >= 0
        assert win.pf_gate.findData("cargo_bench") >= 0
    finally:
        win.close()


def test_cargo_fields_save_into_the_config(qapp):
    win = _win(qapp)
    try:
        win.ed_cargo_bench.setText("hal_bench")
        win.ed_cargo_manifest.setText("bench/Cargo.toml")
        win.spn_cargo_timeout.setValue(90)
        win.cmb_gate.setCurrentIndex(win.cmb_gate.findData("cargo_bench"))
        win.save_config()
        assert win.cfg["cargo_bench_bin"] == "hal_bench"
        assert win.cfg["cargo_manifest"] == "bench/Cargo.toml"
        assert win.cfg["cargo_timeout"] == 90
        assert win.cfg["gate_mode"] == "cargo_bench"
        on_disk = json.loads(win.ws.config_file.read_text(encoding="utf-8"))
        assert on_disk["cargo_bench_bin"] == "hal_bench"
    finally:
        win.close()


def test_ntfy_fields_save_into_the_config(qapp):
    win = _win(qapp)
    try:
        win.ed_ntfy_topic.setText("hal-topic")
        win.ed_ntfy_server.setText("https://ntfy.example.net")
        win.cmb_ntfy_priority.setCurrentText("high")
        win.ed_ntfy_tags.setText("white_check_mark")
        win.ed_ntfy_quiet.setText("22:00-07:00")
        win.save_config()
        assert win.cfg["ntfy_topic"] == "hal-topic"
        assert win.cfg["ntfy_server"] == "https://ntfy.example.net"
        assert win.cfg["ntfy_priority"] == "high"
        assert win.cfg["ntfy_tags"] == "white_check_mark"
        assert win.cfg["ntfy_quiet_hours"] == "22:00-07:00"
    finally:
        win.close()


def test_priority_dash_means_no_priority_header(qapp):
    win = _win(qapp)
    try:
        win.cmb_ntfy_priority.setCurrentText("-")
        win.save_config()
        assert win.cfg["ntfy_priority"] == ""
    finally:
        win.close()


def test_ntfy_test_needs_a_topic(qapp):
    win = _win(qapp)
    logs: list[tuple[str, str]] = []
    try:
        win.append_log = lambda level, text: logs.append((level, text))
        win.ed_ntfy_topic.setText("   ")
        win.on_test_ntfy()
        assert logs and logs[-1][0] == "warn"
        assert "topic" in logs[-1][1]
    finally:
        win.close()


def test_ntfy_test_uses_the_typed_fields(qapp, monkeypatch):
    win = _win(qapp)
    seen: list[dict] = []

    class StubNotifier:
        def __init__(self, topic, **kw):
            seen.append({"topic": topic, **kw})

        def send(self, note):
            seen[-1]["event"] = note.event
            return True

    logs: list[tuple[str, str]] = []
    monkeypatch.setattr(ec, "Notifier", StubNotifier)
    try:
        win.append_log = lambda level, text: logs.append((level, text))
        win.ed_ntfy_topic.setText("hal-topic")
        win.ed_ntfy_server.setText("https://ntfy.example.net")
        win.cmb_ntfy_priority.setCurrentText("urgent")
        win.ed_ntfy_tags.setText("rotating_light")
        win.on_test_ntfy()
        assert seen[0]["topic"] == "hal-topic"
        assert seen[0]["base_url"] == "https://ntfy.example.net"
        assert seen[0]["priority"] == "urgent"
        assert seen[0]["tags"] == "rotating_light"
        assert seen[0]["event"] == "TEST"
        assert logs[-1][0] == "ok"
    finally:
        win.close()


def test_gate_combo_is_built_from_the_registry(qapp):
    from hal.gate_registry import gates

    win = _win(qapp)
    try:
        assert win.cmb_gate.count() == len(gates())
        assert win.pf_gate.count() == len(gates())
        for spec in gates():
            assert win.cmb_gate.findData(spec.key) >= 0
    finally:
        win.close()


def test_preset_combo_lists_the_shipped_presets(qapp):
    win = _win(qapp)
    try:
        names = [win.cmb_preset.itemText(i) for i in range(win.cmb_preset.count())]
        assert "generic" in names
        assert "godot_csharp" in names
    finally:
        win.close()


def test_applying_a_preset_points_the_panes_at_the_copies(qapp):
    win = _win(qapp)
    try:
        win.cmb_preset.setCurrentText("generic")
        win.on_apply_preset()
        assert (win.ws.prompts_dir / "auditor_refuter.md").is_file()
        assert win.spec_auditor.ed_path.text().endswith("auditor_refuter.md")
        assert win.cfg["prompt_preset"] == "generic"
    finally:
        win.close()


def test_legacy_gate_key_and_prompt_names_are_migrated(qapp):
    win = _win(qapp)
    try:
        migrated = win._migrate_config(
            {
                "gate_mode": "godot_csharp",
                "auditor_md_path": "C:/x/prompts/auditor_godot_refuter.md",
                "builder_md_path": "C:/x/prompts/builder_godot_contract.md",
                "invariants_md_path": "C:/x/prompts/invariants_godot.md",
            }
        )
        assert migrated["gate_mode"] == "godot_csharp"
        assert migrated["auditor_md_path"].endswith("auditor_refuter.md")
        assert migrated["builder_md_path"].endswith("builder_contract.md")
        assert migrated["invariants_md_path"].endswith("invariants.md")
    finally:
        win.close()


def test_default_theme_is_the_star_field(qapp):
    from hal.theme import DEFAULT_THEME

    assert DEFAULT_THEME == "adastra"


def test_fresh_window_seeds_the_gate_preset(qapp):
    win = _win(qapp)
    try:
        # the default gate is Godot C#, so its preset is what fills an empty prompts/ folder
        assert (win.ws.prompts_dir / "auditor_ecs.md").is_file()
        assert win.cfg["prompt_preset"] == "godot_csharp"
        assert "preset" in win._prompt_note
    finally:
        win.close()


def test_pristine_prompt_copy_is_switched_to_the_gate_preset(tmp_path, qapp):
    from hal.workspace import Workspace

    ws = Workspace(root=tmp_path / "ws", shared_root=tmp_path / "app").ensure()
    ec.apply_preset(ec.PRESETS_DIR, ws.prompts_dir, "generic")
    win = ec.CompanionApp(ws)
    try:
        assert (ws.prompts_dir / "auditor_ecs.md").is_file()
        assert win.cfg["prompt_preset"] == "godot_csharp"
        assert "switched" in win._prompt_note
    finally:
        win._quitting = True
        win.close()
