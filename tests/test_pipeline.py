"""Run artifacts and the pipeline state machine: everything HAL writes after a read-only turn."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from hal.pipeline import (
    DEFAULT_ROUNDS,
    KEEP_RUNS,
    MAX_ROUNDS,
    PipelineError,
    PipelineState,
    RunPaths,
    changed_files,
    finding_id,
    latest_run,
    new_run,
    parse_findings,
    parse_plan,
    plan_queue,
    read_findings,
    read_intent,
    round_limit,
    write_findings,
    write_intent,
    write_plan,
)

FINDINGS_REPLY = """---FINDING---
SEVERITY: HIGH
TITLE: Hot loop allocates every frame
LOCATION: Packages/Core/System.cs:L120-L128
VERBATIM: var list = new List<int>();
COST: 512 B per frame, Gen0 pressure
FIX: reuse the buffer
---FINDING---
SEVERITY: MEDIUM
TITLE: Missing null guard
LOCATION: Packages/Core/System.cs:L44
VERBATIM: return target.Value;
COST: crash on missing target
FIX: guard
"""

PLAN_REPLY = """# Plan

Three core tranches, two optional.

```json
{
  "core": [
    {"title": "Reuse the frame buffer", "severity": "HIGH", "target_files": ["Packages/Core/System.cs"],
     "gate_profile": "godot_csharp", "acceptance": ["no allocation in the hot loop", "p99 within 2%"]},
    {"title": "Guard the target", "severity": "MEDIUM", "target_files": ["Packages/Core/System.cs"]}
  ],
  "optional": [
    {"title": "Cache the lookup", "severity": "LOW"}
  ]
}
```
"""


def test_new_run_and_latest_run(tmp_path):
    first = new_run(tmp_path, "20250101-000000")
    second = new_run(tmp_path, "20250102-000000")
    assert first.root.is_dir() and second.root.is_dir()
    assert latest_run(tmp_path).stamp == "20250102-000000"
    assert latest_run(tmp_path / "missing") is None


def test_new_run_prunes_to_the_limit(tmp_path):
    for index in range(KEEP_RUNS + 2):
        new_run(tmp_path, f"20250101-{index:06d}")
    folders = sorted(path.name for path in (tmp_path / "runs").iterdir())
    assert len(folders) == KEEP_RUNS
    assert folders[0] == f"20250101-{2:06d}"


def test_intent_round_trip(tmp_path):
    run = new_run(tmp_path, "run-1")
    write_intent(run, "  find allocation bugs in the chunk streamer  ")
    assert read_intent(run) == "find allocation bugs in the chunk streamer"
    assert "chunk streamer" in run.intent.read_text(encoding="utf-8")


def test_finding_id_is_stable_and_discriminating():
    base = {"severity": "HIGH", "location": "a.cs:L1", "title": "boom"}
    assert finding_id(base) == finding_id(dict(base, evidence="different wording"))
    assert finding_id(base) != finding_id(dict(base, severity="LOW"))
    assert finding_id(base) != finding_id(dict(base, location="a.cs:L2"))
    assert finding_id(base) != finding_id(dict(base, title="other"))


def test_parse_findings_attaches_ids():
    findings, meta = parse_findings(FINDINGS_REPLY)
    assert len(findings) == 2
    assert all(finding.get("id") for finding in findings)
    assert findings[0]["severity"] == "HIGH"
    assert meta["format"] == "markdown"


def test_write_findings_renders_markdown_and_json(tmp_path):
    run = new_run(tmp_path, "run-1")
    write_intent(run, "streaming audit")
    findings, meta = parse_findings(FINDINGS_REPLY)
    json_path, md_path = write_findings(run, findings, meta)
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["intent"] == "streaming audit"
    assert len(payload["findings"]) == 2
    md = md_path.read_text(encoding="utf-8")
    assert "# Audit findings" in md
    assert "| id | severity | location | title |" in md
    assert "Hot loop allocates every frame" in md
    assert "```" in md
    assert len(read_findings(run)) == 2


def test_write_findings_reports_a_clean_run(tmp_path):
    run = new_run(tmp_path, "run-1")
    json_path, md_path = write_findings(run, [], {"format": "clean"})
    assert json.loads(json_path.read_text(encoding="utf-8"))["findings"] == []
    assert "No verified findings" in md_path.read_text(encoding="utf-8")


def test_parse_plan_accepts_core_and_optional():
    tranches, errors = parse_plan(PLAN_REPLY)
    assert errors == []
    assert len(tranches["core"]) == 2
    assert len(tranches["optional"]) == 1
    assert tranches["core"][0]["gate_profile"] == "godot_csharp"


def test_parse_plan_rejects_missing_json_and_missing_core():
    _tranches, errors = parse_plan("just prose, no json")
    assert any("no JSON block" in issue for issue in errors)
    _tranches, errors = parse_plan('```json\n{"core": [], "optional": [{"title": "x"}]}\n```')
    assert any("no core tranches" in issue for issue in errors)


def test_parse_plan_rejects_too_many_tranches():
    core = [{"title": f"c{index}"} for index in range(4)]
    optional = [{"title": f"o{index}"} for index in range(7)]
    _tranches, errors = parse_plan(json.dumps({"core": core, "optional": optional}))
    assert any("more than 3 core" in issue for issue in errors)
    assert any("more than 6 optional" in issue for issue in errors)


def test_plan_queue_parks_optional_work():
    tranches, _ = parse_plan(PLAN_REPLY)
    tasks = plan_queue(tranches)
    assert [task["id"] for task in tasks] == ["core-1", "core-2", "optional-1"]
    assert [task["enabled"] for task in tasks] == [True, True, False]
    assert tasks[0]["source"] == "plan"
    assert tasks[0]["target_files"] == ["Packages/Core/System.cs"]
    assert "no allocation in the hot loop" in tasks[0]["details"]


def test_write_plan_writes_both_artifacts(tmp_path):
    run = new_run(tmp_path, "run-1")
    plan_md, queue_json, tasks = write_plan(run, PLAN_REPLY)
    assert "### core-1" in plan_md.read_text(encoding="utf-8")
    saved = json.loads(queue_json.read_text(encoding="utf-8"))
    assert len(saved) == 3 and len(tasks) == 3
    assert saved[2]["enabled"] is False


def test_write_plan_refuses_an_unparseable_reply(tmp_path):
    run = new_run(tmp_path, "run-1")
    with pytest.raises(ValueError):
        write_plan(run, "no json here")
    assert not run.plan_md.exists()


def test_round_limit_clamps_and_defaults():
    assert round_limit({}) == DEFAULT_ROUNDS
    assert round_limit({"max_rounds": 3}) == 3
    assert round_limit({"max_rounds": 0}) == 1
    assert round_limit({"max_rounds": 99}) == MAX_ROUNDS
    assert round_limit({"max_rounds": "nope"}) == DEFAULT_ROUNDS


def test_changed_files_honours_mtime_and_skips_noise(tmp_path):
    old = tmp_path / "old.py"
    old.write_text("x", encoding="utf-8")
    past = time.time() - 3600
    os.utime(old, (past, past))
    fresh = tmp_path / "fresh.py"
    fresh.write_text("y", encoding="utf-8")
    skipped = tmp_path / ".git" / "config"
    skipped.parent.mkdir()
    skipped.write_text("z", encoding="utf-8")
    changed = changed_files(tmp_path, past + 60)
    assert fresh in changed
    assert old not in changed
    assert skipped not in changed


def test_state_machine_allows_only_the_ordered_path():
    state = PipelineState()
    assert state.can("PLANNING") == (False, "run an audit first")
    with pytest.raises(PipelineError):
        state.enter("LOOPING")
    state.enter("AUDITING")
    assert state.can("LOOPING") == (False, "produce a plan before looping")
    state.enter("PLANNING")
    state.enter("LOOPING")
    assert state.stage == "LOOPING"
    assert state.can("AUDITING") == (False, "a loop is running: stop it before auditing")
    state.fail("gate crashed")
    assert state.as_dict() == {"stage": "IDLE", "error": "gate crashed"}


def test_state_machine_resets():
    state = PipelineState()
    state.enter("AUDITING")
    state.reset()
    assert state.stage == "IDLE" and state.error == ""
    assert state.can("AUDITING") == (True, "")


def test_run_paths_name_every_artifact(tmp_path):
    run = RunPaths(tmp_path / "stamp")
    assert run.intent.name == "INTENT.md"
    assert run.findings_json.name == "findings.json"
    assert run.findings_md.name == "AUDIT_FINDINGS.md"
    assert run.plan_md.name == "AUDIT_PLAN.md"
    assert run.queue_json.name == "AUDIT_QUEUE.json"
    assert run.stamp == "stamp"
    assert Path(run.root).name == "stamp"
