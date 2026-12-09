"""Rust gate: command shape, parsing, provenance, invariants, and one real cargo build."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

import hal.engine as engine_mod
import hal.gate_modes as gate_modes
from hal.engine import Engine, EngineCallbacks
from hal.gates import run_cargo_gate
import cargo_gate  # the same module object hal.gates imported
from hal.history import history_path, load_points


class _Proc:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = ""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "crate"
    (repo / "target" / "release").mkdir(parents=True)
    (repo / "Cargo.toml").write_text("[package]\nname='x'\n", encoding="utf-8")
    (repo / "target" / "release" / "bench.exe").write_text("bin", encoding="utf-8")
    return repo


def _gate(repo: Path, **kw):
    args = dict(
        repo=repo,
        cargo_bin="cargo",
        manifest="Cargo.toml",
        bench_bin="bench",
        arm_name="arm1",
        seeds=[1001],
        repeats=1,
        skip_build=True,
    )
    args.update(kw)
    return run_cargo_gate(**args)


def test_build_command_adds_bin_for_a_bare_name():
    from cargo_gate import build_command

    command = build_command("cargo", "Cargo.toml", "hal_bench")
    assert command[1:4] == ["build", "--release", "--manifest-path"]
    assert command[-2:] == ["--bin", "hal_bench"]
    path_command = build_command("cargo", "Cargo.toml", "target/release/hal_bench")
    assert "--bin" not in path_command


def test_bench_binary_resolution(tmp_path):
    from cargo_gate import bench_binary

    repo = tmp_path
    assert bench_binary(repo, "hal_bench").name in ("hal_bench", "hal_bench.exe")
    assert bench_binary(repo, "target/release/other").parent.parent.parent == repo


def test_happy_path_books_medians(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    payload = 'BENCH_OK_JSON:{"p50Ms": 5.0, "p99Ms": 9.5, "maxMs": 12.0}'
    monkeypatch.setattr(cargo_gate.subprocess, "run", lambda *a, **kw: _Proc(0, payload, ""))
    passed, summary = _gate(repo, seeds=[1001, 2002], repeats=2)
    assert passed is True
    assert summary["p50_ms"] == 5.0
    assert summary["p99_ms"] == 9.5
    assert summary["gate"] == "cargo"
    assert set(summary["seeds"]) == {"1001", "2002"}
    assert summary["seeds"]["1001"]["repeats"] == 2
    assert (repo / "Artifacts" / "audit" / "arm1" / "gate_summary.json").is_file()


def test_build_failure_is_reported(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    monkeypatch.setattr(
        cargo_gate.subprocess, "run", lambda *a, **kw: _Proc(101, "", "error[E0308]: mismatched")
    )
    passed, summary = _gate(repo, skip_build=False)
    assert passed is False
    assert summary["error"] == "cargo build failed"
    assert "E0308" in summary["details"]


def test_bench_failure_and_panic_fail_the_gate(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    monkeypatch.setattr(cargo_gate.subprocess, "run", lambda *a, **kw: _Proc(2, "", "boom"))
    passed, summary = _gate(repo)
    assert passed is False
    assert any("exited with code 2" in err for err in summary["errors"])

    monkeypatch.setattr(
        cargo_gate.subprocess, "run", lambda *a, **kw: _Proc(0, "panicked at src/main.rs", "")
    )
    passed, summary = _gate(repo)
    assert passed is False
    assert any("panicked" in err for err in summary["errors"])


def test_timeout_fails_the_gate(tmp_path, monkeypatch):
    repo = _repo(tmp_path)

    def boom(*_a, **_kw):
        raise subprocess.TimeoutExpired(cmd="bench", timeout=1)

    monkeypatch.setattr(cargo_gate.subprocess, "run", boom)
    passed, summary = _gate(repo)
    assert passed is False
    assert any("timed out" in err for err in summary["errors"])


def test_missing_bench_json_fails(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    monkeypatch.setattr(cargo_gate.subprocess, "run", lambda *a, **kw: _Proc(0, "nothing here"))
    passed, summary = _gate(repo)
    assert passed is False
    assert any("no BENCH_OK_JSON" in err for err in summary["errors"])


def test_empty_bench_bin_is_refused(tmp_path):
    repo = _repo(tmp_path)
    passed, summary = _gate(repo, bench_bin="")
    assert passed is False
    assert summary["passed"] is False


def test_missing_binary_after_build(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    (repo / "target" / "release" / "bench.exe").unlink()
    monkeypatch.setattr(cargo_gate.subprocess, "run", lambda *a, **kw: _Proc(0, "", ""))
    passed, summary = _gate(repo, skip_build=False)
    assert passed is False
    assert "Bench binary missing" in summary["error"]


def test_artifact_written_by_the_bench_is_checked_for_provenance(tmp_path, monkeypatch):
    repo = _repo(tmp_path)

    def fake_run(command, **kw):
        env = kw.get("env") or {}
        out = Path(env["BENCH_OUT"])
        out.write_text(json.dumps({"p50Ms": 1.0, "p99Ms": 2.0}), encoding="utf-8")
        os.utime(out, (0, 0))
        return _Proc(0, "")

    monkeypatch.setattr(cargo_gate.subprocess, "run", fake_run)
    passed, summary = _gate(repo, latest_edit_mtime=1.0)
    assert passed is False
    assert any("predates" in err for err in summary["errors"])


def test_fresh_artifact_is_listed(tmp_path, monkeypatch):
    repo = _repo(tmp_path)

    def fake_run(command, **kw):
        env = kw.get("env") or {}
        Path(env["BENCH_OUT"]).write_text(
            json.dumps({"p50Ms": 4.0, "p99Ms": 8.0, "maxMs": 9.0}), encoding="utf-8"
        )
        return _Proc(0, "")

    monkeypatch.setattr(cargo_gate.subprocess, "run", fake_run)
    passed, summary = _gate(repo, latest_edit_mtime=0.0)
    assert passed is True
    assert len(summary["artifacts"]) == 1


def test_phase_invariant_is_enforced(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    payload = (
        'BENCH_OK_JSON:{"p50Ms": 3.0, "p99Ms": 6.0, "phaseTicks": 10,'
        ' "phases": {"particles": {"samples": 3, "skipped": 2}}}'
    )
    monkeypatch.setattr(cargo_gate.subprocess, "run", lambda *a, **kw: _Proc(0, payload, ""))
    passed, summary = _gate(repo)
    assert passed is False
    assert any("invariant broken" in err for err in summary["errors"])


def test_baseline_regression_blocks_an_otherwise_green_run(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    payload = 'BENCH_OK_JSON:{"p50Ms": 9.0, "p99Ms": 20.0}'
    monkeypatch.setattr(cargo_gate.subprocess, "run", lambda *a, **kw: _Proc(0, payload, ""))
    baseline = tmp_path / "baseline.json"
    baseline.write_text(
        json.dumps({"seeds": {"1001": {"p50Ms": 4.0, "p99Ms": 10.0}}}), encoding="utf-8"
    )
    passed, summary = _gate(repo, baseline_file=baseline)
    assert passed is False
    assert any("regressed" in err for err in summary["errors"])


# --- engine wiring ---------------------------------------------------------


def _engine(tmp_path: Path, **cfg) -> Engine:
    base = {"repo_path": str(tmp_path), "gate_pin_file": str(tmp_path / "pins.json")}
    base.update(cfg)
    return Engine(
        "grind",
        base,
        [],
        {"builder_md": "", "auditor_md": "", "invariants_md": ""},
        EngineCallbacks(),
        base_dir=tmp_path / "app",
        profile={"name": "rust"},
    )


def test_engine_runs_the_cargo_branch_and_books_it(tmp_path, monkeypatch):
    engine = _engine(tmp_path, gate_mode="cargo_bench", cargo_bench_bin="bench")
    summary = {
        "arm": "a1",
        "median_ms": 9.0,
        "p50_ms": 5.0,
        "p99_ms": 9.0,
        "target_phase": "",
        "seeds": {"1001": {"p50Ms": 5.0, "p99Ms": 9.0}},
        "artifacts": [],
        "errors": [],
        "passed": True,
    }
    monkeypatch.setattr(gate_modes, "run_cargo_gate", lambda **kw: (True, summary))
    ok, artifact = engine.run_verification_gate(tmp_path, [], "task1_r1_9", task_title="rust task")
    assert ok is True
    payload = json.loads(artifact)
    assert payload["gate_mode"] == "cargo_bench"
    assert payload["p50_ms"] == 5.0
    points = load_points(history_path(tmp_path / "app"))
    assert points[0]["gate_mode"] == "cargo_bench"
    assert points[0]["passed"] is True


def test_engine_cargo_branch_blocks_on_failure(tmp_path, monkeypatch):
    engine = _engine(tmp_path, gate_mode="cargo_bench", cargo_bench_bin="bench")
    summary = {"passed": False, "p50_ms": None, "p99_ms": None, "errors": ["nope"], "seeds": {}}
    monkeypatch.setattr(gate_modes, "run_cargo_gate", lambda **kw: (False, summary))
    ok, detail = engine.run_verification_gate(tmp_path, [], "task1_r2_10")
    assert ok is False
    assert "nope" in detail
    points = load_points(history_path(tmp_path / "app"))
    assert points[0]["passed"] is False


# --- real cargo ------------------------------------------------------------


@pytest.mark.skipif(shutil.which("cargo") is None, reason="cargo not installed")
def test_real_cargo_build_and_bench(tmp_path):
    repo = tmp_path / "realcrate"
    (repo / "src").mkdir(parents=True)
    (repo / "Cargo.toml").write_text(
        "[package]\nname = \"halbench\"\nversion = \"0.1.0\"\nedition = \"2021\"\n", encoding="utf-8"
    )
    (repo / "src" / "main.rs").write_text(
        "fn main() {\n"
        "    let seed: i64 = std::env::var(\"BENCH_SEED\").ok().and_then(|v| v.parse().ok()).unwrap_or(0);\n"
        "    let p50 = 4.0 + (seed % 3) as f64 * 0.1;\n"
        "    println!(\"BENCH_OK_JSON:{{\\\"p50Ms\\\": {:.3}, \\\"p99Ms\\\": {:.3}, \\\"maxMs\\\": {:.3}}}\", p50, p50 * 2.0, p50 * 3.0);\n"
        "}\n",
        encoding="utf-8",
    )
    passed, summary = run_cargo_gate(
        repo=repo,
        cargo_bin="cargo",
        manifest="Cargo.toml",
        bench_bin="halbench",
        arm_name="real1",
        seeds=[1001, 2002],
        repeats=1,
        timeout_s=120,
    )
    assert passed is True, summary.get("errors")
    assert summary["p50_ms"] >= 4.0
    assert len(summary["seeds"]) == 2
    assert (repo / "Artifacts" / "audit" / "real1" / "gate_summary.json").is_file()
