"""Review drawer: record on screen, send to the right pane, rewrite replies land in the cards."""

from __future__ import annotations

import json

import hal_app as ec
from hal.reviews import build_record, load_latest


CRITICS = [
    {
        "key": "rubric",
        "label": "AUDITOR RUBRIC",
        "text": "no CLEAN rule",
        "error": "",
        "verdict": "blocking",
        "markers": ["blocking"],
        "seconds": 2.5,
    },
    {"key": "contract", "label": "BUILDER CONTRACT", "text": "scope unclear", "verdict": "clear"},
    {"key": "invariants", "label": "INVARIANTS", "text": "no ms floor", "verdict": "unclear"},
]


def _win(qapp):
    return ec.CompanionApp()


def _record(rewrites=None):
    return build_record(CRITICS, rewrites or {}, "merged body", stamp="20250101-010101")


def test_show_review_fills_three_cards(qapp):
    win = _win(qapp)
    try:
        win.show_review(_record({"rubric": "new rubric"}))
        assert win.review_drawer.isHidden() is False
        assert len(win.review_drawer.cards) == 3
        assert win.review_drawer.cards["rubric"].critique.toPlainText() == "no CLEAN rule"
        assert win.review_drawer.cards["rubric"].rewrite.toPlainText() == "new rubric"
        assert win.review_drawer.cards["rubric"].lbl_verdict.text() == "blocking"
        assert win.review_drawer.lbl_stamp.text() == "20250101-010101"
        assert win.ctx.drawer_open is True
        win.close_review_drawer()
        assert win.review_drawer.isHidden() is True
        assert win.ctx.drawer_open is False
    finally:
        win.close()


def test_toggle_loads_the_latest_review_from_disk(qapp, tmp_path):
    win = _win(qapp)
    try:
        record = _record()
        folder = win.ws.root / "reviews"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "20250101-010101.json").write_text(json.dumps(record), encoding="utf-8")
        win.toggle_review_drawer()
        assert win.review_drawer.isHidden() is False
        assert win.review_drawer.lbl_stamp.text() == "20250101-010101"
    finally:
        win.close()


def test_send_to_prompts_fills_the_matching_pane(qapp):
    win = _win(qapp)
    try:
        win.show_review(_record({"rubric": "new rubric", "contract": "new contract"}))
        win.on_send_to_prompts("contract")
        assert win.spec_builder.text() == "new contract"
        assert win.tabs.currentWidget() is win.prompts_tab
        assert win.spec_sub_tabs.currentIndex() == 1
        win._finish_reveals()
        assert "filled the Prompts pane" in win.lbl_banner.text()
    finally:
        win.close()


def test_send_refuses_when_there_is_no_rewrite(qapp):
    win = _win(qapp)
    try:
        win.show_review(_record())
        before = win.spec_auditor.text()
        win.on_send_to_prompts("rubric")
        assert win.spec_auditor.text() == before
        win._finish_reveals()
        assert "Nothing to send" in win.lbl_banner.text()
    finally:
        win.close()


def test_rewrite_reply_updates_cards_and_disk(qapp):
    win = _win(qapp)
    try:
        win.show_review(_record())
        win._on_rewrites_done(
            {
                "text": "=== SPEC: auditor ===\nrewritten rubric\n=== END ===\n",
                "error": "",
                "targets": ["rubric"],
            }
        )
        assert win.review_drawer.cards["rubric"].rewrite.toPlainText() == "rewritten rubric"
        assert win.rewrite_worker is None
        saved = load_latest(win.ws.root)
        assert saved["rows"][0]["rewrite"] == "rewritten rubric"
        assert saved["rows"][1]["rewrite"] == ""
    finally:
        win.close()


def test_rewrite_error_keeps_the_old_text(qapp):
    win = _win(qapp)
    try:
        win.show_review(_record({"rubric": "old rewrite"}))
        win._on_rewrites_done({"text": "", "error": "boom\nTraceback: last line", "targets": ["rubric"]})
        assert win.review_drawer.cards["rubric"].rewrite.toPlainText() == "old rewrite"
        assert win.rewrite_worker is None
    finally:
        win.close()


def test_finished_review_saves_a_record_and_opens_the_drawer(qapp):
    win = _win(qapp)
    try:
        win.cfg["draft_specs_after_review"] = False
        win._on_three_step_done({"text": "", "error": "", "critics": CRITICS})
        win._finish_reveals()
        assert win.review_drawer.isHidden() is False
        saved = load_latest(win.ws.root)
        assert [row["key"] for row in saved["rows"]] == ["rubric", "contract", "invariants"]
        assert win.rewrite_worker is None
    finally:
        win.close()


def test_auto_rewrite_toggle_off_starts_nothing(qapp, monkeypatch):
    win = _win(qapp)
    started = []
    try:
        win.cfg["draft_specs_after_review"] = False
        monkeypatch.setattr(win, "_start_rewrites", lambda keys: started.append(list(keys)))
        win._on_three_step_done({"text": "", "error": "", "critics": CRITICS})
        assert started == []
        win.cfg["draft_specs_after_review"] = True
        win._on_three_step_done({"text": "", "error": "", "critics": CRITICS})
        assert started and set(started[0]) == {"rubric", "contract", "invariants"}
    finally:
        win.close()
