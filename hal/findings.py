"""Findings contract: strict JSON, repair, markdown fallback, evidence verification."""
import json
import re
from pathlib import Path


FINDING_SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW")
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)
_EVIDENCE_LINE_PREFIX_RE = re.compile(r"^\s*\d+:\s?")
# Vibe writes these to stderr, and our runner merges stderr into stdout so a failed run still
# explains itself. They are transport noise, not model output: leaving them in makes a real "CLEAN"
# fail an equality check and fall through to the markdown parser, which then invents a bogus finding.
_NOISE_PREFIXES = (
    "Reading API keys from the system keyring",
    "MCP server ",
    "Tool call denied:",
    "Stopped: ",
    "Settings in this session's overrides",
)


def strip_transport_noise(text: str) -> str:
    """Drop CLI chatter so the reply is exactly what the model said."""
    kept = [line for line in str(text or "").splitlines() if not line.strip().startswith(_NOISE_PREFIXES)]
    return "\n".join(kept).strip()


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def extract_json_block(raw: str):
    """Parse the JSON payload of a model reply, tolerating fences and trailing commas.

    Only fenced blocks or a reply that *begins* with JSON are considered, so array literals in
    quoted code (``new float[512]``) are never mistaken for the findings payload.
    """
    stripped = raw.strip()
    candidates = [m.group(1).strip() for m in _FENCE_RE.finditer(raw)]
    if stripped.startswith(("[", "{")):
        candidates.append(stripped)
    for candidate in candidates:
        texts = [candidate]
        for opener, closer in (("[", "]"), ("{", "}")):
            start = candidate.find(opener)
            end = candidate.rfind(closer)
            if start != -1 and end > start:
                texts.append(candidate[start : end + 1])
        for text in texts:
            for attempt in (text, re.sub(r",\s*([}\]])", r"\1", text)):
                try:
                    payload = json.loads(attempt)
                except (json.JSONDecodeError, ValueError):
                    continue
                if isinstance(payload, list):
                    if all(isinstance(item, dict) for item in payload):
                        return payload
                    continue
                if isinstance(payload, dict):
                    return payload
    return None


def _task_from_json(item: dict) -> dict | None:
    if not isinstance(item, dict):
        return None
    title = str(item.get("title") or "").strip()
    file = str(item.get("file") or "").strip()
    if not title and not file:
        return None
    severity = str(item.get("severity") or "MEDIUM").upper()
    if severity not in FINDING_SEVERITIES:
        severity = "MEDIUM"
    line_start = item.get("line_start")
    line_end = item.get("line_end")
    line_start = int(line_start) if str(line_start).strip().isdigit() else None
    line_end = int(line_end) if str(line_end).strip().isdigit() else None
    evidence = str(item.get("evidence") or "").strip()
    failure_mode = str(item.get("failure_mode") or item.get("cost") or "").strip()
    fix = str(item.get("fix") or "").strip()
    location = f"{file}:L{line_start}" if file and line_start else file
    if line_end and line_start and line_end != line_start:
        location = f"{file}:L{line_start}-L{line_end}"
    details = "\n".join(
        part
        for part in (
            title,
            f"LOCATION: {location}" if location else "",
            f"EVIDENCE:\n{evidence}" if evidence else "",
            f"FAILURE MODE: {failure_mode}" if failure_mode else "",
            f"FIX: {fix}" if fix else "",
        )
        if part
    )
    return {
        "severity": severity,
        "title": title or "Audit Finding",
        "location": location,
        "details": details,
        "status": "pending",
        "file": file,
        "line_start": line_start,
        "line_end": line_end,
        "evidence": evidence,
        "failure_mode": failure_mode,
        "fix": fix,
    }


_MD_LABEL_RE = re.compile(r"^(SEVERITY|TITLE|LOCATION|VERBATIM|COST|FAILURE MODE|FIX):", re.M)


def _markdown_field(block: str, label: str) -> str:
    """Read a markdown finding field, stopping at the next label so VERBATIM can span lines."""
    match = re.search(rf"^{label}:\s*", block, re.M | re.I)
    if not match:
        return ""
    rest = block[match.end() :]
    stop = _MD_LABEL_RE.search(rest)
    value = rest[: stop.start()] if stop else rest
    return value.strip()


def _task_from_markdown(block: str) -> dict:
    sev = "MEDIUM"
    title = "Audit Finding"
    loc = ""
    evidence = ""
    failure_mode = ""
    fix = ""
    m_sev = re.search(r"SEVERITY:\s*(CRITICAL|HIGH|MEDIUM|LOW)", block, re.I)
    if m_sev:
        sev = m_sev.group(1).upper()
    m_title = re.search(r"TITLE:\s*(.+)", block)
    if m_title:
        title = m_title.group(1).strip()
    elif block.startswith("### "):
        title = block.splitlines()[0].lstrip("# ").strip()
    m_loc = re.search(r"LOCATION:\s*(.+)", block)
    if m_loc:
        loc = m_loc.group(1).strip()
    for label, key in (("VERBATIM", "evidence"), ("COST", "failure_mode"), ("FIX", "fix")):
        value = _markdown_field(block, label)
        if value:
            if key == "evidence":
                evidence = value
            elif key == "failure_mode":
                failure_mode = value
            else:
                fix = value
    file = ""
    line_start = None
    line_end = None
    m_file = re.match(r"(.+?):L(\d+)(?:-L?(\d+))?\b", loc)
    if m_file:
        file = m_file.group(1).strip()
        line_start = int(m_file.group(2))
        line_end = int(m_file.group(3)) if m_file.group(3) else line_start
    return {
        "severity": sev,
        "title": title,
        "location": loc,
        "details": block,
        "status": "pending",
        "file": file,
        "line_start": line_start,
        "line_end": line_end,
        "evidence": evidence,
        "failure_mode": failure_mode,
        "fix": fix,
    }


