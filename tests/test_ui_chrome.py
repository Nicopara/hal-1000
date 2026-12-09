"""Window chrome: frameless, draggable header, window buttons, activity dots, resize grips."""

from __future__ import annotations

from PySide6.QtCore import Qt

import hal_app as ec


def _win(qapp):
    return ec.CompanionApp()


def test_main_window_is_frameless(qapp):
    win = _win(qapp)
    try:
        assert bool(win.windowFlags() & Qt.FramelessWindowHint)
        assert win.windowTitle().startswith("HAL-1000")
    finally:
        win.close()


def test_header_is_the_chrome_with_window_buttons(qapp):
    win = _win(qapp)
    try:
        assert isinstance(win.chrome, ec.ChromeBar)
        assert win.btn_min.text() == "\u2013"
        assert win.btn_max.text() == "\u25a1"
        assert win.btn_close.text() == "\u2715"
        assert win.btn_more.text() == "\u22ef"
        assert win.btn_fold.isVisibleTo(win)
    finally:
        win.close()


def test_close_button_hides_to_tray_instead_of_quitting(qapp):
    win = _win(qapp)
    try:
        win.show()
        win.btn_close.click()
        if win.tray is not None:
            assert win.isVisible() is False
        assert win._quitting is False
    finally:
        win._quitting = True
        win.close()


def test_activity_dots_follow_the_status(qapp):
    win = _win(qapp)
    try:
        assert win.dots.state() == "idle"
        win.on_status_changed("GRINDING")
        assert win.dots.state() == "working"
        win.on_status_changed("REFUSED")
        assert win.dots.state() == "error"
        win.on_status_changed("STOPPED")
        assert win.dots.state() == "warn"
        win.on_status_changed("CONVERGED")
        assert win.dots.state() == "done"
        win.on_status_changed("IDLE")
        assert win.dots.state() == "idle"
    finally:
        win._quitting = True
        win.close()


def test_dots_unknown_status_is_idle(qapp):
    win = _win(qapp)
    try:
        win.on_status_changed("SOMETHING NEW")
        assert win.dots.state() == "idle"
    finally:
        win._quitting = True
        win.close()


def test_maximize_toggle_switches_state(qapp):
    win = _win(qapp)
    try:
        win.show()
        win.toggle_maximized()
        assert win.isMaximized() is True
        win.toggle_maximized()
        assert win.isMaximized() is False
    finally:
        win._quitting = True
        win.close()


def test_resize_grips_exist_and_hug_the_edges(qapp):
    win = _win(qapp)
    try:
        win.show()
        assert len(win._grips) == 7
        left = win._grips[0].geometry()
        assert left.x() == 0 and left.width() == 5
        bottom = win._grips[2].geometry()
        assert bottom.y() + bottom.height() == win.height()
    finally:
        win._quitting = True
        win.close()


def test_overflow_menu_carries_the_secondary_actions(qapp):
    win = _win(qapp)
    try:
        titles = [action.text() for action in win._overflow_menu.actions() if action.text()]
        assert "Send to another window" in titles
        assert "Hide Console" in titles
        assert any("Quit" in title for title in titles)
        assert not win.btn_split.isVisibleTo(win)
    finally:
        win._quitting = True
        win.close()


def test_corner_rounding_is_a_no_op_off_windows(qapp, monkeypatch):
    win = _win(qapp)
    try:
        monkeypatch.setattr(ec.os, "name", "posix")
        assert ec.round_window_corners(win) is False
    finally:
        win._quitting = True
        win.close()
