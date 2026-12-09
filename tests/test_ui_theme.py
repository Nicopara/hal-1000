import json
from pathlib import Path

import hal_app as ec
from hal.theme import build_stylesheet, rain_mode


def test_theme_switching_is_live_and_drives_rain(qapp):
    win = ec.CompanionApp()
    app = qapp
    try:
        for name in ("aero", "matrix", "hybrid"):
            win.apply_theme(name, persist=False)
            assert app.styleSheet() == build_stylesheet(name)
            assert win.theme_name == name
            background = win.rain_bg.is_active()
            console = win.rain_console.is_active()
            assert background == (rain_mode(name) == "background")
            assert console == (rain_mode(name) == "console")
    finally:
        win.deleteLater()


def test_overlay_stays_alive_while_agents_run_but_stops_for_the_benchmark(qapp):
    win = ec.CompanionApp()
    try:
        win.apply_theme("matrix", persist=False)
        assert win.rain_bg.is_active() is True
        win.on_status_changed("GRINDING")
        assert win.rain_bg.is_active() is True  # activity-reactive now, not idle-only
        win._benchmark_active = True
        win._apply_rain()
        assert win.rain_bg.is_active() is False  # the measured window stays quiet
        win._benchmark_active = False
        win._apply_rain()
        assert win.rain_bg.is_active() is True
    finally:
        win.deleteLater()


def test_rain_can_be_disabled(qapp):
    win = ec.CompanionApp()
    try:
        win.cfg["rain_enabled"] = False
        win.apply_theme("matrix", persist=False)
        assert win.rain_bg.is_active() is False
    finally:
        win.cfg["rain_enabled"] = True
        win.deleteLater()


def test_agent_answer_goes_to_its_own_pane(qapp):
    win = ec.CompanionApp()
    try:
        win.answer_pane.clear()
        win.console.clear()
        win.append_log("answer", "streamed chunk")
        assert "streamed chunk" in win.answer_pane.toPlainText()
        assert "streamed chunk" not in win.console.toPlainText()
    finally:
        win.deleteLater()


def test_new_cards_render_telemetry(qapp):
    win = ec.CompanionApp()
    try:
        win.on_telemetry(
            {
                "bugs_found": 1,
                "bugs_fixed": 0,
                "round": "2 / 5",
                "model_tier": "FAST",
                "comments_stripped": 12,
                "blocks": 0,
                "baseline_ms": 4.7,
                "latest_ms": 4.4,
                "cache_hits": 7,
                "coverage": "40/57",
                "cost_usd": 0.42,
            }
        )
        assert "$0.42" in win.card_cost.lbl_val.text()
        assert win.card_cache.lbl_val.text() == "7"
        assert win.card_coverage.lbl_val.text() == "40/57"
    finally:
        win.deleteLater()


def test_save_config_preserves_keys_it_does_not_edit(qapp, tmp_path, monkeypatch):
    target = tmp_path / "cfg.json"
    win = ec.CompanionApp()
    target = win.ws.config_file
    try:
        # ntfy_topic is widget-backed: setting the widget is the real flow.
        win.ed_ntfy_topic.setText("kept-topic")
        win.cfg["audit_max_calls"] = 99
        win.cfg["theme"] = "matrix"
        win.save_config()
        saved = json.loads(target.read_text(encoding="utf-8"))
        assert saved["ntfy_topic"] == "kept-topic"
        assert saved["audit_max_calls"] == 99
        assert saved["theme"] == "matrix"
    finally:
        win.deleteLater()


def test_app_no_longer_references_missing_stylesheet():
    assert not hasattr(ec, "DARK_STYLE")
