"""Brother windows: spawn command, handoff adoption, and the reveal."""

from __future__ import annotations

import json
from pathlib import Path

import hal_app as ec
from hal.handoff import Handoff, read_handoff
from hal.workspace import Workspace


def _win(qapp, **kwargs):
    return ec.CompanionApp(**kwargs)


def test_sibling_workspace_follows_the_active_profile(qapp):
    win = _win(qapp)
    try:
        win.pf_name.setText("Godot Two")
        win.save_active_profile()
        ws = win.sibling_workspace()
        assert ws.root == Path(ec.APP_DIR) / "workspaces" / "godot-two"
        assert ws.is_sibling
        assert ws.prompts_dir == Path(ec.APP_DIR) / "prompts"
    finally:
        win.deleteLater()


def test_child_command_carries_workspace_profile_and_handoff(qapp, tmp_path):
    win = _win(qapp)
    try:
        ws = Workspace.sibling(Path(ec.APP_DIR), "sib").ensure()
        handoff = tmp_path / "h.json"
        command = win.child_command(ws, "alpha", handoff)
        assert command[1].endswith("hal_app.py")
        assert "--workspace" in command and str(ws.root) in command
        assert "--profile" in command and "alpha" in command
        assert "--handoff" in command and str(handoff) in command
    finally:
        win.deleteLater()


def test_send_to_another_window_spawns_with_a_handoff(qapp, monkeypatch, tmp_path):
    win = _win(qapp)
    spawned: list[list[str]] = []
    try:
        win.pf_name.setText("Godot Two")
        win.save_active_profile()
        monkeypatch.setattr(ec.subprocess, "Popen", lambda command, **kwargs: spawned.append(list(command)) or type("P", (), {"pid": 1})())

        task = {"title": "Reduce particles cost", "details": "x", "status": "pending"}
        win.send_to_another_window("task", task)

        assert len(spawned) == 1
        command = spawned[0]
        assert "--workspace" in command
        handoff_path = Path(command[command.index("--handoff") + 1])
        loaded = read_handoff(handoff_path)
        assert loaded is not None and loaded.kind == "task"
        assert loaded.payload["title"] == "Reduce particles cost"

        child = Workspace.sibling(Path(ec.APP_DIR), "godot-two")
        assert (child.root / "hal_config.json").exists() is False  # waits for the child
        profiles = json.loads(child.profiles_file.read_text(encoding="utf-8"))
        assert profiles[0]["name"] == "Godot Two"
        win._finish_reveals()
        assert "Brother window" in win.lbl_banner.text()
    finally:
        win.deleteLater()


def test_send_to_another_window_without_an_item_skips_the_handoff(qapp, monkeypatch):
    win = _win(qapp)
    spawned: list[list[str]] = []
    try:
        monkeypatch.setattr(ec.subprocess, "Popen", lambda command, **kwargs: spawned.append(list(command)) or type("P", (), {"pid": 1})())
        win.send_to_another_window("task", None)
        assert len(spawned) == 1
        assert "--handoff" not in spawned[0]
    finally:
        win.deleteLater()


def test_adopt_handoff_parks_a_task_without_running(qapp):
    win = _win(qapp)
    try:
        handoff = Handoff(kind="finding", payload={"title": "Lock in loop", "file": "A.cs"}, source_workspace="C:/w/main")
        win._adopt_handoff(handoff)
        assert [task["title"] for task in win.tasks] == ["Lock in loop"]
        assert win.tasks[0]["status"] == "pending"
        assert win.queue_list.count() == 1
        win._finish_reveals()
        assert "nothing runs until you press Grind" in win.lbl_banner.text()

        win._adopt_handoff(handoff)  # same finding again: no duplicate row
        assert len(win.tasks) == 1
    finally:
        win.deleteLater()


def test_adopt_handoff_message_lands_in_the_composer(qapp):
    win = _win(qapp)
    try:
        win._adopt_handoff(Handoff(kind="message", payload={"text": "review this turn"}, source_workspace="C:/w/x"))
        assert win.chat_input.toPlainText() == "review this turn"
        assert win.right_tabs.currentIndex() == 2
        assert win.tasks == []
    finally:
        win.deleteLater()


def test_startup_profile_is_adopted_on_boot(qapp):
    ws = Workspace.sibling(Path(ec.APP_DIR), "boot").ensure()
    ws.seed_profile(
        {
            "id": "alpha",
            "name": "Alpha",
            "fields": {"repo_path": "C:/boot", "allowed_folders": "Packages", "gate_mode": "generic_script"},
        }
    )
    win = ec.CompanionApp(ws, startup_profile="alpha")
    try:
        assert win.cfg["repo_path"] == "C:/boot"
        assert win.ed_repo.text() == "C:/boot"
        assert win.active_profile_id == "alpha"
    finally:
        win.deleteLater()


def test_reveal_and_burst_are_safe_to_run(qapp):
    win = _win(qapp)
    try:
        win.play_reveal()
        assert win._reveal_group.state() in (
            ec.QAbstractAnimation.Running,
            ec.QAbstractAnimation.Stopped,
        )
        win.setWindowOpacity(1.0)
        win.burst_at(win.btn_fold)
        overlays = [child for child in win.children() if isinstance(child, ec.BurstOverlay)]
        assert overlays, "the burst ring should exist while it animates"
    finally:
        win.deleteLater()


def test_each_spawn_gets_its_own_workspace(qapp):
    win = _win(qapp)
    try:
        win.pf_name.setText("Twin")
        win.save_active_profile()
        first = win.sibling_workspace()
        first.config_file.write_text("{}", encoding="utf-8")  # simulate the first brother booting
        second = win.sibling_workspace()
        assert first.root != second.root
        assert second.root.name == "twin-2"
    finally:
        win.deleteLater()
