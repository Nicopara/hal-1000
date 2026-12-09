from datetime import datetime, timedelta

from hal.telemetry import (
    format_age,
    gate_cadence,
    is_adversary,
    parse_stamp,
    phase_color,
    phase_split,
    role_breakdown,
    spend_rate,
    split_live,
)


def test_split_live_buckets_roles_and_sums_the_total():
    summary = split_live(
        {"refuter": 1, "builder": 1, "auditor": 2},
        {"chat": 1, "critic-rubric": 1},
    )
    assert summary["total"] == 6
    assert summary["adversaries"] == 4  # refuter + auditor x2 + critic
    assert summary["authors"] == 2  # builder + chat-as-author
    assert summary["roles"]["critic-rubric"] == 1


def test_split_live_ignores_zero_and_garbage():
    summary = split_live({"refuter": 0, "builder": "nonsense", "auditor": 1})
    assert summary["total"] == 1
    assert summary["adversaries"] == 1


def test_split_live_with_no_activity_is_all_zeros():
    summary = split_live(None)
    assert summary == {"total": 0, "adversaries": 0, "authors": 0, "roles": {}}


def test_is_adversary_covers_every_defect_finding_role():
    for role in ("auditor", "refuter", "critic-rubric", "audit", "probe"):
        assert is_adversary(role) is True
    for role in ("builder", "chat", "gate"):
        assert is_adversary(role) is False


def test_role_breakdown_is_readable_and_empty_safe():
    assert role_breakdown({}) == "nothing running"
    assert role_breakdown({"refuter": 1, "builder": 2}) == "1 refuter · 2 builder"


def test_format_age_switches_units():
    assert format_age(None) == "never"
    assert format_age(12) == "12s ago"
    assert format_age(600) == "10m ago"
    assert format_age(7200) == "2.0h ago"
    assert format_age(200000) == "2.3d ago"


def test_parse_stamp_accepts_the_gate_history_format():
    assert parse_stamp("2026-12-09T15:58:46") == datetime(2026, 12, 9, 15, 58, 46)
    assert parse_stamp("") is None
    assert parse_stamp("not a date") is None


def test_gate_cadence_counts_the_recent_window_and_ages_the_newest():
    now = datetime(2026, 12, 9, 16, 0, 0)
    points = [
        {"timestamp": "2026-12-09T15:00:00"},
        {"timestamp": "2026-12-09T15:30:00"},
        {"timestamp": "2026-12-09T12:00:00"},
    ]
    cadence = gate_cadence(points, window_seconds=3600, now=now)
    assert cadence["per_hour"] == 2.0
    assert cadence["last_age_s"] == 1800
    assert cadence["last_stamp"] == "2026-12-09T15:30:00"


def test_gate_cadence_without_points_says_never():
    cadence = gate_cadence([], now=datetime(2026, 12, 9, 16, 0, 0))
    assert cadence == {"per_hour": 0.0, "last_age_s": None, "last_stamp": ""}


def test_phase_split_drops_zeros_and_sorts_by_time():
    rows = phase_split({"refuter": 12.0, "gate": 3.0, "audit": 0, "builder": 5.5})
    assert rows == [("refuter", 12.0), ("builder", 5.5), ("gate", 3.0)]


def test_phase_split_tolerates_junk_values():
    assert phase_split({"gate": "nope", "builder": 2}) == [("builder", 2.0)]


def test_phase_color_has_a_fixed_map_and_a_fallback():
    assert phase_color("refuter") == "#f472b6"
    assert phase_color("mystery", 0) == phase_color("mystery", 0)
    assert phase_color("mystery", 0) != phase_color("mystery", 1)


def test_spend_rate_needs_a_delta_and_a_window():
    assert spend_rate(1.0, None, 10) is None
    assert spend_rate(1.0, 1.0, 0) is None
    assert spend_rate(1.0, 2.0, 10) is None  # a reset, not a negative rate
    assert spend_rate(1.1, 1.0, 36) == 10.0
