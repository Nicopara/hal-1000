"""Append-only audit ledger in the repo, plus a generated Markdown view (no Qt)."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path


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
        """Append unless (task, commit) is already recorded. Returns True when written."""
        rows = self.entries()
        key = (entry.task, entry.commit)
        if any((row.get("task"), row.get("commit")) == key for row in rows):
            return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(asdict(entry), ensure_ascii=False) + "\n")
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
        self.markdown_path.parent.mkdir(parents=True, exist_ok=True)
        body = self.render_markdown(trend_md=trend_md)
        if trend_md.strip():
            body += "\n" + trend_md.strip() + "\n"
        self.markdown_path.write_text(body, encoding="utf-8")
        return self.markdown_path
