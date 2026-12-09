"""Turn-limit salvage: a truncated run can still carry a complete findings array."""

import json

from hal.providers import ProviderResult

from test_batched_audit import _engine, _make_repo

SALVAGE_BODY = (
    "Tool call denied: file_system.bash\n"
    "Stopped: turn_limit\n"
    '[{"file": "Game/A/file0.cs", "line": 3, "severity": "HIGH",'
    ' "title": "lock in hot loop", "evidence": "lock (_x) { }"}]'
)


def test_turn_limit_answer_with_json_is_salvaged_not_failed(tmp_path, monkeypatch):
    files = _make_repo(tmp_path, 4)
    engine, logs = _engine(tmp_path, audit_chunk_files=2, audit_cache=False)
    monkeypatch.setattr(engine, "run_agent", lambda *a, **kw: ProviderResult(text=SALVAGE_BODY, rc=3))

    ok, report = engine.run_blind_audit_on_files(tmp_path, files)

    payload = json.loads(report)
    assert ok is False  # a HIGH finding still fails the audit
    assert "0 failed" in payload["coverage"]  # the chunk is not counted as lost
    assert payload["findings"][0]["title"] == "lock in hot loop"
    assert any("turn limit" in text for _level, text in logs)


def test_turn_limit_without_json_still_counts_as_a_failure(tmp_path, monkeypatch):
    files = _make_repo(tmp_path, 4)
    engine, _logs = _engine(tmp_path, audit_chunk_files=2, audit_cache=False)
    monkeypatch.setattr(
        engine,
        "run_agent",
        lambda *a, **kw: ProviderResult(text="Stopped: turn_limit", rc=3),
    )

    ok, report = engine.run_blind_audit_on_files(tmp_path, files)

    assert ok is False
    assert "2 failed" in json.loads(report)["coverage"]


def test_a_plain_transport_error_is_not_salvaged(tmp_path, monkeypatch):
    files = _make_repo(tmp_path, 4)
    engine, _logs = _engine(tmp_path, audit_chunk_files=2, audit_cache=False)
    body = 'Stopped: turn_limit\n[{"file": "Game/A/file0.cs", "line": 3, "severity": "HIGH", "title": "t"}]'
    monkeypatch.setattr(engine, "run_agent", lambda *a, **kw: ProviderResult(text=body, rc=1))

    ok, report = engine.run_blind_audit_on_files(tmp_path, files)

    assert ok is False
    # rc=1 is a transport error, not a turn-limit exit, so the payload is never trusted.
    assert "2 failed" in json.loads(report)["coverage"]
