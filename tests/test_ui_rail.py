"""Workspace rail: rows, switch-in-place, profiles, collapse, warm backends and the pause rule."""

from __future__ import annotations

import json

import hal_app as ec
from hal.contexts import WorkspaceContext
from hal.workspace import Workspace


def _win(qapp):
    return ec.CompanionApp()


def _sibling(name: str, cfg: dict | None = None) -> Workspace:
    workspace = Workspace.sibling(ec.APP_DIR, name).ensure()
    workspace.config_file.write_text(json.dumps(cfg or {}), encoding="utf-8")
    return workspace


def test_rail_lists_main_and_siblings(qapp):
    win = _win(qapp)
    try:
        beta = _sibling("beta")
        win.refresh_rail()
        rows = [
            win.workspace_rail.workspaces.item(index).text()
            for index in range(win.workspace_rail.workspaces.count())
        ]
        labels = {row.split("  (")[0] for row in rows}
        assert "HAL-1000" in labels
        assert beta.root.name in labels
    finally:
        win.close()


def test_switch_in_place_reloads_config_and_theme(qapp):
    win = _win(qapp)
    try:
        beta = _sibling("beta", {"theme": "matrix", "repo_path": "E:/other", "ui_zoom": 1.2})
        win.on_rail_workspace(str(beta.root))
        assert win.ws.root == beta.root
        assert win.cfg["theme"] == "matrix"
        assert win.theme_name == "matrix"
        assert win.cfg["repo_path"] == "E:/other"
        assert abs(win.ui_zoom - 1.2) < 0.001
        assert "beta" in win.windowTitle()
        assert str(beta.root) in win._contexts
        main = str(ec.APP_DIR)
        win.on_rail_workspace(main)
        assert win.ws.root == ec.APP_DIR
        assert "HAL-1000" in win.windowTitle()
    finally:
        win.close()


def test_switch_writes_the_leaving_config(qapp):
    win = _win(qapp)
    try:
        beta = _sibling("beta", {"theme": "aero"})
        win.ed_repo.setText("D:/kept")
        win.save_config()
        win.on_rail_workspace(str(beta.root))
        saved = json.loads((ec.APP_DIR / "hal_config.json").read_text(encoding="utf-8"))
        assert saved["repo_path"] == "D:/kept"
        assert win.cfg["repo_path"] == ""
    finally:
        win.close()


def test_switch_refuses_while_a_chat_job_runs(qapp):
    win = _win(qapp)
    try:
        beta = _sibling("beta")

        class _Running:
            def isRunning(self):
                return True

        win.ctx.chat_worker = _Running()
        win.on_rail_workspace(str(beta.root))
        win._finish_reveals()
        assert win.ws.root == ec.APP_DIR
        assert "before switching" in win.lbl_banner.text()
        win.ctx.chat_worker = None
    finally:
        win.close()


def test_profile_click_reloads_in_place(qapp, monkeypatch):
    win = _win(qapp)
    applied = []
    try:
        profile = win.profiles_store.ensure_default(win.cfg)[0]
        monkeypatch.setattr(win, "_apply_profile", lambda p, persist=True: applied.append(p.id))
        monkeypatch.setattr(win, "refresh_profiles", lambda select_id="": None)
        win.on_rail_profile(profile.id)
        assert applied == [profile.id]
        assert win.active_profile_id == profile.id
    finally:
        win.close()


def test_rail_collapses_to_the_spine_and_remembers_it(qapp):
    win = _win(qapp)
    try:
        assert win.workspace_rail.width() == ec.WorkspaceRail.EXPANDED
        win.workspace_rail.set_collapsed(True)
        assert win.workspace_rail.width() == ec.WorkspaceRail.SPINE
        assert win.workspace_rail.is_collapsed() is True
        assert win.cfg["sidebar_collapsed"] is True
        win.toggle_rail()
        assert win.workspace_rail.isHidden() is True
        assert win.cfg["sidebar_open"] is False
    finally:
        win.close()


def test_hidden_audits_are_paused_when_a_benchmark_starts(qapp):
    win = _win(qapp)
    stopped = []

    class _Job:
        def isRunning(self):
            return True

        def request_stop(self):
            stopped.append("stop")

    try:
        other = WorkspaceContext(ws=Workspace.main(ec.APP_DIR / "other"))
        other.worker = _Job()
        win._contexts[other.key] = other
        win._pause_hidden_workspaces()
        assert stopped == ["stop"]
    finally:
        win.close()


def test_warm_backends_keep_only_three(qapp):
    win = _win(qapp)
    closed = []

    class _Session:
        def __init__(self, name):
            self.name = name

        def close(self):
            closed.append(self.name)

    original = win.ctx
    try:
        for name in ("a", "b", "c", "d"):
            ctx = WorkspaceContext(ws=Workspace.main(ec.APP_DIR / name))
            ctx.chat_session = _Session(name)
            win._contexts[ctx.key] = ctx
            win.ctx = ctx
            win._warm_backends()
        assert closed == ["a"]
        assert len(win._warm_order) == 3
    finally:
        win.ctx = original
        win.close()
