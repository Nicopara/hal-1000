"""Reviews on disk and spec rewrites from a critique (no Qt).

A finished 3-step review is three critiques and, once the writer turn ends, three proposed spec
files. The drawer needs both after a restart, so the record is plain JSON under the workspace.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from hal.specs_wizard import fact_lines, parse_blocks

# Review critic key -> the specs_wizard kind that writes the same file.
REVIEW_TO_SPEC = {"rubric": "auditor", "contract": "builder", "invariants": "invariants"}
SPEC_TO_REVIEW = {spec: review for review, spec in REVIEW_TO_SPEC.items()}
REVIEW_LIMIT = 50


def review_stamp(now: float | None = None) -> str:
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(now if now is not None else time.time()))


def reviews_dir(root: Path | str) -> Path:
    return Path(root) / "reviews"


def review_file(root: Path | str, stamp: str) -> Path:
    folder = reviews_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{stamp}.json"


def save_review(root: Path | str, record: dict) -> Path:
    """Write one record and keep the newest REVIEW_LIMIT files."""
    stamp = str(record.get("stamp") or review_stamp())
    record = dict(record)
    record["stamp"] = stamp
    target = review_file(root, stamp)
    target.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    files = sorted(reviews_dir(root).glob("*.json"))
    for stale in files[:-REVIEW_LIMIT]:
        try:
            stale.unlink()
        except OSError:
            continue
    return target


def load_review(root: Path | str, stamp: str) -> dict | None:
    try:
        return json.loads(review_file(root, stamp).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load_latest(root: Path | str) -> dict | None:
    folder = reviews_dir(root)
    try:
        files = sorted(folder.glob("*.json"))
    except OSError:
        return None
    if not files:
        return None
    try:
        return json.loads(files[-1].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def build_record(critics: list[dict], rewrites: dict[str, str], merged: str, stamp: str | None = None) -> dict:
    hits = {str(item.get("key", "")): item for item in critics or []}
    rows = []
    for review_key, spec_kind in REVIEW_TO_SPEC.items():
        entry = hits.get(review_key, {})
        rows.append(
            {
                "key": review_key,
                "spec_kind": spec_kind,
                "label": entry.get("label", review_key.upper()),
                "source": entry.get("source", ""),
                "critique": entry.get("text", ""),
                "error": entry.get("error", ""),
                "verdict": entry.get("verdict", "unclear"),
                "markers": list(entry.get("markers", []) or []),
                "seconds": entry.get("seconds", 0.0),
                "rewrite": rewrites.get(review_key, ""),
            }
        )
    return {"stamp": stamp or review_stamp(), "created": time.time(), "merged": merged, "rows": rows}


def build_rewrite_prompt(targets: dict[str, dict], facts: dict, merged: str = "") -> str:
    """One read-only turn that rewrites only the requested specs, in labelled blocks."""
    blocks = []
    for review_key, payload in targets.items():
        spec_kind = REVIEW_TO_SPEC.get(review_key, review_key)
        blocks.append(
            "\n".join(
                [
                    f"=== FILE: {review_key} (write it back as SPEC: {spec_kind}) ===",
                    "CURRENT FILE:",
                    (payload.get("spec") or "(missing)").strip(),
                    "",
                    "CRITIQUE OF THIS FILE:",
                    (payload.get("critique") or "(no critique)").strip(),
                ]
            )
        )
    names = "\n".join(
        f"- `{REVIEW_TO_SPEC.get(key, key)}` for {key}" for key in targets
    )
    return "\n\n".join(
        [
            "You are rewriting Markdown spec files for this repository after an adversarial review. "
            "Keep every rule that still holds, fix what the critique proved wrong, and never invent a "
            "measurement you were not given.",
            "=== FACTS ABOUT THIS REPOSITORY ===\n" + fact_lines(facts),
            ("=== THE MERGED REVIEW ===\n" + merged.strip()) if merged.strip() else "",
            "=== FILES ===\n" + "\n\n".join(blocks),
            "=== WHAT TO RETURN ===\n"
            "Return only labelled blocks, one per file, and nothing else - no introduction, no summary:\n"
            + names
            + "\n\nFormat, exactly:\n"
            "=== SPEC: <name> ===\n"
            "<the full new file, Markdown>\n"
            "=== END ===\n"
            "If a file is already correct, return it unchanged rather than inventing work.",
        ]
    )


def parse_rewrites(reply: str, targets: list[str] | None = None) -> tuple[dict[str, str], list[str]]:
    """Map the agent's spec blocks back to review keys, and report what the reply missed."""
    blocks, errors = parse_blocks(reply)
    rewrites: dict[str, str] = {}
    for spec_kind, body in blocks.items():
        review_key = SPEC_TO_REVIEW.get(spec_kind)
        if review_key is not None:
            rewrites[review_key] = body.strip()
    for review_key in targets or []:
        if review_key not in rewrites:
            errors.append(f"missing block for {review_key}")
    return rewrites, errors
