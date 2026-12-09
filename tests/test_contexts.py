"""Workspace contexts: the window reads its cfg and paths through one, so a swap is a pointer move."""

from __future__ import annotations

from pathlib import Path

import hal_app as ec
from hal.contexts import WorkspaceContext
from hal.workspace import Workspace


class _Job:
    def __init__(self, running: bool):
        self._running = running

    def isRunning(self) -> bool:
        return self._running


def test_busy_names_only_the_jobs_that_run(tmp_path):
    ctx = WorkspaceContext(ws=Workspace.main(tmp_path))
    assert ctx.busy() == []
    ctx.worker = _Job(False)
    ctx.chat_worker = _Job(True)
    ctx.spec_wizard = _Job(True)
    assert ctx.busy() == ["chat", "spec draft"]


def test_label_and_key_follow_the_workspace(tmp_path):
    main = WorkspaceContext(ws=Workspace.main(tmp_path))
    sibling = WorkspaceContext(ws=Workspace.sibling(tmp_path, "beta"))
    assert main.label == "HAL-1000"
    assert sibling.label == "beta"
    assert sibling.key.endswith("beta")


def test_review_file_lives_under_the_workspace(tmp_path):
    ctx = WorkspaceContext(ws=Workspace.main(tmp_path))
    target = ctx.review_file("20250101-000000")
    assert target.parent == tmp_path / "reviews"
    assert target.parent.is_dir()


def test_window_reads_cfg_and_paths_through_the_context(qapp, tmp_path):
    win = ec.CompanionApp()
    try:
        assert win.cfg is win.ctx.cfg
        original = win.cfg
        other = WorkspaceContext(ws=Workspace.main(tmp_path), cfg={"theme": "aero"})
        win.ctx = other
        assert win.cfg == {"theme": "aero"}
        assert win.cfg is not original
        assert win.ws.root == Path(tmp_path)
    finally:
        win.close()


def test_cfg_and_ws_stay_assignable(qapp, tmp_path):
    win = ec.CompanionApp()
    try:
        win.cfg = {"theme": "matrix"}
        assert win.ctx.cfg == {"theme": "matrix"}
        win.ws = Workspace.sibling(tmp_path, "gamma")
        assert win.ctx.ws.root == Path(tmp_path) / "workspaces" / "gamma"
    finally:
        win.close()
