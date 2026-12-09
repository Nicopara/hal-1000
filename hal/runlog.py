"""Per-run logs and Markdown summaries with retention (no Qt).

Kept in the HAL app dir, never in the audited repo: writing there would dirty the git
tree that the pre-flight depends on.
"""

from __future__ import annotations

import time
from pathlib import Path


class RunLog:
    def __init__(self, base_dir: Path, mode: str, repo: Path, keep: int = 20):
        self.base_dir = Path(base_dir)
        self.mode = mode
        self.repo = Path(repo)
        self.keep = max(1, int(keep))
        self.started = time.time()
        self.stamp = time.strftime("%Y%m%d-%H%M%S")
        self.log_path = self.base_dir / "logs" / f"run-{self.stamp}.log"
        self.summary_path = self.base_dir / "summaries" / f"run-{self.stamp}.md"
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.summary_path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, level: str, text: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        with self.log_path.open("a", encoding="utf-8") as handle:
            for line in str(text).splitlines() or [""]:
                handle.write(f"{stamp} [{level}] {line}\n")

    def finish(self, status: str, metrics: dict, tasks: list[dict]) -> None:
        duration = time.time() - self.started
        minutes, seconds = divmod(int(duration), 60)
        rows = "\n".join(
            f"| {idx + 1} | {str(task.get('title', 'untitled'))[:60]} | "
            f"{task.get('severity', '')} | {task.get('status', '')} |"
            for idx, task in enumerate(tasks)
        )
        summary = (
            f"# Companion run {self.stamp}\n\n"
            f"- Mode: `{self.mode}`\n"
            f"- Repo: `{self.repo}`\n"
            f"- Status: **{status}**\n"
            f"- Duration: {minutes}m {seconds}s\n"
            f"- Round: {metrics.get('round', 'n/a')}\n"
            f"- Baseline / latest: {metrics.get('baseline_ms')} ms / {metrics.get('latest_ms')} ms\n"
            f"- Bugs found / fixed: {metrics.get('bugs_found', 0)} / {metrics.get('bugs_fixed', 0)}\n"
            f"- Gate blocks: {metrics.get('blocks', 0)}\n"
            f"- Comments stripped: {metrics.get('comments_stripped', 0)}\n"
            f"- Log: `{self.log_path.name}`\n\n"
        )
        if rows:
            summary += "| # | Task | Severity | Status |\n|---|---|---|---|\n" + rows + "\n"
        self.summary_path.write_text(summary, encoding="utf-8")
        self._prune(self.log_path.parent, "run-*.log")
        self._prune(self.summary_path.parent, "run-*.md")

    def _prune(self, folder: Path, pattern: str) -> None:
        files = sorted(folder.glob(pattern))
        for stale in files[: -self.keep]:
            try:
                stale.unlink()
            except OSError:
                pass
