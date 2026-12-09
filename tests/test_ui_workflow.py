"""Chat -> queue, per-task plans, single-task runs, pre-grind preview, reveal effect."""

from __future__ import annotations

from pathlib import Path

import hal_app as ec
from hal.chat import ChatThread


def _win(qapp):
    return ec.CompanionApp()


def _reviewer(win, tmp_path: Path, text: str) -> None:
    win.chat_thread = ChatThread(tmp_path)
    win.chat_thread.record("reviewer", text)


LABELLED = (
    "Here is the surgical fix.\n\n"
    "SEVERITY: HIGH\n"
    "TITLE: Cache the step list\n"
    "LOCATION: VoxelLodWorldHost.cs:L120\n"
    "FIX: Hoist the array into a field.\n"
)


def test_send_to_queue_parses_the_reviewer_answer(qapp, tmp_path):
    win = _win(qapp)
    try:
        _reviewer(win, tmp_path, LABELLED)
        win.on_chat_send_to_queue()
        assert len(win.tasks) == 1
        task = win.tasks[0]
        assert task["title"] == "Cache the step list"
        assert task["severity"] == "HIGH"
        assert task["status"] == "pending"
        assert task["source"] == "chat"
        assert win.queue_list.count() == 1
        assert win.queue_list.currentRow() == 0
    finally:
        win.deleteLater()


def test_send_to_queue_keeps_prose_and_skips_duplicates(qapp, tmp_path):
    win = _win(qapp)
    try:
        _reviewer(win, tmp_path, "Try hoisting the lookup.\nThen re-run the seeds.")
        win.tasks = [{"title": "existing", "details": "keep me", "status": "pending"}]
        win.on_chat_send_to_queue()
        assert [task["title"] for task in win.tasks] == ["existing", "Try hoisting the lookup."]

        win.on_chat_send_to_queue()  # same answer again: nothing new
        assert len(win.tasks) == 2
    finally:
        win.deleteLater()


def test_send_to_queue_without_a_turn_explains_itself(qapp):
    win = _win(qapp)
    try:
        win.on_chat_send_to_queue()
        win._finish_reveals()
        assert "Nothing to queue" in win.lbl_banner.text()
        assert win.tasks == []
    finally:
        win.deleteLater()


def test_promote_plan_attaches_to_the_selected_task(qapp, tmp_path):
    win = _win(qapp)
    try:
        _reviewer(win, tmp_path, "1. Hoist the list.\n2. Cache the StringName.\n3. Re-run seeds.")
        win.tasks = [{"title": "Reduce particles cost", "details": "x", "status": "pending"}]
        win.refresh_queue_ui()
        win.queue_list.setCurrentRow(0)
        win.cmb_promote_target.setCurrentIndex(3)

        win.on_promote_to_rubric()

        plan_path = Path(win.tasks[0]["plan_path"])
        assert plan_path == Path(ec.APP_DIR) / "plans" / "reduce-particles-cost.md"
        assert "Hoist the list" in plan_path.read_text(encoding="utf-8")
        win._finish_reveals()
        assert "Plan for Reduce particles cost" in win.answer_pane.toPlainText()
        assert "plan attached" in win.console.toPlainText().lower()
    finally:
        win.deleteLater()


def test_promote_plan_needs_a_selected_task(qapp, tmp_path):
    win = _win(qapp)
    try:
        _reviewer(win, tmp_path, "1. step")
        win.tasks = []
        win.refresh_queue_ui()
        win.cmb_promote_target.setCurrentIndex(3)
        win.on_promote_to_rubric()
        win._finish_reveals()
        assert "Select the queue task" in win.lbl_banner.text()
    finally:
        win.deleteLater()


def test_task_dialog_saves_and_clears_the_plan_path(qapp):
    win = _win(qapp)
    try:
        task = {"title": "T", "details": "D", "status": "pending", "plan_path": "plans/x.md"}
        dlg = ec.TaskDetailDialog(task, win)
        try:
            assert dlg.ed_plan.text() == "plans/x.md"
            dlg.ed_plan.setText("")
            dlg.accept()
        finally:
            dlg.deleteLater()
    finally:
        win.deleteLater()


def test_grind_preview_lists_named_files_and_dirty_state(qapp, monkeypatch):
    win = _win(qapp)
    try:
        monkeypatch.setattr(win, "_dirty_files", lambda: ["Game/A.cs"])
        text = win._grind_preview_text(
            [{"file": "Game/B.cs", "details": "LOCATION: Game/C.cs:L10"}, {"details": "no file"}]
        )
        assert "2 task(s)" in text
        assert "Game/B.cs" in text and "Game/C.cs" in text
        assert "1 file(s) already dirty" in text
    finally:
        win.deleteLater()


