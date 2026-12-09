import json
from pathlib import Path

import pytest

from hal.engine import Engine, EngineCallbacks
from hal.providers import ProviderResult


def _make_repo(tmp_path: Path, count: int) -> list[str]:
    files = []
    for index in range(count):
        rel = f"Game/A/file{index}.cs"
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("void A()\n{\n    lock (_x) { }\n}\n", encoding="utf-8")
        files.append(rel)
    return files


def _engine(tmp_path: Path, **cfg) -> tuple[Engine, list[tuple[str, str]]]:
    base = {
        "repo_path": str(tmp_path),
        "audit_chunk_files": 2,
        "audit_cache": True,
        "enable_static_pregate": True,
    }
    base.update(cfg)
    logs: list[tuple[str, str]] = []
    engine = Engine(
        "audit",
        base,
        [],
        {"auditor_md": "RUBRIC", "invariants_md": ""},
        EngineCallbacks(log=lambda level, text: logs.append((level, text))),
        base_dir=tmp_path / "app",
    )
    return engine, logs


def _payload_files(stdin_text: str) -> list[str]:
    out = []
    for line in (stdin_text or "").splitlines():
        if line.startswith("=== FILE: "):
            out.append(line[len("=== FILE: ") :].removesuffix(" ===").strip())
    return out


def _ok_response(prompt: str) -> ProviderResult:
    rel = _payload_files(prompt)[0]
    return ProviderResult(
        text=json.dumps(
            [
                {
                    "severity": "HIGH",
                    "title": f"lock in loop {rel}",
                    "file": rel,
                    "line_start": 3,
                    "line_end": 3,
                    "evidence": "lock (_x) { }",
                }
            ]
        ),
        rc=0,
    )


def test_batched_audit_maps_over_chunks_and_merges(tmp_path, monkeypatch):
    files = _make_repo(tmp_path, 4)
    engine, logs = _engine(tmp_path)
    calls = []

    def fake(role, prompt, model=None):
        calls.append(_payload_files(prompt))
        return _ok_response(prompt)

    monkeypatch.setattr(engine, "run_agent", fake)
    ok, report = engine.run_blind_audit_on_files(tmp_path, files)
    assert ok is False
    assert len(calls) == 2 and all(len(chunk) <= 2 for chunk in calls)
    payload = json.loads(report)
    assert len(payload["findings"]) == 2
    assert "coverage 4/4 files" in payload["coverage"]
    assert any("Batched blind audit" in text for _level, text in logs)


def test_second_run_is_served_from_cache(tmp_path, monkeypatch):
    files = _make_repo(tmp_path, 4)
    engine, _logs = _engine(tmp_path)
    calls = []
    monkeypatch.setattr(engine, "run_agent", lambda role, prompt, model=None: (calls.append(1), _ok_response(prompt))[1])
    engine.run_blind_audit_on_files(tmp_path, files)
    assert len(calls) == 2

    engine2, _logs2 = _engine(tmp_path)
    monkeypatch.setattr(
        engine2,
        "run_agent",
        lambda *a, **kw: pytest.fail("cache miss: auditor was called on an unchanged tree"),
    )
    ok, report = engine2.run_blind_audit_on_files(tmp_path, files)
    assert ok is False
    assert len(json.loads(report)["findings"]) == 2


def test_clean_batched_run_returns_clean_and_caches_clean_files(tmp_path, monkeypatch):
    files = _make_repo(tmp_path, 2)
    engine, _logs = _engine(tmp_path, audit_chunk_files=1)
    monkeypatch.setattr(engine, "run_agent", lambda *a, **kw: ProviderResult(text="CLEAN", rc=0))
    ok, report = engine.run_blind_audit_on_files(tmp_path, files)
    assert ok is True and report == "CLEAN"

    engine2, _logs2 = _engine(tmp_path, audit_chunk_files=1)
    monkeypatch.setattr(
        engine2, "run_agent", lambda *a, **kw: pytest.fail("clean files were re-audited")
    )
    ok2, _report2 = engine2.run_blind_audit_on_files(tmp_path, files)
    assert ok2 is True


def test_call_ceiling_stops_the_run(tmp_path, monkeypatch):
    files = _make_repo(tmp_path, 4)
    engine, _logs = _engine(tmp_path, audit_chunk_files=1, audit_max_calls=2, audit_cache=False)
    calls = []
    monkeypatch.setattr(
        engine, "run_agent", lambda *a, **kw: (calls.append(1), ProviderResult(text="CLEAN", rc=0))[1]
    )
    ok, report = engine.run_blind_audit_on_files(tmp_path, files)
    assert ok is False
    assert len(calls) == 2
    assert "call ceiling 2 reached" in json.loads(report)["aborted"]


def test_seven_identical_failures_abort(tmp_path, monkeypatch):
    files = _make_repo(tmp_path, 8)
    engine, logs = _engine(tmp_path, audit_chunk_files=1, audit_cache=False)
    calls = []
    monkeypatch.setattr(
        engine, "run_agent", lambda *a, **kw: (calls.append(1), ProviderResult(text="boom", rc=1))[1]
    )
    ok, report = engine.run_blind_audit_on_files(tmp_path, files)
    assert ok is False
    assert 7 <= len(calls) <= 9  # one window of calls can already be in flight
    assert "7 consecutive identical failures" in json.loads(report)["aborted"]


def test_partial_coverage_is_reported_when_a_chunk_fails_then_recovers(tmp_path, monkeypatch):
    files = _make_repo(tmp_path, 4)
    engine, _logs = _engine(tmp_path, audit_chunk_files=1, audit_cache=False)
    responses = iter(
        [
            ProviderResult(text="boom", rc=1),
            ProviderResult(text="CLEAN", rc=0),
            ProviderResult(text="CLEAN", rc=0),
            ProviderResult(text="CLEAN", rc=0),
        ]
    )
    monkeypatch.setattr(engine, "run_agent", lambda *a, **kw: next(responses))
    ok, report = engine.run_blind_audit_on_files(tmp_path, files)
    assert ok is False
    payload = json.loads(report)
    assert "1 chunk(s) failed" in payload["aborted"]
    assert "3/4 files" in payload["coverage"]
