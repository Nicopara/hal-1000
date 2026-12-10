"""The intent composer: Enter sends, the scope is per run, the history keeps the receipts."""

from __future__ import annotations

import json

import hal_app as ec
from hal.pipeline import new_run, write_findings, write_intent
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

FINDING = {"severity": "HIGH", "title": "allocates", "location": "a.py:L1", "file": "a.py"}


def _win(qapp):
    return ec.CompanionApp()


def test_enter_sends_the_intent_on_the_chosen_scope_and_advances(qapp):
    win = _win(qapp)
    started: list[tuple] = []
    try:
        win.start_worker = lambda mode, tasks_override=None, folders_override=None: started.append(
            (mode, folders_override)
        )
        win.cfg["intent_scope"] = "Packages,Game"
        win.ed_intent.setPlainText("find allocation churn")
        QTest.keyClick(win.ed_intent, Qt.Key_Return)
        qapp.processEvents()
        assert started == [("audit", "Packages,Game")]
        assert win.cfg["intent"] == "find allocation churn"
        assert win.tabs.currentWidget() is win.page_audit
        saved = json.loads(win.ws.config_file.read_text(encoding="utf-8"))
        assert saved["intent"] == "find allocation churn"
        assert saved["intent_scope"] == "Packages,Game"
    finally:
        win.close()


def test_shift_enter_is_a_newline_not_a_send(qapp):
    win = _win(qapp)
    sent: list = []
    try:
        win.start_worker = lambda *a, **k: sent.append(a)
        win.ed_intent.setPlainText("one")
        win.ed_intent.moveCursor(ec.QTextCursor.End)
        QTest.keyClick(win.ed_intent, Qt.Key_Return, Qt.ShiftModifier)
        assert sent == []
        assert "one" in win.ed_intent.toPlainText() and win.ed_intent.toPlainText().count("\n") == 1
    finally:
        win.deleteLater()


def test_an_empty_intent_refuses_to_spend(qapp):
    win = _win(qapp)
    try:
        sent: list = []
        win.start_worker = lambda *a, **k: sent.append(a)
        win.whimsy_level = "off"  # no typewriter reveal: read the banner text directly
        win.ed_intent.setPlainText("   ")
        win.on_send_intent()
        assert sent == []
        assert "intent" in win.lbl_banner.text().lower()
    finally:
        win.deleteLater()


def test_the_send_button_does_the_same_as_enter(qapp):
    win = _win(qapp)
    started: list = []
    try:
        win.start_worker = lambda mode, tasks_override=None, folders_override=None: started.append(mode)
        win.ed_intent.setPlainText("look at the streamer")
        win.btn_audit.click()
        qapp.processEvents()
        assert started == ["audit"]
    finally:
        win.deleteLater()


def test_the_scope_picker_lists_repo_folders_and_returns_the_ticked_ones(qapp, tmp_path):
    repo = tmp_path / "repo"
    (repo / "Packages" / "Core").mkdir(parents=True)
    (repo / "Game").mkdir()
    (repo / ".git").mkdir()
    dialog = ec.ScopePicker(repo, ["Packages"], None)
    try:
        names = list(dialog._checks)
        assert "Packages" in names and "Packages/Core" in names and "Game" in names
        assert ".git" not in names
        assert dialog.chosen() == ["Packages"]  # the preselection, nothing else (exact match only)
        dialog._checks["Game"].setChecked(True)
        dialog._checks["Packages/Core"].setChecked(True)  # folded into the parent it lives in
        assert sorted(dialog.chosen()) == ["Game", "Packages"]
    finally:
        dialog.deleteLater()


def test_history_lists_runs_with_their_result(qapp):
    win = _win(qapp)
    try:
        run = new_run(win.ws.root, stamp="20260101-000000")
        write_intent(run, "find the churn")
        write_findings(run, [dict(FINDING)], {})
        win.refresh_intent_history()
        assert win.intent_history.count() == 1
        text = win.intent_history.item(0).text()
        assert "1 findings" in text and "find the churn" in text
        win.intent_history.itemClicked.emit(win.intent_history.item(0))
        assert win.ed_intent.toPlainText() == "find the churn"
        assert win._audit_run is not None and win._audit_run.stamp == "20260101-000000"
    finally:
        win.deleteLater()


def test_no_scope_means_the_repo_root_and_the_receipt_says_so(qapp):
    win = _win(qapp)
    started: list = []
    try:
        def fake_start(mode, tasks_override=None, folders_override=None):
            started.append((mode, folders_override))
            win._audit_run = new_run(win.ws.root, stamp="20260102-000000")

        win.start_worker = fake_start
        win.cfg["intent_scope"] = ""
        win.ed_intent.setPlainText("look for churn")
        win.on_send_intent()
        assert started == [("audit", ".")]  # the root is the only pointer, never the saved folders
        receipt = win.lbl_intent_receipt.text()
        assert "sent -> audit 20260102-000000" in receipt and "running" in receipt
        assert "repo root" in receipt
    finally:
        win.deleteLater()


def test_clicking_history_reads_the_run_back_in_the_detail_pane(qapp):
    win = _win(qapp)
    try:
        run = new_run(win.ws.root, stamp="20260103-000000")
        write_intent(run, "find the churn")
        write_findings(run, [dict(FINDING)], {})
        run.plan_md.write_text("# plan" + chr(10) + "- tranche 1: bound the allocator" + chr(10), encoding="utf-8")
        win.refresh_intent_history()
        win.intent_history.itemClicked.emit(win.intent_history.item(0))
        text = win.intent_detail.toPlainText()
        assert "RUN 20260103-000000" in text
        assert "find the churn" in text
        assert "FINDINGS" in text and "allocates" in text
        assert "bound the allocator" in text
        assert "plan ready" in win.lbl_intent_receipt.text()
    finally:
        win.deleteLater()


def test_the_theme_switcher_lives_in_the_top_bar_and_applies(qapp):
    win = _win(qapp)
    try:
        labels = [action.text() for action in win._theme_menu.actions()]
        assert len(labels) == len(ec.theme_names())
        assert any("Ad Astra" in label for label in labels)
        win.apply_theme("matrix", persist=False)
        assert win.theme_name == "matrix"
        assert "Matrix" in win.btn_theme.text()
        win.apply_theme("galaxy", persist=False)  # the alias people actually type
        assert win.theme_name == ec.DEFAULT_THEME
    finally:
        win.deleteLater()


def test_a_fresh_config_defaults_to_the_star_field(qapp):
    win = _win(qapp)
    try:
        assert win.cfg["theme"] == ec.DEFAULT_THEME == "adastra"
        assert win.theme_name == "adastra"
    finally:
        win.deleteLater()