def test_grind_preview_mentions_a_clean_tree(qapp, monkeypatch):
    win = _win(qapp)
    try:
        monkeypatch.setattr(win, "_dirty_files", lambda: [])
        text = win._grind_preview_text([{"details": "no file"}])
        assert "Working tree is clean." in text
        assert "chooses the target itself" in text
    finally:
        win.deleteLater()


def test_cancelling_the_preview_starts_nothing(qapp, monkeypatch):
    win = _win(qapp)
    try:
        win.tasks = [{"title": "t", "details": "d", "status": "pending"}]
        win.refresh_queue_ui()
        monkeypatch.setattr(win, "_confirm_grind_preview", lambda tasks: False)
        win.start_worker("grind")
        assert win.worker is None
        assert "cancelled at the pre-flight preview" in win.console.toPlainText()
    finally:
        win.deleteLater()


def test_run_single_task_passes_only_that_task(qapp, monkeypatch):
    win = _win(qapp)
    try:
        win.tasks = [{"title": "keep", "details": "d", "status": "pending"}]
        seen: dict = {}
        monkeypatch.setattr(
            win, "start_worker", lambda mode, tasks_override=None: seen.update(mode=mode, tasks=tasks_override)
        )
        task = win.tasks[0]
        win.run_single_task(task)
        assert seen["mode"] == "grind"
        assert seen["tasks"] == [task]
    finally:
        win.deleteLater()


def test_explain_in_chat_prefills_the_composer(qapp):
    win = _win(qapp)
    try:
        win.explain_in_chat({"title": "Lock in loop", "file": "Game/A.cs", "line_start": 5, "details": "evidence"})
        text = win.chat_input.toPlainText()
        assert "TITLE: Lock in loop" in text
        assert "Game/A.cs:L5" in text
        assert "3-step plan" in text
        assert win.right_tabs.currentIndex() == 2  # Chat tab
    finally:
        win.deleteLater()


def test_reveal_animates_then_finishes_instantly(qapp):
    win = _win(qapp)
    try:
        win.whimsy_level = "full"
        win._set_answer_text("y" * 400)
        assert win._answer_reveal.is_running() is True
        assert len(win.answer_pane.toPlainText()) < 400
        win._finish_reveals()
        assert win.answer_pane.toPlainText() == "y" * 400
        assert win._answer_reveal.is_running() is False
    finally:
        win.deleteLater()


def test_reveal_is_off_at_whimsy_off(qapp):
    win = _win(qapp)
    try:
        win.whimsy_level = "off"
        win._set_answer_text("instant")
        assert win.answer_pane.toPlainText() == "instant"
        assert win._answer_reveal.is_running() is False
    finally:
        win.deleteLater()


def test_reveal_skips_the_answer_pane_at_whimsy_calm(qapp):
    win = _win(qapp)
    try:
        win.whimsy_level = "calm"
        win._show_banner("a calm banner still types")
        assert win._banner_reveal.is_running() is True
        win._set_answer_text("no typing here")
        assert win.answer_pane.toPlainText() == "no typing here"
    finally:
        win.deleteLater()


def test_remove_drops_the_live_task_not_just_the_row(qapp):
    win = _win(qapp)
    try:
        win.tasks = [
            {"title": "one", "details": "a", "status": "pending"},
            {"title": "two", "details": "b", "status": "pending"},
        ]
        win.refresh_queue_ui()
        win.queue_list.setCurrentRow(0)
        win.remove_selected_task()
        assert [task["title"] for task in win.tasks] == ["two"]
        assert win.queue_list.count() == 1
    finally:
        win.deleteLater()


def test_queue_keeps_task_identity_across_saves(qapp):
    win = _win(qapp)
    try:
        win.tasks = [{"title": "one", "details": "a", "status": "pending"}]
        win.refresh_queue_ui()
        task = win.tasks[0]
        win.save_queue()
        assert win.tasks[0] is task
        assert task["id"]
    finally:
        win.deleteLater()


def test_isolation_and_pause_toggles_round_trip(qapp):
    win = _win(qapp)
    try:
        win.chk_sandbox.setChecked(True)
        win.chk_pause.setChecked(True)
        win.save_config()
        assert win.cfg["sandbox_worktree"] is True
        assert win.cfg["pause_between_tasks"] is True
        assert "worktree" in win.chk_sandbox.toolTip().lower()
    finally:
        win.deleteLater()
