import json
from pathlib import Path

import hal_app as ec
from hal.chat import ChatThread
from hal.history import GatePoint, append_point, history_path
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest


def test_chat_tab_exists_with_composer_and_promote_controls(qapp):
    win = ec.CompanionApp()
    try:
        tabs = [win.right_tabs.tabText(i) for i in range(win.right_tabs.count())]
        assert tabs == ["Console", "Agent Answer", "Chat", "Memory"]
        assert win.chat_pane.objectName() == "ChatPane"
        assert win.chat_pane.isReadOnly() is True
        assert win.chat_input.isReadOnly() is False
        assert win.cmb_promote_target.count() == 4
        assert win.btn_chat_send.isEnabled() is True
    finally:
        win.deleteLater()


def test_ensure_chat_builds_a_session_without_starting_an_agent(qapp):
    win = ec.CompanionApp()
    try:
        session = win._ensure_chat()
        assert session is win._ensure_chat()  # reused across calls
        assert session.session is None  # no subprocess until the first send
        assert win.chat_thread.repo == Path(str(win.cfg.get("repo_path", "") or "."))
        assert "not probed" in win.lbl_chat_meta.text()
    finally:
        win.deleteLater()


def test_attach_updates_the_token_estimate(qapp, tmp_path):
    win = ec.CompanionApp()
    sample = tmp_path / "sample.cs"
    sample.write_text("class A {}\n" * 100, encoding="utf-8")
    try:
        win.chat_attachments = [sample]
        session = win._ensure_chat()
        plan = session.plan("why?", win.chat_attachments)
        assert plan.tokens > 0
        assert any(a.path == sample for a in plan.attachments)
    finally:
        win.deleteLater()


def test_capture_writes_a_frame_and_sets_the_pending_image(qapp, tmp_path):
    win = ec.CompanionApp()
    try:
        win.cfg["capture_dir"] = str(tmp_path / "caps")
        win._grab_game_frame = lambda: b"\x89PNG-fake-frame"
        win.on_capture_frame()
        assert win.chat_frame is not None
        assert win.chat_frame.path.is_file()
        assert win.chat_frame.sidecar.is_file()
        meta = json.loads(win.chat_frame.sidecar.read_text(encoding="utf-8"))
        assert "captured_at" in meta and "commit" in meta
        assert win.chat_include_frame is False  # only Critique frame enables it
        assert "frame ready" in win.lbl_chat_estimate.text()
    finally:
        win.deleteLater()


def test_capture_without_a_game_window_explains_itself(qapp):
    win = ec.CompanionApp()
    try:
        win._grab_game_frame = lambda: None
        win.on_capture_frame()
        assert win.chat_frame is None
        win._finish_reveals()
        assert win.lbl_banner.isHidden() is False
        assert "No game window matched" in win.lbl_banner.text()
    finally:
        win.deleteLater()


def test_critique_frame_enables_the_image_and_sends(qapp, tmp_path):
    win = ec.CompanionApp()
    sent = []
    try:
        win.cfg["capture_dir"] = str(tmp_path / "caps")
        win._grab_game_frame = lambda: b"\x89PNG-fake-frame"
        win.on_chat_send = lambda: sent.append(win.chat_include_frame)
        session = win._ensure_chat()
        session.backend = ec.Backend("vision-able", ["x"], kind="acp", supports_images=True)
        win.on_critique_frame()
        assert win.chat_frame is not None
        assert sent == [True]
        assert "rendering defects" in win.chat_input.toPlainText()
    finally:
        win.deleteLater()


def test_promote_writes_the_rubric_and_shows_a_diff(qapp, tmp_path):
    win = ec.CompanionApp()
    rubric = tmp_path / "auditor.md"
    rubric.write_text("# Rubric\n\nold rule\n", encoding="utf-8")
    try:
        win.cfg["auditor_md_path"] = str(rubric)
        win.chat_thread = ChatThread(tmp_path)
        win.chat_thread.record("reviewer", "Check every lock for a nested await.")
        win.on_promote_to_rubric()
        body = rubric.read_text(encoding="utf-8")
        assert "Check every lock for a nested await." in body
        assert "old rule" in body
        win._finish_reveals()
        diff = win.answer_pane.toPlainText()
        assert "+Check every lock for a nested await." in diff
        assert "@@" in diff and "auditor.md (before)" in diff
        history = list((win.ws.prompts_dir / "history").glob("auditor-*.md"))
        assert history, "the previous rubric must be kept"
        for item in history:
            item.unlink()
    finally:
        win.deleteLater()


def test_promote_without_a_reply_warns_instead_of_writing(qapp, tmp_path):
    win = ec.CompanionApp()
    rubrics = tmp_path / "rubric.md"
    try:
        win.cfg["auditor_md_path"] = str(rubrics)
        win.chat_thread = ChatThread(tmp_path)
        win.on_promote_to_rubric()
        assert not rubrics.exists()
        win._finish_reveals()
        assert "Nothing to promote" in win.lbl_banner.text()
    finally:
        win.deleteLater()


