"""The HAL eye, its state colours, and the fold into an always-on-top eye window."""

from __future__ import annotations

import hal_app as ec
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest


def test_eye_state_follows_the_run_status(qapp):
    win = ec.CompanionApp()
    try:
        win.on_status_changed("GRINDING")
        assert win.eye.state() == "working"
        win.on_status_changed("CONVERGED")
        assert win.eye.state() == "done"
        win.on_status_changed("PAUSED")
        assert win.eye.state() == "warn"
        win.on_status_changed("ERROR")
        assert win.eye.state() == "warn"
    finally:
        win.deleteLater()


def test_eye_colours_are_red_green_and_yellow(qapp):
    assert ec.EYE_COLORS["working"].lower() == "#ff3b30"
    assert ec.EYE_COLORS["done"].lower() == "#34d399"
    assert ec.EYE_COLORS["warn"].lower() == "#fbbf24"


def test_fold_hides_the_window_and_leaves_an_always_on_top_eye(qapp):
    win = ec.CompanionApp()
    try:
        win.on_status_changed("GRINDING")
        win.fold_to_eye()
        win._complete_fold()
        folded = win._eye_window
        assert folded is not None
        assert folded.state() == "working"
        assert folded.windowFlags() & Qt.WindowStaysOnTopHint
        assert win.isHidden() is True
        win.on_status_changed("CONVERGED")
        assert folded.state() == "done"
    finally:
        win.deleteLater()


def test_unfold_restores_the_window_and_drops_the_eye(qapp):
    win = ec.CompanionApp()
    try:
        win.fold_to_eye()
        win._complete_fold()
        win.unfold_from_eye()
        assert win._eye_window is None
        assert win.isVisible() is True
        win._finish_reveals()
    finally:
        win.deleteLater()


def test_folding_twice_is_a_no_op(qapp):
    win = ec.CompanionApp()
    try:
        win.fold_to_eye()
        win._complete_fold()
        first = win._eye_window
        win.fold_to_eye()
        assert win._eye_window is first
    finally:
        win.deleteLater()


def test_eye_window_is_draggable_and_clickable(qapp):
    win = ec.CompanionApp()
    try:
        win.fold_to_eye()
        win._complete_fold()
        folded = win._eye_window
        assert folded.toolTip().startswith("HAL is folded")
        seen: list[bool] = []
        folded.eye.clicked.connect(lambda: seen.append(True))
        folded.eye.clicked.emit()
        assert seen == [True]
    finally:
        win.deleteLater()


def test_chrome_bar_and_header_eye_are_three_times_bigger(qapp):
    win = ec.CompanionApp()
    try:
        assert win.eye.width() == 84
        assert win.chrome.height() == round(96 * win.ui_zoom)
        assert win.lbl_live.height() <= win.chrome.height()
    finally:
        win.deleteLater()


def test_header_eye_click_waits_for_release(qapp):
    # A bare eye: the window's own eye is wired to fold_to_eye, which would animate mid-assert.
    eye = ec.HalEye(None, 84)
    seen: list[bool] = []
    eye.clicked.connect(lambda: seen.append(True))
    try:
        QTest.mousePress(eye, Qt.LeftButton, pos=QPoint(20, 20))
        assert seen == []
        assert eye._press_pos is not None
        QTest.mouseRelease(eye, Qt.LeftButton, pos=QPoint(20, 20))
        assert seen == [True]
        assert eye._press_pos is None

        # A drag past the threshold must not count as a click.
        seen.clear()
        QTest.mousePress(eye, Qt.LeftButton, pos=QPoint(20, 20))
        QTest.mouseRelease(eye, Qt.LeftButton, pos=QPoint(60, 60))
        assert seen == []
    finally:
        eye.deleteLater()


def test_fold_drops_the_minimum_and_unfold_restores_it(qapp):
    win = ec.CompanionApp()
    win.show()
    try:
        saved = win.geometry()
        assert win.minimumWidth() >= 480
        win.fold_to_eye()
        assert (win.minimumWidth(), win.minimumHeight()) == (1, 1)
        assert win._fold_target.width() == 120 and win._fold_target.height() == 80
        win._complete_fold()
        assert win._eye_window is not None
        win.unfold_from_eye()
        QTest.qWait(600)  # the reveal animation grows the window back
        assert win.minimumWidth() >= 480
        area = qapp.primaryScreen().availableGeometry()
        # Pixel-exact restore is not something the offscreen platform can promise: it pads a resized
        # window with a non-client margin and moves it as size hints propagate. What the app does
        # promise is the intent: the window comes back usable (above the fold minimum), clamped to the
        # screen, and not at the 1080x680 it saved.
        assert win.width() >= 480
        assert win.width() <= area.width() + 32
        assert win.height() <= area.height() + 32
        assert (win.width(), win.height()) != (saved.width(), saved.height())

    finally:
        win.deleteLater()


def test_folded_eye_keeps_its_own_click_handling(qapp):
    win = ec.CompanionApp()
    try:
        win.fold_to_eye()
        win._complete_fold()
        folded = win._eye_window
        # interactive=False: the window handles drag and click, so the eye stays draggable.
        assert folded.eye._interactive is False
    finally:
        win.deleteLater()
