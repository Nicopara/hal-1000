"""Regression tests for undefined-name crashes found by static analysis (ruff F821).

Each test exercises a path that previously raised NameError because a helper
was used without being imported.
"""

from __future__ import annotations

import json
import types
from pathlib import Path

import hal.cli as cli
from hal.audit import number_lines, slice_changed_functions
from hal.gate_modes import run_generic_script_gate
from hal.profiles import Profile, ProfileStore


def test_slice_changed_functions_handles_large_file_without_git(tmp_path: Path):
    # >200 lines of .cs outside a git repo: git diff yields nothing, so the
    # whole file comes back numbered instead of crashing.
    code = "\n".join(f"void M{i}() {{}}" for i in range(250))
    out = slice_changed_functions(tmp_path, "x.cs", code, ".cs")
    assert out == number_lines(code)


def test_cli_resolve_profile_applies_profile_fields(tmp_path: Path, monkeypatch):
    store = ProfileStore(tmp_path / "audit_profiles.json")
    store.upsert(Profile(id="alpha", name="Alpha", fields={"repo_path": "C:/repo"}))
    monkeypatch.setattr(cli, "APP_DIR", tmp_path)
    cfg: dict = {"repo_path": "old", "unrelated": 7}
    snap = cli._resolve_profile(cfg, "Alpha")
    assert cfg["repo_path"] == "C:/repo"
    assert cfg["unrelated"] == 7
    assert snap["id"] == "alpha"


def test_generic_script_gate_sets_bench_seed_env(tmp_path: Path):
    bench = tmp_path / "bench.gd"
    bench.write_text("# bench", encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    seen: dict = {}

    def run_cmd(cmd, cwd, env=None):
        seen["env"] = env
        return 0, 'BENCH_OK_JSON:{"median_ms": 12.5}'

    engine = types.SimpleNamespace(
        cfg={"bench_path": str(bench)},
        metrics={"blocks": 0, "benchmark": False, "baseline_ms": None, "latest_ms": None},
        emit_metrics=lambda: None,
        cb=types.SimpleNamespace(log=lambda *a: None, frame=lambda ms: None),
        run_cmd=run_cmd,
        chat_busy=lambda: False,
        _record_gate_point=lambda *a, **k: None,
    )
    passed, artifact = run_generic_script_gate(engine, repo, [], "arm", "", 0.0)
    assert passed is True
    assert seen["env"]["BENCH_SEED"].isdigit()
    assert json.loads(artifact)["metrics"]["median_ms"] == 12.5
