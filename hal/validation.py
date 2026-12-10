"""Up-front validation of queue tasks and gate config (no Qt).

A malformed queue used to fail mid-grind — after earlier tasks had already
committed — because the engine indexed ``task['title']`` / ``task['details']``
deep inside the loop. Validation collects every problem first and refuses
before a single file is edited.
"""

from __future__ import annotations

from .config_defaults import coerce_int
from .gate_registry import DEFAULT_GATE, gate_spec


def validate_tasks(tasks) -> list[str]:
    problems: list[str] = []
    if not isinstance(tasks, list):
        return ["queue must be a list of tasks"]
    seen_ids: set[str] = set()
    for index, task in enumerate(tasks):
        label = f"task #{index + 1}"
        if not isinstance(task, dict):
            problems.append(f"{label}: not an object")
            continue
        title = str(task.get("title") or "").strip()
        details = str(task.get("details") or "").strip()
        if task.get("enabled", True) is False and not title and not details:
            continue
        if not title:
            problems.append(f"{label}: missing title")
        if not details:
            problems.append(f"{label} ({title or '?'}): missing details — the builder would get an empty task")
        task_id = str(task.get("id") or "").strip()
        if task_id:
            if task_id in seen_ids:
                problems.append(f"{label}: duplicate id {task_id!r}")
            seen_ids.add(task_id)
        depends = task.get("depends_on") or []
        if depends and not isinstance(depends, list):
            problems.append(f"{label}: depends_on must be a list")
    return problems


def dependency_problems(tasks: list[dict]) -> list[str]:
    """``depends_on`` entries that name no queued task (id or title)."""
    names: set[str] = set()
    for task in tasks:
        if isinstance(task, dict):
            for key in ("id", "title"):
                value = str(task.get(key) or "").strip()
                if value:
                    names.add(value)
    problems: list[str] = []
    for index, task in enumerate(tasks):
        if not isinstance(task, dict):
            continue
        for dep in task.get("depends_on") or []:
            dep_text = str(dep).strip()
            if dep_text and dep_text not in names:
                problems.append(
                    f"task #{index + 1} ({task.get('title', '?')}): depends_on {dep_text!r} matches no queued task"
                )
    return problems


def validate_gate_config(cfg: dict) -> list[str]:
    problems: list[str] = []
    gate_mode = str(cfg.get("gate_mode", DEFAULT_GATE) or DEFAULT_GATE)
    spec = gate_spec(gate_mode)
    if spec is None:
        problems.append(f"unknown gate_mode {gate_mode!r}: pick one registered in Setup & Gate")
    elif spec.run is None:
        problems.append(f"gate_mode {gate_mode!r} has no runner")
    seeds_raw = str(cfg.get("seeds", "") or "").strip()
    if seeds_raw:
        try:
            seeds = [int(part.strip()) for part in seeds_raw.split(",") if part.strip()]
        except ValueError:
            problems.append(f"seeds {seeds_raw!r} must be comma-separated integers")
        else:
            if not seeds:
                problems.append("seeds is empty: the median gate needs at least one seed")
    for key, label in (("repeats", "repeats"), ("tour_seconds", "tour_seconds"), ("max_rounds", "max_rounds")):
        if coerce_int(cfg.get(key), 0) <= 0 and str(cfg.get(key, "") or "").strip() != "":
            problems.append(f"{label} must be a positive integer")
    return problems


def validate_all(cfg: dict, tasks: list[dict]) -> list[str]:
    return validate_gate_config(cfg) + validate_tasks(tasks) + dependency_problems(tasks)
