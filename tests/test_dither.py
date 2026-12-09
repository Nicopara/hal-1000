"""Star-granular dither dissolve: cells, thresholds, render, and the whimsy/benchmark gate."""

from __future__ import annotations

import hal_app as ec


def _win(qapp):
    return ec.CompanionApp()


def test_cells_cover_the_widget_with_unique_thresholds(qapp):
    win = _win(qapp)
    try:
        overlay = ec.DitherOverlay(win, mode="in")
        overlay.resize(320, 240)
        cells = overlay.cells()
        assert len(cells) == (320 // ec.DITHER_CELL) * (240 // ec.DITHER_CELL)
        thresholds = [threshold for _rect, threshold in cells]
        assert all(0.0 <= value <= 0.82 for value in thresholds)
        assert len(set(thresholds)) > len(thresholds) // 2
    finally:
        win.close()


def test_cell_local_progress_is_monotonic(qapp):
    win = _win(qapp)
    try:
        overlay = ec.DitherOverlay(win, mode="in")
        overlay.resize(320, 240)
        threshold = overlay.cells()[0][1]
        overlay.progress = 0.0
        start = overlay._local(threshold)
        overlay.progress = 0.5
        middle = overlay._local(threshold)
        overlay.progress = 1.0
        end = overlay._local(threshold)
        assert start <= middle <= end
        assert end == 1.0
    finally:
        win.close()


def test_painting_mid_dissolve_does_not_raise(qapp):
    win = _win(qapp)
    try:
        overlay = ec.DitherOverlay(win, mode="in", accent="#fbbf24")
        overlay.resize(240, 160)
        overlay.progress = 0.5
        pixmap = overlay.grab()
        assert not pixmap.isNull()
        assert pixmap.width() == 240
    finally:
        win.close()


def test_dissolve_skipped_when_disabled_benchmarking_or_no_whimsy(qapp):
    win = _win(qapp)
    try:
        win.cfg["dither_open_close"] = False
        assert win._dither_on() is False
        win.cfg["dither_open_close"] = True
        win._benchmark_active = True
        assert win._dither_on() is False
        win._benchmark_active = False
        win.whimsy_level = "off"
        assert win._dither_on() is False
        win.whimsy_level = "full"
        assert win._dither_on() is True
    finally:
        win.close()


def test_open_overlay_is_built_once(qapp):
    win = _win(qapp)
    try:
        win.cfg["dither_open_close"] = True
        win.whimsy_level = "full"
        win.play_dither_in()
        first = win._dither
        assert isinstance(first, ec.DitherOverlay)
        assert first.mode == "in"
        win.play_dither_in()
        assert win._dither is first
        assert win._dither_in_played is True
    finally:
        win.close()
