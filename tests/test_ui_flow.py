"""The linear flow: the stepper, the four pages, and Simple versus Expert."""

from __future__ import annotations

import json
import time

import hal_app as ec
from PySide6.QtTest import QTest
from hal.pipeline import new_run, write_findings, write_intent, write_plan

PLAN_REPLY = """# Plan

```json
{"core": [{"title": "Reuse the buffer", "severity": "HIGH"}], "optional": [{"title": "Cache it"}]}
```
"""

FINDING = {
    "severity": "HIGH",
    "title": "Hot loop allocates",
    "location": "Packages/Core/System.cs:L120",
    "file": "Packages/Core/System.cs",
}


def _win(qapp):
    return ec.CompanionApp()


def _seeded(win) -> None:
    run = new_run(win.ws.root)
    write_intent(run, "find allocation bugs")
    write_findings(run, [dict(FINDING)], {"source": "audit"})
    win._audit_run = run


def test_stepper_replaces_the_status_pill_and_orders_the_flow(qapp):
    win = _win(qapp)
    try:
        assert win.lbl_status.isHidden() is True
        assert win.step_bar.isHidden() is False
        names = [win.tabs.tabText(i) for i in range(win.tabs.count())]
        assert names[:4] == ["Intent", "Audit", "Plan", "Loop & Telemetry"]
        assert win._flow_pages == {"intent": 0, "audit": 1, "plan": 2, "loop": 3}
        assert win.step_bar.LABELS == ("Intent", "Audit", "Plan", "Loop")
        assert win.step_bar.CAPTIONS[0] == "what to look for"
    finally:
        win.deleteLater()


def test_simple_hides_the_workbenches_and_expert_brings_them_back(qapp):
    win = _win(qapp)
    try:
        assert win.ui_mode == "simple"
        # The flow pages are never tabs: the top bar is the only way to reach them.
        assert all(win.tabs.isTabVisible(i) is False for i in range(4))
        assert win.tabs.tabBar().isHidden() is True  # nothing left to click down there
        assert win.right_tabs.isTabVisible(2) is True  # Chat stays
        win.set_ui_mode("expert", persist=False)
        assert win.btn_mode_expert.isChecked() is True
        assert win.tabs.tabBar().isHidden() is False
        for name in ec.CompanionApp.EXPERT_TABS:
            assert win.tabs.isTabVisible([win.tabs.tabText(i) for i in range(win.tabs.count())].index(name))
        assert all(win.tabs.isTabVisible(i) is False for i in range(4))
        win.set_ui_mode("simple", persist=False)
        assert win.btn_mode_simple.isChecked() is True
        assert win.tabs.tabBar().isHidden() is True
    finally:
        win.deleteLater()


def test_ui_mode_is_persisted(qapp):
    win = _win(qapp)
    try:
        win.set_ui_mode("expert", persist=False)
        win.save_config()
        saved = json.loads(win.ws.config_file.read_text(encoding="utf-8"))
        assert saved["ui_mode"] == "expert"
        assert saved["delta_between_tranches"] is True
    finally:
        win.close()


def test_step_click_opens_that_page(qapp):
    win = _win(qapp)
    try:
        win.step_bar.step_clicked.emit(2)
        assert win.tabs.currentWidget() is win.page_plan
        win.step_bar.step_clicked.emit(3)
        assert win.tabs.currentWidget() is win.mission_tab
        win.step_bar.step_clicked.emit(0)
        assert win.tabs.currentWidget() is win.page_intent
    finally:
        win.deleteLater()


def test_the_rail_rests_where_the_artifacts_left_it(qapp):
    win = _win(qapp)
    try:
        assert win.step_bar.current == 0
        _seeded(win)
        win._sync_step_bar()
        assert win.step_bar.current == 1
        assert win.step_bar.states[:2] == ["done", "active"]
        run = win._audit_run
        write_plan(run, PLAN_REPLY)
        win.tasks = []
        win._sync_step_bar()
        assert win.step_bar.current == 2
        win.tasks = [{"id": "core-1", "tranche": "core", "enabled": True, "title": "t"}]
        win._sync_step_bar()
        assert win.step_bar.current == 3
    finally:
        win.deleteLater()


def test_a_failure_turns_that_step_red(qapp):
    win = _win(qapp)
    try:
        win._on_plan_done({"error": "no backend answered"})
        assert win.step_bar.current == 2
        assert win.step_bar.states[2] == "error"
        assert "no backend answered" in win.step_bar.toolTip()
        win._sync_step_bar()
        assert "error" in win.step_bar.states
    finally:
        win.deleteLater()


def test_optional_tranche_is_parked_until_checked(qapp):
    win = _win(qapp)
    try:
        _seeded(win)
        write_plan(win._audit_run, PLAN_REPLY)
        win.tasks = [
            {"id": "core-1", "tranche": "core", "enabled": True, "title": "core work"},
            {"id": "optional-1", "tranche": "optional", "enabled": False, "title": "cache it"},
        ]
        win.refresh_plan_page()
        assert win.opt_list.count() == 1
        item = win.opt_list.item(0)
        item.setCheckState(ec.Qt.Checked)
        assert win._task_for_id("optional-1")["enabled"] is True
        item.setCheckState(ec.Qt.Unchecked)
        assert win._task_for_id("optional-1")["enabled"] is False
    finally:
        win.deleteLater()


