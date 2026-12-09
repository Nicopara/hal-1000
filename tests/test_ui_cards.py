"""Chat message cards, the ad-astra theme and tab motion."""

from __future__ import annotations

import json

import hal_app as ec
from hal.history import GatePoint, append_point, history_path
from hal.theme import OVERLAY_STYLE, RAIN_MODE, theme_names, tokens_for
from PySide6.QtCore import QAbstractAnimation, Qt


def test_transcript_holds_cards_and_plain_text(qapp):
    win = ec.CompanionApp()
    try:
        win.chat_pane.add_message("you", "why is it slow?")
        win.chat_pane.add_message("reviewer", "because of the per-tick loop")
        assert len(win.chat_pane.cards()) == 2
        assert "per-tick loop" in win.chat_pane.plain_text()
        assert win.chat_pane.isReadOnly() is True
    finally:
        win.deleteLater()


def test_streaming_appends_to_one_reviewer_card(qapp):
    win = ec.CompanionApp()
    try:
        win.chat_pane.begin_stream("reviewer")
        win._chat_append("first ")
        win._chat_append("second")
        cards = win.chat_pane.cards()
        assert len(cards) == 1
        assert cards[0].text() == "first second"
    finally:
        win.deleteLater()


def test_only_reviewer_cards_carry_actions(qapp):
    win = ec.CompanionApp()
    try:
        reviewer = win.chat_pane.add_message("reviewer", "answer")
        labels = [b.text() for b in reviewer.findChildren(ec.WhimsyButton)]
        assert "Send to 3-step review" in labels
        assert "Promote into..." in labels

        mine = win.chat_pane.add_message("you", "question")
        assert mine.findChildren(ec.WhimsyButton) == []
    finally:
        win.deleteLater()


def test_card_to_queue_turns_a_labelled_answer_into_a_task(qapp):
    win = ec.CompanionApp()
    try:
        win.on_card_to_queue("SEVERITY: HIGH\nTITLE: Cache the step list\nFIX: Hoist it.")
        assert [task["title"] for task in win.tasks] == ["Cache the step list"]
        assert win.tasks[0]["source"] == "chat card"
    finally:
        win.deleteLater()


def test_card_promote_forwards_that_card_text(qapp, monkeypatch):
    win = ec.CompanionApp()
    seen: list[str] = []
    try:
        monkeypatch.setattr(win, "on_promote_to_rubric", lambda payload="": seen.append(payload))
        win.on_card_promote("use this rule")
        assert seen == ["use this rule"]
    finally:
        win.deleteLater()


def test_clear_context_empties_the_transcript(qapp):
    win = ec.CompanionApp()
    try:
        win.chat_pane.add_message("you", "hello")
        win.on_chat_clear_context()
        assert win.chat_pane.cards() == []
    finally:
        win.deleteLater()


def test_adastra_theme_exists_with_sparkles():
    assert "adastra" in theme_names()
    tokens = tokens_for("adastra")
    assert tokens["accent"] == "#ffd479"
    assert OVERLAY_STYLE["adastra"] == "sparkles"
    assert RAIN_MODE["adastra"] == "background"


def test_sparkles_paint_without_errors(qapp):
    win = ec.CompanionApp()
    try:
        win.apply_theme("adastra", persist=False)
        assert win.rain_bg.style() == "sparkles"
        assert win.rain_bg.is_active() is True
        win.rain_bg.resize(320, 200)
        win.rain_bg._tick()
        win.rain_bg.repaint()
    finally:
        win.deleteLater()


def test_overlay_intensity_rises_while_a_run_is_active(qapp):
    win = ec.CompanionApp()
    try:
        win.apply_theme("adastra", persist=False)
        win._apply_rain()
        calm = win.rain_bg._intensity
        monkey = type("W", (), {"isRunning": lambda self: True, "engine": type("E", (), {"profile": {}})()})()
        win.worker = monkey
        win._apply_rain()
        assert win.rain_bg._intensity > calm
        win.worker = None
    finally:
        win.deleteLater()


def test_tab_motion_adds_an_opacity_effect(qapp):
    win = ec.CompanionApp()
    try:
        win.whimsy_level = "full"
        win.tabs.setCurrentIndex(1)
        page = win.tabs.currentWidget()
        assert page.graphicsEffect() is not None
    finally:
        win.deleteLater()


def test_tab_motion_is_skipped_at_whimsy_off(qapp):
    win = ec.CompanionApp()
    try:
        win.whimsy_level = "off"
        win.tabs.setCurrentIndex(2)
        page = win.tabs.currentWidget()
        assert page.graphicsEffect() is None
    finally:
        win.deleteLater()


def test_accent_bar_is_still_while_idle(qapp):
    win = ec.CompanionApp()
    try:
        win.accent_bar.set_state("IDLE", True)
        assert win.accent_bar.mode() == "idle"
        assert win.accent_bar._anim.state() != QAbstractAnimation.Running
    finally:
        win.deleteLater()


def test_accent_bar_has_five_colours_and_speeds(qapp):
    win = ec.CompanionApp()
    try:
        win.accent_bar.set_state("GRINDING", True)
        assert win.accent_bar.mode() == "busy"
        assert win.accent_bar._anim.state() == QAbstractAnimation.Running
        win.accent_bar.set_state("DONE", True)
        assert win.accent_bar.mode() == "done"
        assert win.accent_bar._colour().name() == "#34d399"
        assert win.accent_bar._anim.state() != QAbstractAnimation.Running
        win.accent_bar.set_state("PAUSED", True)
        assert win.accent_bar.mode() == "warn"
        assert win.accent_bar._colour().name() == "#fbbf24"
        win.accent_bar.set_state("ERROR", True)
        assert win.accent_bar.mode() == "error"
        assert win.accent_bar._colour().name() == "#ef4444"
        assert win.accent_bar._anim.duration() == 900
    finally:
        win.deleteLater()


