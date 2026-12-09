"""Per-task git worktree sandbox (no Qt).

The builder edits a throwaway checkout instead of the user's tree. A green gate commits on the
sandbox branch and merges it back; a failed or stopped task is removed with its branch, so a bad
round can never leave a dirty tree, a half-edited DLL, or a stash to forget about.

One trade-off is deliberate and logged: a fresh worktree has no `.godot` import cache, so the first
Godot tour inside it pays an import. That is why the sandbox is opt-in.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .proc import no_window_flags, resolve_bin

WORKTREES_DIRNAME = "worktrees"
BRANCH_PREFIX = "hal-sandbox"


class SandboxError(RuntimeError):
    pass


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [resolve_bin("git"), *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=False,
        creationflags=no_window_flags(),
    )


def _slug(text: str, fallback: str = "task") -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in str(text or "")).strip("-")
    return (cleaned[:40].lower() or fallback)


class WorktreeSandbox:
    """One task's checkout: create, commit, merge back, remove."""

    def __init__(self, repo: Path, base_dir: Path, slug: str, branch: str = "", base_branch: str = ""):
        self.repo = Path(repo)
        self.base_dir = Path(base_dir)
        self.slug = _slug(slug)
        self.branch = branch or f"{BRANCH_PREFIX}/{self.slug}"
        self.base_branch = base_branch
        self.path = self.base_dir / WORKTREES_DIRNAME / self.slug

    # -- lifecycle ---------------------------------------------------------
    def current_branch(self) -> str:
        if self.base_branch:
            return self.base_branch
        return (_git(self.repo, "rev-parse", "--abbrev-ref", "HEAD").stdout or "").strip()

    def create(self) -> Path:
        if _git(self.repo, "rev-parse", "--git-dir").returncode != 0:
            raise SandboxError(f"{self.repo} is not a git repository")
        self.base_branch = self.current_branch()
        if not self.base_branch or self.base_branch == "HEAD":
            raise SandboxError("cannot sandbox a detached HEAD")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            self.remove(delete_branch=False)
        proc = _git(self.repo, "worktree", "add", "-b", self.branch, str(self.path), self.base_branch)
        if proc.returncode != 0:
            raise SandboxError((proc.stderr or proc.stdout or "git worktree add failed").strip())
        return self.path

    def changed_files(self) -> list[str]:
        proc = _git(self.path, "status", "--porcelain")
        return [line[3:].strip() for line in (proc.stdout or "").splitlines() if line.strip()]

    def commit(self, message: str) -> bool:
        _git(self.path, "add", "-A")
        proc = _git(self.path, "commit", "-m", message)
        return proc.returncode == 0

    def commit_count(self) -> int:
        proc = _git(self.path, "rev-list", "--count", f"{self.base_branch}..{self.branch}")
        try:
            return int((proc.stdout or "0").strip() or 0)
        except ValueError:
            return 0

    def merge_into_base(self) -> tuple[bool, str]:
        if self.commit_count() == 0:
            return True, "no sandbox commits to merge"
        proc = _git(
            self.repo,
            "merge",
            "--no-ff",
            self.branch,
            "-m",
            f"sandbox: merge {self.branch}",
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "merge failed").strip()
            return False, detail
        return True, (proc.stdout or "").strip()

    def remove(self, delete_branch: bool = True) -> None:
        _git(self.repo, "worktree", "remove", "--force", str(self.path))
        if self.path.exists():
            shutil.rmtree(self.path, ignore_errors=True)
        _git(self.repo, "worktree", "prune")
        if delete_branch and self.branch:
            _git(self.repo, "branch", "-D", self.branch)

    def diff_stat(self) -> str:
        proc = _git(self.path, "diff", "--stat", self.base_branch or "HEAD")
        return (proc.stdout or "").strip()


def prune_stale(repo: Path, base_dir: Path) -> list[str]:
    """Remove sandbox worktrees left behind by a crash, keeping branches that hold commits."""
    root = Path(base_dir) / WORKTREES_DIRNAME
    removed: list[str] = []
    if not root.is_dir():
        return removed
    for child in sorted(root.iterdir()):
        if not child.is_dir():
            continue
        branch = f"{BRANCH_PREFIX}/{child.name}"
        count = _git(repo, "rev-list", "--count", f"HEAD..{branch}")
        try:
            has_commits = int((count.stdout or "0").strip() or 0) > 0
        except ValueError:
            has_commits = False
        sandbox = WorktreeSandbox(repo, base_dir, child.name, branch=branch)
        sandbox.remove(delete_branch=not has_commits)
        if has_commits:
            removed.append(f"{child.name} (kept branch {branch})")
        else:
            removed.append(child.name)
    return removed
