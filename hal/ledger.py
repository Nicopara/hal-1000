"""Append-only audit ledger in the repo, plus a generated Markdown view (no Qt)."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .storage import append_line, atomic_write_text, jsonl_keys


@dataclass
class LedgerEntry:
    task: str
    commit: str = ""
    severity: str = ""
    mode: str = ""
    verdict: str = ""
    before_ms: float | None = None
    after_ms: float | None = None
    cost_usd: float | None = None
    artifacts: list[str] = field(default_factory=list)
    timestamp: str = field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%S"))


class Ledger:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.markdown_path = self.path.with_suffix(".md")

    def entries(self) -> list[dict]:
        if not self.path.is_file():
            return []
        rows = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return rows

    def append(self, entry: LedgerEntry) -> bool:
        """Append unless (task, commit) is already recorded. Returns True when written.

        Dedupe reads keys only (streamed, cached by mtime/size), so a long
        grind does not rescan the whole ledger per task.
        """
        if (entry.task, entry.commit) in jsonl_keys(self.path, ("task", "commit")):
            return False
        append_line(self.path, json.dumps(asdict(entry), ensure_ascii=False))
        return True

    def render_markdown(self, trend_md: str = "") -> str:
        rows = self.entries()
        lines = [
            "# Companion audit ledger",
            "",
            "| When | Task | Commit | Verdict | Before ms | After ms | Severity |",
            "|---|---|---|---|---|---|---|",
        ]
        for row in rows:
            lines.append(
                "| {timestamp} | {task} | {commit} | {verdict} | {before} | {after} | {severity} |".format(
                    timestamp=row.get("timestamp", ""),
                    task=str(row.get("task", ""))[:80].replace("|", "/"),
                    commit=str(row.get("commit", ""))[:12],
                    verdict=row.get("verdict", ""),
                    before=row.get("before_ms", ""),
                    after=row.get("after_ms", ""),
                    severity=row.get("severity", ""),
                )
            )
        return "\n".join(lines) + "\n"

    def sync_markdown(self, trend_md: str = "") -> Path:
        body = self.render_markdown(trend_md=trend_md)
        if trend_md.strip():
            body += "\n" + trend_md.strip() + "\n"
        atomic_write_text(self.markdown_path, body)
        return self.markdown_path
