"""A finished audit leaves INTENT.md, findings.json and AUDIT_FINDINGS.md behind."""

from __future__ import annotations

import json

import hal_app as ec
from hal.pipeline import new_run, read_findings, write_intent


FINDING = {
    "severity": "HIGH",
    "title": "Hot loop allocates every frame",
    "location": "Packages/Core/System.cs:L120",
    "details": "var list = new List<int>();",
    "status": "pending",
    "file": "Packages/Core/System.cs",
}


def _win(qapp):
    return ec.CompanionApp()


def test_audit_findings_are_written_as_markdown_and_json(qapp):
    win = _win(qapp)
    try:
        win.cfg["intent"] = "find allocation bugs in the streamer"
        win._audit_run = new_run(win.ws.root)
        write_intent(win._audit_run, win.cfg["intent"])
        win.on_audit_tasks_ready([dict(FINDING)])
        assert win._audit_run.findings_json.is_file()
        payload = json.loads(win._audit_run.findings_json.read_text(encoding="utf-8"))
        assert payload["intent"] == "find allocation bugs in the streamer"
        assert len(payload["findings"]) == 1
        assert payload["findings"][0]["id"]
        md = win._audit_run.findings_md.read_text(encoding="utf-8")
        assert "Hot loop allocates every frame" in md
        assert payload["findings"][0]["id"] in md
        assert read_findings(win._audit_run)[0]["severity"] == "HIGH"
    finally:
        win.close()


def test_a_repeat_finding_does_not_duplicate_the_artifact(qapp):
    win = _win(qapp)
    try:
        win._audit_run = new_run(win.ws.root)
        win.on_audit_tasks_ready([dict(FINDING)])
        win.on_audit_tasks_ready([dict(FINDING)])
        rows = read_findings(win._audit_run)
        assert len(rows) == 1
    finally:
        win.close()


def test_a_new_finding_appends_to_the_same_run(qapp):
    win = _win(qapp)
    try:
        win._audit_run = new_run(win.ws.root)
        win.on_audit_tasks_ready([dict(FINDING)])
        second = dict(FINDING, title="Missing null guard", location="Packages/Core/System.cs:L44")
        win.on_audit_tasks_ready([second])
        assert len(read_findings(win._audit_run)) == 2
        assert len(win.tasks) == 2
    finally:
        win.close()


def test_no_findings_means_no_artifact(qapp):
    win = _win(qapp)
    try:
        win._audit_run = new_run(win.ws.root)
        win.on_audit_tasks_ready([])
        assert not win._audit_run.findings_json.exists()
    finally:
        win.close()


def test_round_limit_is_a_real_setting(qapp):
    win = _win(qapp)
    try:
        from hal.pipeline import round_limit

        assert round_limit(win.cfg) == 5
        win.cfg["max_rounds"] = 2
        assert round_limit(win.cfg) == 2
        win.cfg["max_rounds"] = 50
        assert round_limit(win.cfg) == 10
    finally:
        win.close()
