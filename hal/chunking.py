"""Package-aware audit chunk planning, finding dedupe and coverage accounting (no Qt)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_MAX_BYTES = 200_000
DEFAULT_MAX_FILES = 40


def package_key(rel: str) -> str:
    parts = rel.replace("\\", "/").split("/")
    if len(parts) >= 3 and parts[0] == "Packages":
        return "/".join(parts[:2])
    return parts[0] if len(parts) > 1 else "."


@dataclass(frozen=True)
class Chunk:
    files: tuple[str, ...]
    size_bytes: int
    group: str


def plan_chunks(
    files: list[str],
    repo: Path,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_files: int = DEFAULT_MAX_FILES,
) -> list[Chunk]:
    """Pack files into chunks, never mixing top-level packages inside one chunk.

    A file larger than the budget gets a chunk of its own rather than being split.
    """
    max_bytes = max(1, int(max_bytes))
    max_files = max(1, int(max_files))
    sizes: dict[str, int] = {}
    for rel in files:
        try:
            sizes[rel] = (Path(repo) / rel).stat().st_size
        except OSError:
            sizes[rel] = 0

    groups: dict[str, list[str]] = {}
    for rel in sorted(files):
        groups.setdefault(package_key(rel), []).append(rel)

    chunks: list[Chunk] = []
    for group in sorted(groups):
        batch: list[str] = []
        batch_bytes = 0
        for rel in groups[group]:
            size = sizes[rel]
            if size >= max_bytes:
                if batch:
                    chunks.append(Chunk(tuple(batch), batch_bytes, group))
                    batch, batch_bytes = [], 0
                chunks.append(Chunk((rel,), size, group))
                continue
            if batch and (batch_bytes + size > max_bytes or len(batch) >= max_files):
                chunks.append(Chunk(tuple(batch), batch_bytes, group))
                batch, batch_bytes = [], 0
            batch.append(rel)
            batch_bytes += size
        if batch:
            chunks.append(Chunk(tuple(batch), batch_bytes, group))
    return chunks


def finding_key(task: dict) -> tuple[str, int, str]:
    file = str(task.get("file") or "").strip().lower()
    line = task.get("line_start") or 0
    try:
        line = int(line)
    except (TypeError, ValueError):
        line = 0
    title = " ".join(str(task.get("title") or "").split()).lower()
    return file, line, title


def dedupe_findings(tasks: list[dict]) -> list[dict]:
    seen: set[tuple[str, int, str]] = set()
    unique: list[dict] = []
    for task in tasks:
        key = finding_key(task)
        if key in seen:
            continue
        seen.add(key)
        unique.append(task)
    return unique


@dataclass
class AuditCoverage:
    total_files: int = 0
    audited_files: int = 0
    cached_files: int = 0
    chunks_total: int = 0
    chunks_done: int = 0
    failed_chunks: int = 0
    calls: int = 0
    dropped: int = 0
    aborted: str = ""

    def summary(self) -> str:
        percent = (self.audited_files / self.total_files * 100.0) if self.total_files else 0.0
        text = (
            f"coverage {self.audited_files}/{self.total_files} files ({percent:.1f}%), "
            f"{self.cached_files} cached, {self.chunks_done}/{self.chunks_total} chunks, "
            f"{self.calls} call(s), {self.failed_chunks} failed, "
            f"{self.dropped} dropped as unverifiable"
        )
        if self.aborted:
            text += f" — aborted: {self.aborted}"
        return text
