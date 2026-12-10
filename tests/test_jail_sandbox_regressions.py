"""Regressions for the sandbox/jail audit findings:

- Engine.run_agent must run the builder (and auditors) in the caller's tree
  (the sandbox worktree), not cfg's repo_path (the base repo).
- Stop must reach a silent text-provider child via on_proc -> active_proc.
- Jail revert must actually remove untracked outside-scope files/dirs
  (`git checkout --` cannot touch them; they need `git clean`).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import hal.providers as providers
from hal.chat import ChatThread
from hal.engine import Engine, EngineCallbacks
from hal.providers import ProviderResult


def _engine(tmp_path: Path, **cfg_overrides) -> Engine:
    cfg = {"repo_path": str(tmp_path / "base"), "gate_pin_file": str(tmp_path / "pins.json")}
    cfg.update(cfg_overrides)
    return Engine(
        "grind",
        cfg,
        [],
        {"builder_md": "", "auditor_md": "", "invariants_md": ""},
        EngineCallbacks(log=lambda level, text: None),
        base_dir=tmp_path / "app",
    )


def test_run_agent_honours_caller_repo_and_wires_on_proc(tmp_path: Path, monkeypatch):
    seen: dict = {}

    def fake_run_agent(*args, **kwargs):
        seen["args"] = args
        seen["kwargs"] = kwargs
        return ProviderResult(text="", rc=0)

    monkeypatch.setattr("hal.engine.run_provider_agent", fake_run_agent)
    engine = _engine(tmp_path)
    worktree = tmp_path / "worktree"

    engine.run_agent("builder", "prompt", repo=worktree)
    assert seen["args"][2] == worktree  # cwd positional
    assert seen["kwargs"]["on_proc"] == engine._set_active_proc

    engine.run_agent("builder", "prompt")
    assert seen["args"][2] == tmp_path / "base"  # default: cfg repo_path


def test_text_provider_forwards_on_proc(tmp_path: Path, monkeypatch):
    seen: dict = {}

    def fake_run_process(*args, **kwargs):
        seen.update(kwargs)
        return 0, "ok"

    monkeypatch.setattr(providers, "run_process", fake_run_process)
    def sentinel(proc: object) -> None:
        pass

    providers.run_agent(
        "builder", "prompt", tmp_path, {"agent_command_builder": "whatever --flag"}, on_proc=sentinel
    )
    assert seen["on_proc"] is sentinel


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args], cwd=str(repo), check=True, capture_output=True, text=True
    )


def test_jail_revert_removes_untracked_outside_scope_edits(tmp_path: Path):
    repo = tmp_path / "repo"
    (repo / "Game").mkdir(parents=True)
    (repo / "Outside").mkdir()
    _git(repo, "init")
    (repo / "Game" / "Game.cs").write_text("inside v1\n", encoding="utf-8")
    (repo / "Outside" / "keep.cs").write_text("outside v1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", "init")

    # Builder goes outside the allowed "Game" folder: edits a tracked file,
    # creates a new untracked file, and creates a whole untracked directory.
    (repo / "Outside" / "keep.cs").write_text("tampered\n", encoding="utf-8")
    (repo / "Outside" / "new.cs").write_text("sneaked\n", encoding="utf-8")
    (repo / "EvilDir").mkdir()
    (repo / "EvilDir" / "x.cs").write_text("sneaked\n", encoding="utf-8")
    (repo / "Game" / "Game.cs").write_text("inside v2\n", encoding="utf-8")

    engine = _engine(tmp_path)
    # get_changed_entries must preserve the leading space on ' M Game/Game.cs'.
    entries = engine.get_changed_entries(repo)
    assert {f for _s, f in entries} == {"Game/Game.cs", "Outside/keep.cs", "Outside/new.cs", "EvilDir/"}

    rows = engine._dirty_paths_with_sources(repo)
    breaks = [(s, p, src) for s, p, src in rows if not (p == "Game" or p.startswith("Game/"))]
    assert {p for _s, p, _src in breaks} == {"Outside/keep.cs", "Outside/new.cs", "EvilDir/"}

    remaining = engine._revert_jail_breaks(repo, breaks)
    assert remaining == []
    assert (repo / "Outside" / "keep.cs").read_text(encoding="utf-8") == "outside v1\n"
    assert not (repo / "Outside" / "new.cs").exists()
    assert not (repo / "EvilDir").exists()
    # In-scope work is untouched by the revert.
    assert (repo / "Game" / "Game.cs").read_text(encoding="utf-8") == "inside v2\n"


def test_jail_revert_catches_staged_add_and_rename_from_outside(tmp_path: Path):
    repo = tmp_path / "repo"
    (repo / "Game").mkdir(parents=True)
    (repo / "Outside").mkdir()
    _git(repo, "init")
    (repo / "Game" / "Game.cs").write_text("inside v1\n", encoding="utf-8")
    (repo / "Outside" / "secret.cs").write_text("outside v1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", "init")

    # Builder stages a new outside file and moves an outside file into Game/.
    (repo / "Outside" / "staged_new.cs").write_text("sneaked\n", encoding="utf-8")
    _git(repo, "add", "Outside/staged_new.cs")
    _git(repo, "mv", "Outside/secret.cs", "Game/secret.cs")

    engine = _engine(tmp_path)
    rows = engine._dirty_paths_with_sources(repo)
    in_jail = lambda p: p == "Game" or p.startswith("Game/")
    breaks = [(s, p, src) for s, p, src in rows if not in_jail(p) or (src and not in_jail(src))]
    assert len(breaks) == 2

    remaining = engine._revert_jail_breaks(repo, breaks)
    assert remaining == []
    assert not (repo / "Outside" / "staged_new.cs").exists()
    assert not (repo / "Game" / "secret.cs").exists()
    assert (repo / "Outside" / "secret.cs").read_text(encoding="utf-8") == "outside v1\n"


def test_tree_snapshot_preserves_leading_space_on_first_modified_file(tmp_path: Path):
    repo = tmp_path / "repo"
    (repo / "Game").mkdir(parents=True)
    _git(repo, "init")
    (repo / "Game" / "Game.cs").write_text("v1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", "init")

    (repo / "Game" / "Game.cs").write_text("v2\n", encoding="utf-8")
    snap = ChatThread(repo).tree_snapshot()
    assert list(snap) == ["Game/Game.cs"]
    assert not snap["Game/Game.cs"].endswith(":")  # real sha256 digest, not empty


def test_auto_commit_failure_warns_instead_of_claiming_committed(tmp_path: Path, monkeypatch):
    import hal.engine as engine_mod

    repo = tmp_path / "repo"
    (repo / "Game").mkdir(parents=True)
    _git(repo, "init")
    (repo / "Game" / "Game.cs").write_text("v1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", "init")

    logs: list[tuple[str, str]] = []
    engine = Engine(
        "grind",
        {
            "repo_path": str(repo),
            "allowed_folders": "Game",
            "auto_commit": True,
            "gate_pin_enforce": False,
            "notify_enabled": False,
            "power_action": "none",
        },
        [{"id": "t1", "title": "Tune hot loop", "details": "do work"}],
        {"builder_md": "", "auditor_md": "", "invariants_md": ""},
        EngineCallbacks(log=lambda level, text: logs.append((level, text))),
        base_dir=tmp_path / "app",
    )

    def fake_agent(role, prompt, cwd, cfg, **kwargs):
        if role == "builder":
            (Path(cwd) / "Game" / "Game.cs").write_text("v2\n", encoding="utf-8")
            return ProviderResult(text="done", rc=0)
        return ProviderResult(text="CLEAN", rc=0)

    monkeypatch.setattr(engine_mod, "run_provider_agent", fake_agent)
    monkeypatch.setattr(engine, "run_verification_gate", lambda *a, **kw: (True, "{}"))
    real_git_result = engine_mod.git_result

    def failing_commit(r, *args, **kwargs):
        if args and args[0] == "commit":
            return subprocess.CompletedProcess(["git", *args], 128, "", "Author identity unknown")
        return real_git_result(r, *args, **kwargs)

    monkeypatch.setattr(engine_mod, "git_result", failing_commit)
    engine.run()

    assert not any("Checkpoint committed" in msg for _lvl, msg in logs)
    assert any(
        lvl == "warn" and "Checkpoint commit failed" in msg and "Author identity unknown" in msg
        for lvl, msg in logs
    )
