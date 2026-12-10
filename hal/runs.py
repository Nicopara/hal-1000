"""Audit run artifacts (no Qt).

Each completed audit writes `audits/<profile>/<run id>.json` plus a readable `.md` beside the app:
what was audited, against which rubric and model, at which commit, and what came back. Findings are
compared with the previous run of the same profile so a repeat run shows new / carried / resolved
without spending a single extra token.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from .cache import AuditCache, file_digest, identity_salt

RUN_VERSION = 1
SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


def finding_key(finding: dict) -> tuple[str, str, str]:
    """The single finding-identity rule (file, line, title).

    ``chunking.dedupe_findings`` and ``compare_runs`` both use this shape;
    ``pipeline.finding_id`` hashes severity+location+title on top of it.
    """
    file = str(finding.get("file") or "").strip().lower()
    line = finding.get("line_start") or finding.get("line") or ""
    title = " ".join(str(finding.get("title") or "").split()).lower()
    return file, str(line), title


def rubric_digest(rubric: str) -> str:
    return hashlib.sha256((rubric or "").encode("utf-8")).hexdigest()[:16]


def new_run_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


def compare_runs(previous: list[dict], current: list[dict]) -> tuple[list[dict], list[dict]]:
    """Tag current findings new/carried and return the ones that disappeared as resolved."""
    seen = {finding_key(item) for item in previous}
    annotated: list[dict] = []
    for item in current:
        tagged = dict(item)
        tagged["status"] = "carried" if finding_key(item) in seen else "new"
        annotated.append(tagged)
    current_keys = {finding_key(item) for item in current}
    resolved = [dict(item) for item in previous if finding_key(item) not in current_keys]
    for item in resolved:
        item["status"] = "resolved"
    return annotated, resolved


def sort_findings(findings: list[dict]) -> list[dict]:
    return sorted(
        findings,
        key=lambda item: (
            SEVERITY_ORDER.get(str(item.get("severity", "")).upper(), 9),
            str(item.get("file", "")),
            str(item.get("line", "")),
        ),
    )


def resume_cost(
    repo: Path,
    base_dir: Path,
    rubric: str,
    model: str,
    rel_files: list[str],
) -> tuple[int, int]:
    """How much of a run is already paid for: (cached files, files still to audit)."""
    cache = AuditCache(base_dir, identity_salt(rubric or "", model or ""))
    cached = 0
    for rel in rel_files:
        path = Path(repo) / rel
        try:
            digest = file_digest(path)
        except OSError:
            continue
        if cache.get(rel, digest) is not None:
            cached += 1
    return cached, max(len(rel_files) - cached, 0)


class RunStore:
    """Writes and lists run artifacts under `base_dir/audits/<profile slug>/`."""

    def __init__(self, base_dir: Path):
        self.base_dir = Path(base_dir)

    def folder(self, profile_slug: str) -> Path:
        return self.base_dir / "audits" / (profile_slug or "profile")

    def write(self, run: dict) -> Path:
        from .storage import atomic_write_json, atomic_write_text

        slug = str(run.get("profile", {}).get("slug") or "profile")
        run_id = str(run.get("id") or new_run_id())
        folder = self.folder(slug)
        path = folder / f"{run_id}.json"
        payload = dict(run)
        payload["version"] = RUN_VERSION
        atomic_write_json(path, payload)
        atomic_write_text(path.with_suffix(".md"), self._render_markdown(payload))
        return path

    def list(self, profile_slug: str) -> list[dict]:
        folder = self.folder(profile_slug)
        if not folder.is_dir():
            return []
        runs: list[dict] = []
        for path in sorted(folder.glob("*.json"), reverse=True):
            try:
                runs.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                continue
        return runs

    def latest(self, profile_slug: str) -> dict | None:
        runs = self.list(profile_slug)
        return runs[0] if runs else None

    def path_for(self, profile_slug: str, run_id: str) -> Path:
        return self.folder(profile_slug) / f"{run_id}.json"

    def _render_markdown(self, run: dict) -> str:
        findings = run.get("findings") or []
        counts = run.get("counts") or {}
        lines = [
            f"# Audit run {run.get('id', '')} — {run.get('profile', {}).get('name', 'profile')}",
            "",
            f"- Repo: `{run.get('repo', '')}`",
            f"- Commit: `{str(run.get('commit', ''))[:12]}` (branch `{run.get('branch', '')}`)",
            f"- Scope: `{run.get('scope', '')}`",
            f"- Rubric: `{run.get('rubric_digest', '')}` · model `{run.get('model') or 'default'}`",
            f"- Coverage: {run.get('coverage', '')}",
            f"- Findings: {counts.get('total', len(findings))} "
            f"(new {counts.get('new', 0)}, carried {counts.get('carried', 0)}, "
            f"resolved {counts.get('resolved', 0)})",
            f"- Started: {run.get('started_at', '')} · finished: {run.get('finished_at', '')}",
            "",
        ]
        if run.get("aborted"):
            lines.append(f"> Aborted: {run['aborted']}")
            lines.append("")
        if findings:
            lines.extend(["| Status | Severity | File | Line | Finding |", "|---|---|---|---|---|"])
            for item in findings:
                lines.append(
                    f"| {item.get('status', '')} | {item.get('severity', '')} | "
                    f"`{item.get('file', '')}` | {item.get('line', '')} | {item.get('title', '')} |"
                )
        else:
            lines.append("_No findings._")
        lines.append("")
        return "\n".join(lines)