def verify_finding(repo: Path, task: dict) -> tuple[bool, str]:
    """Check a finding's quoted evidence against the source it claims to quote.

    The auditor reads comment-stripped, line-numbered code, so leading ``123:`` prefixes are
    stripped before matching. Anything unverifiable is dropped rather than queued.
    """
    evidence = (task.get("evidence") or "").strip()
    if not evidence:
        return False, "no evidence quoted"
    file = (task.get("file") or "").strip()
    if not file:
        return False, "no file given"
    root = repo.resolve()
    candidate = (root / file).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return False, "path escapes repo"
    if not candidate.is_file():
        return False, "file missing"
    source = candidate.read_text(encoding="utf-8", errors="replace")
    quoted_lines = [
        _EVIDENCE_LINE_PREFIX_RE.sub("", line) for line in evidence.splitlines() if line.strip()
    ]
    quoted = _normalize_ws(" ".join(quoted_lines))
    if not quoted:
        return False, "no evidence quoted"
    if quoted not in _normalize_ws(source):
        return False, "evidence not found in file"
    line_start = task.get("line_start")
    line_end = task.get("line_end")
    total = len(source.splitlines())
    if line_start and line_start > total:
        return False, "line range out of bounds"
    if line_end and line_end > total:
        return False, "line range out of bounds"
    return True, ""


def tasks_from_text(text: str) -> list[dict]:
    """Turn a reviewer answer into queue tasks (structured labels win, prose becomes one task).

    Chat answers are free-form, so this never drops content: when the answer carries
    SEVERITY/TITLE/LOCATION/FIX labels each labelled block becomes a task, otherwise the whole
    answer becomes one task whose details are the answer itself.
    """
    raw = strip_transport_noise(text or "").strip()
    if not raw:
        return []
    blocks = [block.strip() for block in raw.split("---FINDING---") if block.strip()]
    if len(blocks) <= 1 and "### " in raw:
        blocks = [block.strip() for block in re.split(r"(?=^### )", raw, flags=re.M) if block.strip()]
    labelled = [
        block
        for block in blocks
        if re.search(r"^(SEVERITY|TITLE|LOCATION|VERBATIM|COST|FAILURE MODE|FIX):", block, re.M | re.I)
    ]
    if labelled:
        return [_task_from_markdown(block) for block in labelled]
    first = raw.splitlines()[0].strip().lstrip("# ").strip()
    return [
        {
            "severity": "HIGH",
            "title": (first[:80] or "Chat task"),
            "location": "",
            "details": raw,
            "status": "pending",
        }
    ]


def parse_findings_report(raw_report: str, repo: Path | None = None) -> tuple[list[dict], dict]:
    """Parse an auditor reply into queued tasks, reporting which format was used and what was dropped."""
    raw_report = strip_transport_noise(raw_report)
    if raw_report.strip() == "CLEAN":
        return [], {"format": "clean", "dropped": 0, "reasons": []}

    tasks: list[dict] = []
    fmt = "markdown"
    payload = extract_json_block(raw_report)
    if isinstance(payload, dict) and isinstance(payload.get("findings"), list):
        payload = payload["findings"]
    raw_malformed = 0
    if isinstance(payload, list):
        fmt = "json"
        for item in payload:
            task = _task_from_json(item)
            if task is not None:
                tasks.append(task)
            else:
                raw_malformed += 1
    else:
        blocks = [b.strip() for b in raw_report.split("---FINDING---") if b.strip()]
        if len(blocks) <= 1 and "### " in raw_report:
            blocks = [b.strip() for b in re.split(r"(?=^### )", raw_report, flags=re.M) if b.strip()]
        tasks = [_task_from_markdown(block) for block in blocks]

    dropped_reasons: list[str] = [f"?: malformed JSON finding item dropped"] * raw_malformed
    kept: list[dict] = []
    for task in tasks:
        if repo is None:
            kept.append(task)
            continue
        ok, reason = verify_finding(repo, task)
        if ok:
            kept.append(task)
        else:
            dropped_reasons.append(f"{task.get('file') or '?'}: {reason}")
    return kept, {"format": fmt, "dropped": len(dropped_reasons), "reasons": dropped_reasons}


def parse_findings(raw_report: str, repo: Path | None = None) -> list[dict]:
    tasks, _meta = parse_findings_report(raw_report, repo)
    return tasks
