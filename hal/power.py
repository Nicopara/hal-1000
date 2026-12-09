"""Guarded power actions: sleep, lock, hibernate or shut down when a run ends (no Qt).

Hibernation is disabled on this machine, so SetSuspendState performs a real S3 sleep. A
``power_action_command`` override wins over the built-in commands, and ``--dry-run`` logs the
command instead of running it.
"""

from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

from .proc import no_window_flags

ACTIONS = ("sleep", "lock", "hibernate", "shutdown", "none")


def action_command(action: str, override: str = "") -> list[str] | None:
    if override.strip():
        return shlex.split(override)
    action = (action or "none").strip().lower()
    if action == "sleep":
        return ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"]
    if action == "lock":
        return ["rundll32.exe", "user32.dll,LockWorkStation"]
    if action == "hibernate":
        return ["shutdown", "/h"]
    if action == "shutdown":
        return ["shutdown", "/s", "/t", "0"]
    return None


def guards_ok(
    action: str,
    *,
    active_proc: object | None,
    pending_tasks: int,
    dirty_files: list[str] | None,
) -> tuple[bool, str]:
    if (action or "none").lower() == "none":
        return False, "power_action is none"
    if action.lower() not in ACTIONS:
        return False, f"unknown power_action '{action}'"
    if active_proc is not None:
        return False, "a child process is still running"
    if pending_tasks > 0:
        return False, f"{pending_tasks} task(s) still pending"
    if dirty_files:
        return False, f"working tree has {len(dirty_files)} uncommitted path(s)"
    return True, ""


def perform(
    action: str,
    *,
    override: str = "",
    dry_run: bool = False,
    runner=None,
) -> tuple[bool, str]:
    command = action_command(action, override)
    if command is None:
        return False, "power_action is none"
    if dry_run:
        return True, "dry-run: would run " + " ".join(command)
    try:
        (runner or subprocess.run)(
            command, check=False, creationflags=no_window_flags()
        )
    except Exception as exc:
        return False, f"failed to run {' '.join(command)}: {exc}"
    return True, "ran " + " ".join(command)