def test_chat_done_records_the_reply_and_saves_a_transcript(qapp, tmp_path):
    win = ec.CompanionApp()
    try:
        win.chat_thread = ChatThread(tmp_path, transcript_dir=tmp_path / "chats")
        win._on_chat_done({"text": "because.", "error": "", "stop_reason": "end_turn", "duration_s": 1.0, "turns": 1})
        assert [m.role for m in win.chat_thread.messages] == ["reviewer"]
        transcripts = list((tmp_path / "chats").glob("chat-*.md"))
        assert transcripts and "because." in transcripts[0].read_text(encoding="utf-8")
        assert win.chat_worker is None
        assert win.btn_chat_send.isEnabled() is True
    finally:
        win.deleteLater()


def test_chat_error_is_surfaced_in_the_pane_and_the_log(qapp, tmp_path):
    win = ec.CompanionApp()
    try:
        win.chat_thread = ChatThread(tmp_path, transcript_dir=tmp_path / "chats")
        win._on_chat_done({"text": "", "error": "agent not found: gemini", "duration_s": 0.2, "turns": 0})
        assert "agent not found" in win.chat_pane.toPlainText()
        assert "agent not found" in win.console.toPlainText()
    finally:
        win.deleteLater()


def test_stop_button_sets_the_cooperative_stop_flag(qapp):
    win = ec.CompanionApp()
    try:
        assert win._chat_stop is False
        win.on_chat_stop()
        assert win._chat_stop is True
    finally:
        win.deleteLater()


def test_ctrl_enter_sends_a_turn_and_plain_enter_does_not(qapp):
    win = ec.CompanionApp()
    sent: list[int] = []
    try:
        win.on_chat_send = lambda: sent.append(1)
        win.chat_input.setPlainText("why is particles slow?")
        QTest.keyPress(win.chat_input, Qt.Key_Return, Qt.ControlModifier)
        assert sent == [1]
        QTest.keyPress(win.chat_input, Qt.Key_Return, Qt.NoModifier)
        assert sent == [1]  # a bare Return is just a newline in the composer
    finally:
        win.deleteLater()


def test_worker_receives_the_chat_busy_probe(qapp):
    win = ec.CompanionApp()
    try:
        # The gate artifact records concurrency through this callback, so it must exist and be
        # False while nothing is streaming.
        assert win._chat_state_busy() is False
        win._chat_stop = True
        assert win._chat_state_busy() is True
    finally:
        win.deleteLater()


def test_critique_is_blocked_when_no_backend_can_see(qapp, tmp_path):
    win = ec.CompanionApp()
    try:
        win.cfg["capture_dir"] = str(tmp_path / "caps")
        win._grab_game_frame = lambda: b"\x89PNG-frame"
        win.on_capture_frame()
        assert win.chat_frame is not None  # the frame is still archived for your eyes
        session = win._ensure_chat()
        assert session.supports_images is False  # nothing probed yet
        win.btn_chat_critique.setEnabled(True)
        win.on_critique_frame()
        win._finish_reveals()
        assert "Vision unavailable" in win.lbl_banner.text()
        assert win.chat_input.toPlainText() == ""  # nothing was sent
    finally:
        win.deleteLater()


def test_critique_button_follows_the_vision_capability(qapp, tmp_path):
    win = ec.CompanionApp()
    try:
        session = win._ensure_chat()
        session.backend = ec.Backend("stub", ["x"], kind="acp", supports_images=True)
        win.btn_chat_critique.setEnabled(bool(session.supports_images))
        assert win.btn_chat_critique.isEnabled() is True
        session.backend = ec.Backend("shimmed", ["x"], kind="shim", supports_images=False)
        win.btn_chat_critique.setEnabled(bool(session.supports_images))
        assert win.btn_chat_critique.isEnabled() is False
    finally:
        win.deleteLater()


def test_probe_failure_is_reported_in_the_header_and_log(qapp):
    win = ec.CompanionApp()
    try:
        win._on_probe_done("", "no backend answered")
        assert "no backend" in win.lbl_chat_meta.text()
        assert "no backend answered" in win.console.toPlainText()
        win._on_probe_done("vibe (shim)", "")
        assert "vibe" in win.lbl_chat_meta.text()
        assert win.btn_chat_critique.isEnabled() is False
    finally:
        win.deleteLater()


def test_probe_success_is_remembered_to_config(qapp, tmp_path, monkeypatch):
    win = ec.CompanionApp()
    try:
        saved: list[int] = []
        win.save_config = lambda: saved.append(1)
        win.cfg["chat_backend_name"] = "antigravity"
        win._on_probe_done("antigravity (acp +vision)", "")
        assert saved == [1]  # persisted so the next launch skips the probe
        assert win._backend_persisted is True
        saved.clear()
        # A failed probe must not overwrite the remembered winner.
        win._on_probe_done("", "nothing answered")
        assert saved == []
    finally:
        win.deleteLater()


