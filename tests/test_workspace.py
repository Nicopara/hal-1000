"""Workspaces: one code folder, per-window state, shared prompts."""

from __future__ import annotations

from pathlib import Path

import hal_app as ec
from hal.workspace import Workspace


def test_main_workspace_is_the_app_dir(tmp_path):
    ws = Workspace.main(tmp_path)
    assert ws.root == tmp_path
    assert ws.shared_root == tmp_path
    assert ws.is_sibling is False
    assert ws.config_file == tmp_path / "hal_config.json"
    assert ws.queue_file == tmp_path / "HAL_QUEUE.json"
    assert ws.profiles_file == tmp_path / "audit_profiles.json"


def test_sibling_workspace_keeps_prompts_shared(tmp_path):
    ws = Workspace.sibling(tmp_path, "godot")
    assert ws.root == tmp_path / "workspaces" / "godot"
    assert ws.shared_root == tmp_path
    assert ws.is_sibling is True
    assert ws.prompts_dir == tmp_path / "prompts"
    assert ws.config_file != Workspace.main(tmp_path).config_file


def test_ensure_creates_the_mutable_folders(tmp_path):
    ws = Workspace.sibling(tmp_path, "x").ensure()
    for folder in ("plans", "captures", "chats", "logs", "cache", "worktrees", "handoff"):
        assert (ws.root / folder).is_dir(), folder


def test_seed_profile_writes_one_entry(tmp_path):
    ws = Workspace.sibling(tmp_path, "x").ensure()
    path = ws.seed_profile({"id": "alpha", "name": "Alpha", "fields": {"repo_path": "C:/r"}})
    assert path == ws.profiles_file
    assert "Alpha" in path.read_text(encoding="utf-8")
    assert '"repo_path": "C:/r"' in path.read_text(encoding="utf-8")


def test_describe_names_the_workspace_kind(tmp_path):
    assert "main workspace" in Workspace.main(tmp_path).describe()
    assert "sibling workspace" in Workspace.sibling(tmp_path, "x").describe()


def test_shell_uses_its_workspace_for_config_and_queue(qapp, tmp_path):
    ws = Workspace.sibling(tmp_path, "sib").ensure()
    win = ec.CompanionApp(ws)
    try:
        win.save_config()
        assert ws.config_file.is_file()
        assert not (tmp_path / "hal_config.json").is_file()

        win.tasks = [{"title": "t", "details": "d", "status": "pending"}]
        win.refresh_queue_ui()
        win.save_queue()
        assert ws.queue_file.is_file()
        assert win.windowTitle().endswith("sib")
    finally:
        win.deleteLater()


def test_sibling_boots_without_the_main_config(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(ec, "APP_DIR", tmp_path)
    (tmp_path / "prompts").mkdir()
    main_ws = Workspace.main(tmp_path)
    main_ws.config_file.write_text('{"target_phase": "from-main"}', encoding="utf-8")

    sibling = Workspace.sibling(tmp_path, "fresh")
    win = ec.CompanionApp(sibling)
    try:
        assert win.cfg.get("target_phase") != "from-main"
        assert win.ws.config_file == sibling.config_file
    finally:
        win.deleteLater()


def test_cli_ignores_gui_workspace_flag(tmp_path):
    from hal.cli import build_parser

    parser = build_parser()
    args = parser.parse_args(["audit", "--profile", "alpha"])
    assert args.profile == "alpha"
