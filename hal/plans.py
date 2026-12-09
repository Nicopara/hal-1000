"""Per-task implementation plans (no Qt).

A plan is the "how": the three steps, the constraints, what must not change. It belongs to exactly
one queue task, lives beside the app (never in the measured repo, which would dirty the tree the
gates depend on), and is inlined into that task's builder prompt. The global .md specs stay
untouched, so promoting a plan cannot invalidate the audit cache for every other task.
"""

from __future__ import annotations

import time
from pathlib import Path

from .profiles import slugify

PLANS_DIRNAME = "plans"
HISTORY_DIRNAME = "history"
MAX_PLAN_CHARS = 20_000


def plan_slug(title: str, fallback: str = "plan") -> str:
    return slugify(title, fallback)[:60]


class PlanStore:
    """Reads and writes `base_dir/plans/<slug>.md`, keeping one previous version per plan."""

    def __init__(self, base_dir: Path):
        self.base_dir = Path(base_dir)

    def folder(self) -> Path:
        return self.base_dir / PLANS_DIRNAME

    def path_for(self, slug: str) -> Path:
        return self.folder() / f"{plan_slug(slug)}.md"

    def resolve_path(self, slug_or_path: str) -> Path | None:
        raw = str(slug_or_path or "").strip()
        if not raw:
            return None
        candidate = Path(raw)
        if candidate.suffix.lower() == ".md" or candidate.is_absolute():
            if not candidate.is_absolute():
                candidate = self.base_dir / candidate
            return candidate if candidate.is_file() else None
        path = self.path_for(raw)
        return path if path.is_file() else None

    def save(self, slug: str, text: str, archive: bool = True) -> Path:
        path = self.path_for(slug)
        path.parent.mkdir(parents=True, exist_ok=True)
        body = (text or "").strip()
        if archive and path.is_file():
            previous = path.read_text(encoding="utf-8", errors="replace")
            history = self.folder() / HISTORY_DIRNAME
            history.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            (history / f"{path.stem}-{stamp}.md").write_text(previous, encoding="utf-8")
        path.write_text(body + "\n", encoding="utf-8")
        return path

    def load(self, slug_or_path: str, limit: int = MAX_PLAN_CHARS) -> str:
        path = self.resolve_path(slug_or_path)
        if path is None:
            return ""
        try:
            return path.read_text(encoding="utf-8", errors="replace").strip()[:limit]
        except OSError:
            return ""

    def attach(self, task: dict, text: str) -> dict:
        """Write the plan for this task and point the task at it."""
        slug = plan_slug(str(task.get("title") or "plan"))
        path = self.save(slug, text)
        task["plan_path"] = str(path)
        task["plan_slug"] = slug
        return task

    def text_for_task(self, task: dict, limit: int = MAX_PLAN_CHARS) -> str:
        return self.load(str(task.get("plan_path") or ""), limit=limit)
