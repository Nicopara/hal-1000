"""A finished audit always leaves a run artifact next to the app."""

from __future__ import annotations

import json
from pathlib import Path

from hal.engine import Engine, EngineCallbacks
from hal.providers import ProviderResult
from hal.runs import RunStore


def _make_repo(tmp_path: Path, count: int) -> list[str]:
    files = []
    for index in range(count):
        rel = f"Game/A/file{index}.cs"
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("void A()\n{\n    lock (_x) { }\n}\n", encoding="utf-8")
        files.append(rel)
    return files


def _engine(tmp_path: Path, profile: dict) -> tuple[Engine, list[tuple[str, str]]]:
    cfg = {
        "repo_path": str(tmp_path),
        "audit_chunk_files": 1,
        "audit_cache": True,
        "enable_static_pregate": False,
        "auditor_model": "test/model",
    }
    logs: list[tuple[str, str]] = []
    engine = Engine(
        "audit",
        cfg,
        [],
        {"auditor_md": "RUBRIC", "invariants_md": ""},
        EngineCallbacks(log=lambda level, text: logs.append((level, text))),
        base_dir=tmp_path / "app",
        profile=profile,
    )
    return engine, logs


def _payload_files(stdin_text: str) -> list[str]:
    out = []
    for line in (stdin_text or "").splitlines():
        if line.startswith("=== FILE: "):
            out.append(line[len("=== FILE: ") :].removesuffix(" ===").strip())
    return out


def _finding(rels: list[str]) -> ProviderResult:
    """One finding per file in the chunk, so a 2-file chunk yields 2 findings."""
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
                for rel in rels
            ]
        ),
        rc=0,
    )


def test_batched_audit_writes_run_artifact(tmp_path, monkeypatch):
    files = _make_repo(tmp_path, 3)
    engine, _logs = _engine(tmp_path, {"id": "alpha", "name": "Alpha", "slug": "alpha"})
    monkeypatch.setattr(engine, "run_agent", lambda role, prompt, model=None: _finding(_payload_files(prompt)))

    ok, report = engine.run_blind_audit_on_files(tmp_path, files)
    assert ok is False
    payload = json.loads(report)
    run_path = Path(payload["run_path"])
    assert run_path.is_file()
    assert run_path.parent == tmp_path / "app" / "audits" / "alpha"

    run = json.loads(run_path.read_text(encoding="utf-8"))
    assert run["profile"]["name"] == "Alpha"
    assert run["files_total"] == 3
    assert run["counts"]["total"] == len(run["findings"]) == 3
    assert all(item["status"] == "new" for item in run["findings"])
    assert run_path.with_suffix(".md").is_file()


def test_second_run_marks_previous_findings_carried(tmp_path, monkeypatch):
    files = _make_repo(tmp_path, 2)
    engine, _logs = _engine(tmp_path, {"id": "alpha", "name": "Alpha", "slug": "alpha"})
    monkeypatch.setattr(engine, "run_agent", lambda role, prompt, model=None: _finding(_payload_files(prompt)))

    engine.run_blind_audit_on_files(tmp_path, files)
    monkeypatch.setattr(engine, "run_agent", lambda role, prompt, model=None: ProviderResult(text="[]", rc=0))
    # Keep the cache from masking the second pass so every chunk is really re-asked.
    engine.cfg["audit_cache"] = False

    ok, report = engine.run_blind_audit_on_files(tmp_path, files)
    assert ok is True, report
    run = RunStore(tmp_path / "app").latest("alpha")
    assert run["counts"]["total"] == 0
    assert run["counts"]["resolved"] == 2
    assert {item["status"] for item in run["resolved"]} == {"resolved"}


def test_run_artifact_failure_does_not_kill_the_audit(tmp_path, monkeypatch):
    files = _make_repo(tmp_path, 2)
    engine, logs = _engine(tmp_path, {"id": "alpha", "name": "Alpha", "slug": "alpha"})

    def boom(_self, _run):
        raise OSError("disk full")

    monkeypatch.setattr(engine, "run_agent", lambda role, prompt, model=None: _finding(_payload_files(prompt)))
    monkeypatch.setattr("hal.engine.RunStore.write", boom)

    ok, report = engine.run_blind_audit_on_files(tmp_path, files)
    payload = json.loads(report)
    assert ok is False
    assert payload["run_path"] == ""
    assert any("could not write the audit run artifact" in text for _level, text in logs)
