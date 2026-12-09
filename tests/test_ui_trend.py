"""Gate trend chart: reads this window's book, filters by profile, and actually paints."""

from __future__ import annotations

import hal_app as ec
from hal.history import GatePoint, append_point, history_path


def _win(qapp):
    return ec.CompanionApp()


def test_trend_chart_starts_empty(qapp):
    win = _win(qapp)
    try:
        assert win.trend_chart.points == []
    finally:
        win.close()


def test_trend_chart_reads_this_windows_book(qapp):
    win = _win(qapp)
    try:
        append_point(
            history_path(win.ws.root),
            GatePoint(arm="task1_r1", p50_ms=4.6, p99_ms=12.0, passed=True),
        )
        win.refresh_trend()
        assert [row["arm"] for row in win.trend_chart.points] == ["task1_r1"]
    finally:
        win.close()


def test_trend_chart_drops_other_profiles(qapp):
    win = _win(qapp)
    try:
        path = history_path(win.ws.root)
        append_point(path, GatePoint(profile="someone-else", arm="a1", p50_ms=4.0))
        append_point(path, GatePoint(arm="a2", p50_ms=5.0))
        win.refresh_trend()
        assert [row["arm"] for row in win.trend_chart.points] == ["a2"]
    finally:
        win.close()


def test_trend_chart_paints_with_and_without_points(qapp):
    win = _win(qapp)
    try:
        win.trend_chart.set_points([])
        assert not win.trend_chart.grab().isNull()
        win.trend_chart.set_points(
            [
                {"arm": "a1", "p50_ms": 5.0, "p99_ms": 12.0, "passed": True},
                {"arm": "a2", "p50_ms": 4.5, "p99_ms": 11.0, "passed": False},
                {"arm": "a3", "p50_ms": None, "p99_ms": None, "passed": False},
            ]
        )
        assert len(win.trend_chart.points) == 2
        assert not win.trend_chart.grab().isNull()
    finally:
        win.close()
