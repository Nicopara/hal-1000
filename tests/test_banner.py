"""Header banner: it must leave on its own, pause on hover, stay on errors, and count overflows."""

from __future__ import annotations

from PySide6.QtTest import QTest

import hal_app as ec


def _win(qapp):
    return ec.CompanionApp()


def test_info_banner_clears_itself(qapp, monkeypatch):
    monkeypatch.setattr(ec, "BANNER_INFO_MS", 40)
    win = _win(qapp)
    try:
        win._show_banner("saved")
        win._finish_reveals()
        assert win.lbl_banner.isHidden() is False
        assert win.lbl_banner.text() == "saved"
        QTest.qWait(120)
        assert win.lbl_banner.isHidden() is True
        assert win.lbl_banner.text() == ""
    finally:
        win.close()


def test_errors_stay_until_clicked(qapp, monkeypatch):
    monkeypatch.setattr(ec, "BANNER_INFO_MS", 20)
    win = _win(qapp)
    try:
        win._show_banner("3-step review failed", severity="error")
        win._finish_reveals()
        QTest.qWait(120)
        assert win.lbl_banner.isHidden() is False
        win.lbl_banner.clicked.emit()
        assert win.lbl_banner.isHidden() is True
    finally:
        win.close()


def test_warning_uses_its_own_duration(qapp):
    win = _win(qapp)
    try:
        win._show_banner("careful", severity="warn")
        assert win._banner_duration() == ec.BANNER_WARN_MS
        win._show_banner("plain")
        assert win._banner_duration() == ec.BANNER_INFO_MS
    finally:
        win.close()


def test_hover_pauses_the_countdown(qapp, monkeypatch):
    monkeypatch.setattr(ec, "BANNER_INFO_MS", 40)
    win = _win(qapp)
    try:
        win._show_banner("hold me")
        win.lbl_banner.hovered.emit(True)
        QTest.qWait(120)
        assert win.lbl_banner.isHidden() is False
        win.lbl_banner.hovered.emit(False)
        QTest.qWait(120)
        assert win.lbl_banner.isHidden() is True
    finally:
        win.close()


def test_second_message_shows_an_overflow_badge(qapp):
    win = _win(qapp)
    try:
        win._show_banner("first")
        win._show_banner("second")
        assert win.lbl_banner_more.text() == "+1"
        assert win.lbl_banner_more.isHidden() is False
        win._show_banner("third")
        assert win.lbl_banner_more.text() == "+2"
        win._clear_banner()
        assert win.lbl_banner_more.isHidden() is True
    finally:
        win.close()


def test_overflow_badge_opens_the_console(qapp):
    win = _win(qapp)
    try:
        win._show_banner("one")
        win._show_banner("two")
        win.right_tabs.setCurrentWidget(win.answer_pane.parentWidget())
        win.lbl_banner_more.clicked.emit()
        assert win.right_tabs.currentWidget() is win.console_panel
    finally:
        win.close()
