import json
from pathlib import Path

from hal import findings as fd


def test_clean_report_short_circuits():
    tasks, meta = fd.parse_findings_report("CLEAN")
    assert tasks == []
    assert meta["format"] == "clean"


def test_json_array_findings_are_normalized():
    raw = json.dumps(
        [
            {
                "severity": "high",
                "title": "Lock inside batch loop",
                "file": "Scripts/Foo.cs",
                "line_start": 12,
                "line_end": 14,
                "evidence": "lock (_dbLock)",
                "failure_mode": "serialised writes",
                "fix": "hoist the lock",
            }
        ]
    )
    tasks, meta = fd.parse_findings_report(raw)
    assert meta["format"] == "json"
    task = tasks[0]
    assert task["severity"] == "HIGH"
    assert task["location"] == "Scripts/Foo.cs:L12-L14"
    assert task["line_start"] == 12 and task["line_end"] == 14
    assert "EVIDENCE:\nlock (_dbLock)" in task["details"]
    assert "hoist the lock" in task["details"]


def test_json_in_fence_with_trailing_comma_is_repaired():
    raw = """report:
```json
[
  {"severity": "CRITICAL", "title": "T", "file": "a.cs", "line_start": 3, "evidence": "x",},
]
```
"""
    tasks, meta = fd.parse_findings_report(raw)
    assert meta["format"] == "json"
    assert len(tasks) == 1 and tasks[0]["severity"] == "CRITICAL"


def test_json_findings_envelope_is_unwrapped():
    raw = json.dumps({"findings": [{"title": "T", "file": "a.cs", "evidence": "x"}]})
    tasks, meta = fd.parse_findings_report(raw)
    assert meta["format"] == "json" and len(tasks) == 1


def test_code_array_literal_is_not_mistaken_for_json_payload():
    raw = (
        "---FINDING---\n"
        "SEVERITY: HIGH\n"
        "TITLE: Chunk upload allocates per frame\n"
        "LOCATION: Scripts/Foo.cs:L302\n"
        "VERBATIM: var mass = new float[512];\n"
        "COST: 14 KB per brick per frame\n"
        "FIX: reuse a pooled buffer\n"
    )
    tasks, meta = fd.parse_findings_report(raw)
    assert meta["format"] == "markdown"
    task = tasks[0]
    assert task["file"] == "Scripts/Foo.cs"
    assert task["line_start"] == 302
    assert task["evidence"] == "var mass = new float[512];"
    assert task["failure_mode"] == "14 KB per brick per frame"


def test_garbage_json_falls_back_to_markdown():
    tasks, meta = fd.parse_findings_report('{"findings": [ {"title": "broken" ')
    assert meta["format"] == "markdown"


def _repo_with(tmp_path: Path, body: str) -> Path:
    (tmp_path / "Scripts").mkdir()
    (tmp_path / "Scripts" / "Foo.cs").write_text(body, encoding="utf-8")
    return tmp_path


def _finding(**overrides):
    base = {
        "severity": "HIGH",
        "title": "T",
        "file": "Scripts/Foo.cs",
        "line_start": 2,
        "line_end": 2,
        "evidence": "lock (_dbLock)",
    }
    base.update(overrides)
    return base


def test_evidence_present_is_kept(tmp_path):
    repo = _repo_with(tmp_path, "void A()\n{\n    lock (_dbLock)\n    {\n    }\n}\n")
    tasks, meta = fd.parse_findings_report(json.dumps([_finding()]), repo)
    assert len(tasks) == 1 and meta["dropped"] == 0


def test_line_number_prefixes_are_stripped_before_matching(tmp_path):
    repo = _repo_with(tmp_path, "void A()\n{\n    lock (_dbLock)\n    {\n    }\n}\n")
    tasks, meta = fd.parse_findings_report(json.dumps([_finding(evidence="3: lock (_dbLock)")]), repo)
    assert len(tasks) == 1 and meta["dropped"] == 0


def test_hallucinated_evidence_is_dropped(tmp_path):
    repo = _repo_with(tmp_path, "void A()\n{\n    lock (_dbLock)\n    {\n    }\n}\n")
    tasks, meta = fd.parse_findings_report(json.dumps([_finding(evidence="lock (_otherLock)")]), repo)
    assert tasks == []
    assert meta["dropped"] == 1 and "evidence not found" in meta["reasons"][0]


def test_missing_file_and_path_escape_are_dropped(tmp_path):
    repo = _repo_with(tmp_path, "void A() {}\n")
    tasks, meta = fd.parse_findings_report(
        json.dumps([_finding(file="Scripts/Nope.cs"), _finding(file="../outside.cs")]), repo
    )
    assert tasks == [] and meta["dropped"] == 2


def test_line_range_out_of_bounds_is_dropped(tmp_path):
    repo = _repo_with(tmp_path, "void A()\n{\n}\n")
    tasks, meta = fd.parse_findings_report(
        json.dumps([_finding(line_start=900, line_end=901)]), repo
    )
    assert tasks == [] and meta["dropped"] == 1


def test_finding_without_evidence_is_dropped(tmp_path):
    repo = _repo_with(tmp_path, "void A() {}\n")
    tasks, meta = fd.parse_findings_report(json.dumps([_finding(evidence="")]), repo)
    assert tasks == [] and meta["dropped"] == 1
