"""Planner wiring: intent persists, a plan becomes a queue, a bad plan changes nothing."""

from __future__ import annotations

import json

import hal_app as ec
from hal.pipeline import new_run, read_findings, write_findings, write_intent

PLAN_REPLY = """# Plan

Start with the allocation, then the guard.

```json
{
  "core": [
    {"title": "Reuse the frame buffer", "severity": "HIGH", "target_files": ["Packages/Core/System.cs"],
     "gate_profile": "godot_csharp", "acceptance": ["no allocation in the hot loop"]},
    {"title": "Guard the target", "severity": "MEDIUM"}
  ],
  "optional": [
    {"title": "Cache the lookup", "severity": "LOW"}
  ]
}
```
"""

FINDING = {
    "severity": "HIGH",
    "title": "Hot loop allocates every frame",
    "location": "Packages/Core/System.cs:L120",
    "details": "new List<int>()",
    "status": "pending",
    "file": "Packages/Core/System.cs",
}


def _win(qapp):
    return ec.CompanionApp()


def _seeded(win):
    run = new_run(win.ws.root)
    write_intent(run, "find allocation bugs")
    write_findings(run, [dict(FINDING)], {"source": "audit"})
    win._audit_run = run
    return run


def test_intent_persists_through_save_config(qapp, tmp_path):
    win = _win(qapp)
    try:
        win.ed_intent.setPlainText("streamer allocations only")
        win.spn_rounds.setValue(3)
        win.save_config()
        saved = json.loads(win.ws.config_file.read_text(encoding="utf-8"))
        assert saved["intent"] == "streamer allocations only"
        assert saved["max_rounds"] == 3
    finally:
        win.close()


def test_draft_plan_refuses_without_findings(qapp):
    win = _win(qapp)
    try:
        win.on_draft_plan()
        win._finish_reveals()
        assert "No findings yet" in win.lbl_banner.text()
        assert win.plan_worker is None
    finally:
        win.close()


def test_a_good_plan_writes_artifacts_and_fills_the_queue(qapp):
    win = _win(qapp)
    try:
        run = _seeded(win)
        win._on_plan_done({"text": PLAN_REPLY, "error": ""})
        assert run.plan_md.is_file()
        assert run.queue_json.is_file()
        saved = json.loads(run.queue_json.read_text(encoding="utf-8"))
        assert [row["id"] for row in saved] == ["core-1", "core-2", "optional-1"]
        assert [row["enabled"] for row in saved] == [True, True, False]
        assert len(win.tasks) == 3
        assert {"core", "optional"} == {row["tranche"] for row in win.tasks}
        assert "2 core + 1 optional" in win.lbl_plan_state.text()
        assert read_findings(run)  # findings untouched by planning
    finally:
        win.close()


def test_a_bad_plan_writes_nothing(qapp):
    win = _win(qapp)
    try:
        run = _seeded(win)
        win._on_plan_done({"text": "no json at all", "error": ""})
        win._finish_reveals()
        assert not run.plan_md.exists()
        assert win.tasks == []
        assert "Plan rejected" in win.lbl_banner.text()
    finally:
        win.close()


def test_planner_error_is_reported(qapp):
    win = _win(qapp)
    try:
        _seeded(win)
        win._on_plan_done({"text": "", "error": "boom\nlast line"})
        win._finish_reveals()
        assert "Planner failed" in win.lbl_banner.text()
        assert win.plan_worker is None
    finally:
        win.close()


def test_delta_audit_needs_a_previous_run(qapp):
    win = _win(qapp)
    try:
        win.on_delta_audit()
        win._finish_reveals()
        assert "Blind Audit" in win.lbl_banner.text()
    finally:
        win.close()


def test_plan_prompt_carries_intent_and_findings():
    from hal.pipeline import build_plan_prompt

    prompt = build_plan_prompt("fix the streamer", [dict(FINDING, id="abc123")], {"repository": "/repo"})
    assert "fix the streamer" in prompt
    assert "abc123" in prompt
    assert '"core"' in prompt
    assert "Three core tranches at most" in prompt


def test_merge_queue_skips_known_ids():
    from hal.pipeline import merge_queue

    tasks = [{"id": "core-1", "title": "a"}]
    merged, added = merge_queue(tasks, [{"id": "core-1", "title": "a"}, {"id": "core-2", "title": "b"}])
    assert [task["id"] for task in merged] == ["core-1", "core-2"]
    assert added == 1