def test_memory_tab_lists_a_transcript_and_resumes_it(qapp):
    win = ec.CompanionApp()
    try:
        chats = win.ws.chats_dir
        chats.mkdir(parents=True, exist_ok=True)
        path = chats / "chat-20261209-101010.md"
        path.write_text(
            chr(10).join(
                [
                    "# Companion chat 20261209-101010",
                    "",
                    "## you 10:10:10",
                    "",
                    "why is the loop slow?",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        win.refresh_memory()
        assert win.memory_list.count() == 1
        assert "why is the loop slow?" in win.memory_list.item(0).text()
        win.memory_list.setCurrentRow(0)
        assert "why is the loop slow?" in win.memory_preview.toPlainText()

        win.on_memory_resume()
        assert win.chat_attachments == [path]
        assert win.right_tabs.currentIndex() == 2
        assert path.name in win.chat_input.toPlainText()
        assert "resumed:" in win.lbl_chat_estimate.text()
    finally:
        win.deleteLater()


def test_memory_tab_reports_an_empty_history(qapp):
    win = ec.CompanionApp()
    try:
        win.refresh_memory()
        assert win.memory_list.count() == 0
        assert "No transcript yet" in win.memory_preview.toPlainText()
        assert "Nothing recorded yet" in win.memory_ledger.toPlainText()
    finally:
        win.deleteLater()


def test_digest_checkbox_is_persisted(qapp):
    win = ec.CompanionApp()
    try:
        win.chk_chat_digest.setChecked(False)
        saved = json.loads(win.ws.config_file.read_text(encoding="utf-8"))
        assert saved["chat_history_digest"] is False
    finally:
        win.deleteLater()


def test_digest_reaches_the_prompt_only_when_enabled(qapp):
    win = ec.CompanionApp()
    try:
        append_point(
            history_path(win.ws.root),
            GatePoint(profile=win.active_profile_id or "", p50_ms=9.5, passed=True, arm="a1"),
        )
        ledger = win._history_digest()
        assert "GATE" in ledger
        session = win._ensure_chat()
        prompt = session.plan("q", [], history_md=ledger).prompt
        assert "=== HISTORY (HAL-side, trusted) ===" in prompt
        win.chk_chat_digest.setChecked(False)
        assert win._digest_enabled() is False
    finally:
        win.deleteLater()


def test_three_step_streams_into_one_card_per_critic(qapp):
    win = ec.CompanionApp()
    try:
        win.chat_pane.begin_named_stream("rubric", "AUDITOR RUBRIC")
        win.chat_pane.begin_named_stream("contract", "BUILDER CONTRACT")
        win._on_three_step_chunk("rubric", "leak in Update")
        win._on_three_step_chunk("contract", "fine")
        assert win.chat_pane.named_text("rubric") == "leak in Update"
        assert win.chat_pane.named_text("contract") == "fine"
        labels = [card._role for card in win.chat_pane.cards()]
        assert "critic · AUDITOR RUBRIC" in labels
    finally:
        win.deleteLater()


def test_three_step_done_records_the_merge_and_saves_a_transcript(qapp):
    win = ec.CompanionApp()
    try:
        win._ensure_chat()
        win._on_three_step_done(
            {
                "text": "# merged extra",
                "error": "",
                "critics": [{"label": "AUDITOR RUBRIC", "verdict": "blocking"}],
            }
        )
        assert win.chat_thread.messages[-1].role == "reviewer"
        assert list(win.ws.chats_dir.glob("chat-*.md"))
        assert win.btn_chat_three.isEnabled() is True
        assert win.three_step_worker is None
    finally:
        win.deleteLater()


def test_chat_done_records_the_answer_and_saves_a_transcript(qapp):
    win = ec.CompanionApp()
    try:
        win._ensure_chat()
        win.chat_pane.begin_stream("reviewer")
        win._on_chat_done(
            {
                "text": "the answer",
                "error": "",
                "stop_reason": "end_turn",
                "duration_s": 1.0,
                "turns": 2,
            }
        )
        assert win.chat_thread.messages[-1].text == "the answer"
        assert list(win.ws.chats_dir.glob("chat-*.md"))
        assert win.btn_chat_send.isEnabled() is True
    finally:
        win.deleteLater()


def test_three_step_refuses_when_a_spec_is_incomplete(qapp, tmp_path):
    win = ec.CompanionApp()
    try:
        bad = tmp_path / "bad_rubric.md"
        bad.write_text("be constructive and pleasant", encoding="utf-8")
        good = tmp_path / "good.md"
        good.write_text(chr(10).join(["NEVER praise", "CLEAN", "---FINDING---", "SEVERITY: HIGH", "LOCATION: a:L1", "VERBATIM: x"]), encoding="utf-8")
        invariants = tmp_path / "inv.md"
        invariants.write_text("p99 spread 25.3 ms", encoding="utf-8")
        win.cfg["auditor_md_path"] = str(bad)
        win.cfg["builder_md_path"] = str(good)
        win.cfg["invariants_md_path"] = str(invariants)
        win.chat_input.setPlainText("is this clean?")
        win.on_chat_three_step()
        assert win.three_step_worker is None
        assert "3-step review blocked" in win.console.toPlainText()
        win._finish_reveals()  # the banner types itself in
        assert "THE_THREE_SPECS" in win.lbl_banner.text()
    finally:
        win.deleteLater()