def test_plan_page_shows_the_artifacts(qapp):
    win = _win(qapp)
    try:
        _seeded(win)
        write_plan(win._audit_run, PLAN_REPLY)
        win.refresh_plan_page()
        assert "Audit findings" in win.findings_preview.toPlainText()
        assert "Action plan" in win.plan_preview.toPlainText()
    finally:
        win.deleteLater()


def test_a_finished_grind_schedules_a_delta_audit(qapp, tmp_path):
    win = _win(qapp)
    started: list[str] = []
    try:
        _seeded(win)
        repo = tmp_path / "repo"
        repo.mkdir()
        touched = repo / "Game.cs"
        touched.write_text("// moved\n", encoding="utf-8")
        future = time.time() + 5
        import os

        os.utime(touched, (future, future))
        win.cfg["repo_path"] = str(repo)
        win.cfg["delta_between_tranches"] = True
        win.start_worker = lambda mode, tasks_override=None: started.append(mode)
        win.worker = type("W", (), {"mode": "grind"})()
        win.on_worker_finished()
        qapp.processEvents()
        assert started == ["audit"]
    finally:
        win.deleteLater()


def test_a_quiet_tree_skips_the_delta_audit(qapp, tmp_path):
    win = _win(qapp)
    started: list[str] = []
    try:
        _seeded(win)
        repo = tmp_path / "repo"
        repo.mkdir()
        stale = repo / "Game.cs"
        stale.write_text("// quiet\n", encoding="utf-8")
        old = win._audit_run.findings_json.stat().st_mtime - 600
        import os

        os.utime(stale, (old, old))
        win.cfg["repo_path"] = str(repo)
        win.start_worker = lambda mode, tasks_override=None: started.append(mode)
        win.worker = type("W", (), {"mode": "grind"})()
        win.on_worker_finished()
        qapp.processEvents()
        assert started == []
    finally:
        win.deleteLater()


def test_pushing_config_keeps_the_mode(qapp):
    win = _win(qapp)
    try:
        win.set_ui_mode("expert", persist=False)
        win._push_config_to_setup()
        assert win.ui_mode == "expert"
        assert win.btn_mode_expert.isChecked() is True
    finally:
        win.deleteLater()


def test_switching_tabs_cross_fades_the_page_you_left(qapp):
    win = _win(qapp)
    try:
        win.whimsy_level = "full"
        win.show()
        qapp.processEvents()
        win.tabs.setCurrentIndex(0)
        qapp.processEvents()
        win._capture_tab_ghost(0)
        assert win._tab_ghost is not None and not win._tab_ghost.isNull()
        win.tabs.setCurrentIndex(1)
        qapp.processEvents()
        assert win._tab_ghost is None  # consumed once, never replayed on the next switch
        ghosts = [label for label in win._tab_ghosts if label is not None]
        assert ghosts and ghosts[0].parent() is win.tabs
        assert ghosts[0].pixmap() is not None and not ghosts[0].pixmap().isNull()
        page = win.tabs.widget(1)
        assert page.graphicsEffect() is not None
    finally:
        win.deleteLater()


def test_switching_tabs_repeatedly_does_not_touch_deleted_ghosts(qapp, capsys):
    win = _win(qapp)
    try:
        win.whimsy_level = "full"
        win.show()
        qapp.processEvents()
        for step in range(6):
            cur = win.tabs.currentIndex()
            nxt = (cur + 1) % 4
            win._capture_tab_ghost(cur)
            win.tabs.setCurrentIndex(nxt)
            # Let the first fade finish and delete its QLabel before wrapping >3 ghosts.
            QTest.qWait(220 if step == 0 else 10)
        assert len(win._tab_ghosts) <= 3
        assert "RuntimeError" not in capsys.readouterr().err
    finally:
        win.deleteLater()


def test_tab_motion_is_skipped_at_whimsy_off(qapp):
    win = _win(qapp)
    try:
        win.whimsy_level = "off"
        win.show()
        qapp.processEvents()
        win._capture_tab_ghost(0)
        assert win._tab_ghost is None
        win.tabs.setCurrentIndex(2)
        qapp.processEvents()
        assert win.tabs.widget(2).graphicsEffect() is None
        assert win._tab_ghosts == []
    finally:
        win.deleteLater()


def test_the_flow_band_takes_the_whole_top_bar(qapp):
    win = _win(qapp)
    try:
        win.resize(1180, 760)
        win.show()
        qapp.processEvents()
        bar = win.step_bar
        assert bar.width() == win.width()  # the bar's second tier, edge to edge
        assert bar.height() >= 44
        assert bar.parent() is win.centralWidget()
        # four equal slices, each wide enough for its label at any sane size
        rects = [bar._slot_rect(i) for i in range(4)]
        assert rects[0].left() >= 0 and rects[-1].right() <= bar.width()
        assert all(a.right() < b.left() for a, b in zip(rects, rects[1:]))
        win.resize(700, 700)
        qapp.processEvents()
        assert bar.slot_width() > 120
    finally:
        win.deleteLater()


def test_clicking_the_band_opens_the_step(qapp):
    win = _win(qapp)
    try:
        win.resize(1180, 760)
        win.show()
        qapp.processEvents()
        bar = win.step_bar
        QTest.mouseClick(bar, ec.Qt.LeftButton, pos=bar._slot_rect(2).center().toPoint())
        assert win.tabs.currentWidget() is win.page_plan
    finally:
        win.deleteLater()