def test_rain_gets_denser_and_faster_while_busy(qapp):
    rain = ec.RainWidget(None)
    try:
        rain.resize(800, 600)
        rain.set_intensity(0.4)
        rain._ensure_sparkles()
        calm = len(rain._sparkles)
        assert rain._interval_for(0.4) == ec.RainWidget.INTERVAL_CALM

        rain.set_intensity(0.9)
        rain._ensure_sparkles()
        busy = len(rain._sparkles)
        assert busy > calm
        assert rain._interval_for(0.9) == ec.RainWidget.INTERVAL_BUSY
        assert busy <= 200  # the cap still holds
    finally:
        rain.deleteLater()


def test_header_chip_and_cards_report_live_agents(qapp):
    win = ec.CompanionApp()

    class FakeEngine:
        live = {"refuter": 1}
        timings = {"gate": 2.0, "builder": 0.0}
        metrics = {"refusals": 3, "spend_usd": 0.4}

        def live_snapshot(self):
            return dict(self.live)

    class FakeWorker:
        engine = FakeEngine()

        def isRunning(self):
            return True

    try:
        win.worker = FakeWorker()
        win._telemetry_tick()
        assert win.lbl_live.text() == "1 live · 1 adv"
        assert win.card_live.lbl_val.text() == "1"
        assert "1 adversary" in win.card_live.lbl_sub.text()
        assert "refusal" in win.card_queue.lbl_sub.text()
        assert win.card_cadence.lbl_sub.text().startswith("last gate ")
        assert win.phase_bar._rows == [("gate", 2.0)]
        assert win.card_spend_rate.lbl_sub.text() == "total $0.40"
    finally:
        win.worker = None
        win.deleteLater()


def test_gate_cadence_card_reads_the_trend_book(qapp):
    win = ec.CompanionApp()
    try:
        append_point(
            history_path(win.ws.root),
            GatePoint(profile="game", arm="a1", p50_ms=10.0, passed=True),
        )
        win._history_cache = (None, [])
        win._telemetry_tick()
        assert win.card_cadence.lbl_val.text() in ("1.0/h", "0.0/h")
        assert win.card_cadence.lbl_sub.text().startswith("last gate ")
    finally:
        win.deleteLater()


def test_zoom_scales_the_stylesheet_font_and_fixed_chrome(qapp):
    win = ec.CompanionApp()
    try:
        assert win.ui_zoom == 1.0
        win.apply_zoom(1.3)
        assert win.ui_zoom == 1.3
        assert win.chrome.height() == round(96 * 1.3)  # 96 px header holds the 84 px eye
        assert win.chat_input.height() == round(62 * 1.3)
        assert win.btn_close.width() == round(40 * 1.3)
        assert "font-size: 19.5px" in qapp.styleSheet()  # 15px scaled by 1.3
    finally:
        win.deleteLater()


def test_zoom_clamps_to_a_usable_range(qapp):
    win = ec.CompanionApp()
    try:
        win.apply_zoom(9)
        assert win.ui_zoom == ec.ZOOM_MAX
        win.apply_zoom(0.05)
        assert win.ui_zoom == ec.ZOOM_MIN
        win.apply_zoom("nonsense")
        assert ec.ZOOM_MIN <= win.ui_zoom <= ec.ZOOM_MAX
    finally:
        win.deleteLater()


def test_zoom_persists_and_shortcut_helpers_step_it(qapp):
    win = ec.CompanionApp()
    try:
        assert len(win._zoom_shortcuts) == 4
        win.on_zoom_in()
        assert win.ui_zoom == round(1.0 + ec.ZOOM_STEP, 2)
        saved = json.loads(win.ws.config_file.read_text(encoding="utf-8"))
        assert saved["ui_zoom"] == win.ui_zoom
        win.on_zoom_reset()
        assert win.ui_zoom == 1.0
        win.on_zoom_out()
        assert win.ui_zoom == round(1.0 - ec.ZOOM_STEP, 2)
    finally:
        win.deleteLater()


def test_ctrl_wheel_zooms_and_plain_wheel_falls_through(qapp):
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent

    win = ec.CompanionApp()

    def wheel(modifiers, delta=120):
        return QWheelEvent(
            QPointF(10, 10),
            QPointF(10, 10),
            QPoint(0, 0),
            QPoint(0, delta),
            Qt.NoButton,
            modifiers,
            Qt.NoScrollPhase,
            False,
        )

    try:
        before = win.ui_zoom
        assert win.eventFilter(win, wheel(Qt.ControlModifier)) is True
        assert win.ui_zoom > before
        plain = wheel(Qt.NoModifier)
        assert win.eventFilter(win, plain) is not True
        assert win.ui_zoom == round(before + ec.ZOOM_STEP, 2)

        # The app-wide filter resolves the window from the widget and zooms the same way.
        shared = ec.ZoomWheelFilter.install()
        assert shared is ec.ZoomWheelFilter.instance()
        before = win.ui_zoom
        assert shared.eventFilter(win, wheel(Qt.ControlModifier)) is True
        assert win.ui_zoom == round(before + ec.ZOOM_STEP, 2)
    finally:
        win.deleteLater()
