"""Worktree sandbox: isolate a task, merge only on green, clean up either way."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from hal.sandbox import SandboxError, WorktreeSandbox, prune_stale


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(repo), check=True, capture_output=True, text=True)


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "Game").mkdir()
    (repo / "Game" / "A.cs").write_text("class A {}\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "init")
    return repo


def test_create_copies_the_base_branch(tmp_path):
    repo = _repo(tmp_path)
    sandbox = WorktreeSandbox(repo, tmp_path / "app", "Task One")
    path = sandbox.create()
    try:
        assert path.is_dir()
        assert (path / "Game" / "A.cs").is_file()
        assert sandbox.current_branch() == "main"
        assert sandbox.changed_files() == []
    finally:
        sandbox.remove()


def test_edits_stay_inside_the_sandbox_until_merge(tmp_path):
    repo = _repo(tmp_path)
    sandbox = WorktreeSandbox(repo, tmp_path / "app", "t1")
    path = sandbox.create()
    try:
        (path / "Game" / "A.cs").write_text("class A { int x; }\n", encoding="utf-8")
        assert sandbox.changed_files() == ["Game/A.cs"]
        assert (repo / "Game" / "A.cs").read_text(encoding="utf-8") == "class A {}\n"

        assert sandbox.commit("hal-opt: t1") is True
        assert sandbox.commit_count() == 1
        ok, detail = sandbox.merge_into_base()
        assert ok, detail
        assert "int x" in (repo / "Game" / "A.cs").read_text(encoding="utf-8")
    finally:
        sandbox.remove()


def test_remove_without_commits_deletes_the_branch(tmp_path):
    repo = _repo(tmp_path)
    sandbox = WorktreeSandbox(repo, tmp_path / "app", "t2")
    sandbox.create()
    (sandbox.path / "Game" / "A.cs").write_text("broken\n", encoding="utf-8")
    sandbox.remove()
    assert not sandbox.path.exists()
    branches = subprocess.run(
        ["git", "branch", "--list"], cwd=str(repo), capture_output=True, text=True, check=True
    ).stdout
    assert "hal-sandbox/t2" not in branches
    assert (repo / "Game" / "A.cs").read_text(encoding="utf-8") == "class A {}\n"


def test_merge_reports_no_commits_as_success(tmp_path):
    repo = _repo(tmp_path)
    sandbox = WorktreeSandbox(repo, tmp_path / "app", "t3")
    sandbox.create()
    try:
        assert sandbox.commit_count() == 0
        assert sandbox.merge_into_base() == (True, "no sandbox commits to merge")
    finally:
        sandbox.remove()


def test_non_git_directory_is_rejected(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(SandboxError):
        WorktreeSandbox(plain, tmp_path / "app", "x").create()


def test_prune_stale_removes_leftover_worktrees(tmp_path):
    repo = _repo(tmp_path)
    app = tmp_path / "app"
    sandbox = WorktreeSandbox(repo, app, "stale")
    sandbox.create()
    assert sandbox.path.exists()

    removed = prune_stale(repo, app)
    assert removed == ["stale"]
    assert not sandbox.path.exists()

    assert prune_stale(repo, tmp_path / "nowhere") == []


# --- engine wiring --------------------------------------------------------


def _engine(tmp_path, cfg=None):
    from hal.engine import Engine, EngineCallbacks

    base = {"repo_path": str(tmp_path / "repo"), "sandbox_worktree": True}
    base.update(cfg or {})
    return Engine(
        "grind",
        base,
        [],
        {"builder_md": "", "auditor_md": "", "invariants_md": ""},
        EngineCallbacks(),
        base_dir=tmp_path / "app",
    )


def test_engine_refuses_to_fall_back_when_the_repo_is_not_git(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    logs = []
    engine = _engine(tmp_path)
    engine.cb.log = lambda level, text: logs.append((level, text))
    assert engine._open_sandbox(repo, {"id": "t1", "title": "A task"}) is None
    assert any("refusing to edit your tree" in text for _level, text in logs)


def test_engine_opens_a_sandbox_beside_the_app(tmp_path):
    repo = _repo(tmp_path)
    engine = _engine(tmp_path)
    sandbox = engine._open_sandbox(repo, {"id": "t1", "title": "A task"})
    try:
        assert sandbox is not None
        assert sandbox.path.parent == tmp_path / "app" / "worktrees"
        assert sandbox.path.is_dir()
    finally:
        if sandbox:
            sandbox.remove()


def test_pause_due_only_when_switched_on_and_work_remains(tmp_path):
    engine = _engine(tmp_path, {"pause_between_tasks": True})
    engine.tasks = [{"status": "done"}, {"status": "done"}, {"status": "pending"}]
    assert engine._pause_due(1) == [{"status": "pending"}]
    assert engine._pause_due(2) == []
    engine.cfg["pause_between_tasks"] = False
    assert engine._pause_due(0) == []


def test_pause_due_ignores_failed_tasks_as_remaining_work(tmp_path):
    engine = _engine(tmp_path, {"pause_between_tasks": True})
    engine.tasks = [{"status": "done"}, {"status": "failed"}]
    assert engine._pause_due(0) == [{"status": "failed"}]
