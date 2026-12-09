"""The Setup picker: a stack is listed, it can be applied, and it never invents a gate."""

from __future__ import annotations

import json

import hal_app as ec


def test_the_picker_lists_the_shipped_stacks(qapp):
    win = ec.CompanionApp()
    try:
        keys = [win.cmb_stack.itemData(i) for i in range(win.cmb_stack.count())]
        assert {"generic", "godot_csharp", "cargo_bench"} <= set(keys)
        assert win.cmb_stack.currentData() == "godot_csharp"  # preselected from gate_mode
        assert "reads" in win.lbl_stack_scan.text()
    finally:
        win.deleteLater()


def test_applying_a_stack_sets_the_gate_preset_and_defaults(qapp):
    win = ec.CompanionApp()
    try:
        index = win.cmb_stack.findData("cargo_bench")
        win.cmb_stack.setCurrentIndex(index)
        win.on_apply_stack()
        assert win.cfg["gate_mode"] == "cargo_bench"
        assert win.cmb_gate.currentData() == "cargo_bench"
        assert win.cmb_preset.currentText() == "generic"
        assert win.ed_cargo_manifest.text() == "Cargo.toml"
        saved = json.loads(win.ws.config_file.read_text(encoding="utf-8"))
        assert saved["gate_mode"] == "cargo_bench"
        assert saved["cargo_manifest"] == "Cargo.toml"
    finally:
        win.close()


def test_applying_a_stack_does_not_blank_undeclared_fields(qapp):
    win = ec.CompanionApp()
    try:
        win.ed_csproj.setText("Keep.csproj")
        win.cmb_stack.setCurrentIndex(win.cmb_stack.findData("generic"))
        win.on_apply_stack()
        assert win.ed_csproj.text() == "Keep.csproj"
        assert win.cfg["gate_mode"] == "generic_script"
    finally:
        win.close()
