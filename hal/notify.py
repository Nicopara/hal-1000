"""Phone and web notifications via ntfy, and the decisions behind a Windows toast.

No Qt and no dependency: nothing here ever blocks the pipeline, and the window only draws what
this module has already settled.
"""

from __future__ import annotations

import base64
import os
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable, Iterable

DEFAULT_EVENTS = ("CONVERGED", "BLOCKED", "STOPPED", "ERROR")
DEFAULT_BASE_URL = "https://ntfy.sh"
DEFAULT_TITLE = "HAL-1000"


@dataclass
class Notification:
    event: str
    task: str = ""
    detail: str = ""
    verdict: str = ""
    median_ms: float | None = None
    cost_usd: float | None = None
    duration_s: float | None = None


def format_message(note: Notification) -> str:
    parts = [note.event]
    if note.task:
        parts.append(note.task[:60])
    if note.verdict:
        parts.append(note.verdict)
    if note.median_ms is not None:
        parts.append(f"{note.median_ms:.2f} ms")
    if note.cost_usd is not None:
        parts.append(f"${note.cost_usd:.2f}")
    if note.duration_s is not None:
        minutes, seconds = divmod(int(note.duration_s), 60)
        parts.append(f"{minutes}m{seconds:02d}s")
    if note.detail:
        parts.append(note.detail)
    return " · ".join(parts)


def in_quiet_hours(window: str, now: time.struct_time | None = None) -> bool:
    """True when the current local time falls inside ``HH:MM-HH:MM`` (may wrap midnight)."""
    window = (window or "").strip()
    if not window or "-" not in window:
        return False
    try:
        start_text, end_text = [part.strip() for part in window.split("-", 1)]
        start_h, start_m = [int(part) for part in start_text.split(":")]
        end_h, end_m = [int(part) for part in end_text.split(":")]
    except ValueError:
        return False
    current = now or time.localtime()
    minutes = current.tm_hour * 60 + current.tm_min
    start = start_h * 60 + start_m
    end = end_h * 60 + end_m
    if start == end:
        return False
    if start < end:
        return start <= minutes < end
    return minutes >= start or minutes < end


def _header_value(value: str) -> str:
    """ntfy wants ASCII header values; anything else goes out RFC 2047 encoded, as its docs say."""
    try:
        value.encode("ascii")
        return value
    except UnicodeEncodeError:
        return "=?UTF-8?B?" + base64.b64encode(value.encode("utf-8")).decode("ascii") + "?="


def post_ntfy(
    topic: str,
    message: str,
    base_url: str = DEFAULT_BASE_URL,
    title: str = "",
    priority: str = "",
    tags: str = "",
    timeout: float = 5.0,
) -> bool:
    """POST one message. The endpoint is configurable so a self-hosted ntfy with auth also works."""
    base = (base_url or DEFAULT_BASE_URL).strip().rstrip("/")
    url = f"{base}/{urllib.parse.quote(topic)}"
    headers = {"User-Agent": "hal-1000"}
    if title:
        headers["Title"] = _header_value(title)
    if priority:
        headers["Priority"] = _header_value(priority)
    if tags:
        headers["Tags"] = _header_value(tags)
    request = urllib.request.Request(
        url,
        data=message.encode("utf-8"),
        method="POST",
        headers=headers,
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return 200 <= int(getattr(response, "status", 200)) < 300
    except Exception:
        return False


class Notifier:
    def __init__(
        self,
        topic: str,
        quiet_hours: str = "",
        enabled: bool = True,
        sender: Callable[[str, str], bool] | None = None,
        dedupe_seconds: float = 60.0,
        retries: int = 2,
        clock: Callable[[], float] = time.time,
        base_url: str = "",
        title: str = "",
        priority: str = "",
        tags: str = "",
    ):
        self.topic = (topic or os.environ.get("NTFY_TOPIC", "")).strip()
        self.base_url = (base_url or os.environ.get("NTFY_SERVER", "") or DEFAULT_BASE_URL).strip()
        self.title = title
        self.priority = priority
        self.tags = tags
        self.quiet_hours = quiet_hours
        self.enabled = enabled and bool(self.topic)
        self.sender = sender or (
            lambda topic, message: post_ntfy(
                topic,
                message,
                base_url=self.base_url,
                title=self.title,
                priority=self.priority,
                tags=self.tags,
            )
        )
        self.dedupe_seconds = dedupe_seconds
        self.retries = max(0, retries)
        self.clock = clock
        self._last: dict[str, float] = {}

    def should_send(self, note: Notification) -> bool:
        return self.enabled and not in_quiet_hours(self.quiet_hours)

    def send(self, note: Notification) -> bool:
        if not self.should_send(note):
            return False
        message = format_message(note)
        now = self.clock()
        previous = self._last.get(message)
        if previous is not None and now - previous < self.dedupe_seconds:
            return False
        self._last[message] = now
        for attempt in range(self.retries + 1):
            try:
                if self.sender(self.topic, message):
                    return True
            except Exception:
                pass
            if attempt < self.retries:
                time.sleep(0.2)
        return False

    def send_async(self, note: Notification) -> threading.Thread:
        thread = threading.Thread(target=self.send, args=(note,), daemon=True)
        thread.start()
        return thread


# -- Windows toast ------------------------------------------------------------
# The decision layer only. Whether a toast is due is settled here with no Qt, and the window
# hands the ones that are due to its tray icon on the GUI thread.

RUN_OUTCOMES = ("CONVERGED", "BLOCKED", "STOPPED", "ERROR")
END_STATES = ("CONVERGED", "BLOCKED", "STOPPED", "ERROR", "IDLE")
# Group name -> the events it switches on. "run" is what ntfy reports; "review" includes its
# failure, because a review that died is exactly when the reader is waiting somewhere else.
DESKTOP_EVENTS: dict[str, tuple[str, ...]] = {
    "run": RUN_OUTCOMES,
    "queue": ("QUEUE DONE",),
    "audit": ("AUDIT DONE",),
    "review": ("REVIEW DONE", "REVIEW FAILED"),
}
DESKTOP_GROUPS = tuple(DESKTOP_EVENTS)
ATTEMPTED = ("done", "failed", "blocked")
DESKTOP_DEDUPE_SECONDS = 10.0
DESKTOP_TIMEOUT_MS = 10000


def _expand(names) -> frozenset[str]:
    """Group names become their events; anything else is taken as one event name."""
    events: set[str] = set()
    for name in names or DESKTOP_GROUPS:
        key = str(name or "").strip()
        if key:
            events.update(DESKTOP_EVENTS.get(key.lower(), (key.upper(),)))
    return frozenset(events)


def selected_events(cfg: dict) -> frozenset[str]:
    """Event names the config switches on.

    A name is a group ("run", "queue", "audit", "review") or a single event. The list may also be
    one comma-separated string, and an empty setting means every event.
    """
    chosen = (cfg or {}).get("desktop_notify_events", DESKTOP_GROUPS)
    if isinstance(chosen, str):
        chosen = chosen.split(",")
    return _expand(chosen)


def queue_emptied(tasks: list[dict]) -> bool:
    """True when nothing is left that the grinder would still attempt.

    Mirrors the engine's own skips: a task that is done, or switched off, is never waited for.
    """
    for task in tasks or []:
        if task.get("enabled", True) is False:
            continue
        if task.get("status") not in ATTEMPTED:
            return False
    return True


def _task_counts(tasks: list[dict]) -> str:
    statuses = [
        str(task.get("status") or "")
        for task in tasks or []
        if task.get("enabled", True) is not False
    ]
    done = statuses.count("done")
    failed = statuses.count("failed")
    blocked = statuses.count("blocked")
    parts = [f"{done} done"]
    if failed:
        parts.append(f"{failed} failed")
    if blocked:
        parts.append(f"{blocked} blocked")
    left = len(statuses) - done - failed - blocked
    if left:
        parts.append(f"{left} left")
    return ", ".join(parts)


def run_end_note(
    status: str,
    tasks: list[dict],
    metrics: dict | None = None,
    raw_status: str = "",
) -> Notification:
    """One note for the end of a grind.

    The event is the outcome ntfy also reports. When nothing is left to attempt it becomes
    QUEUE DONE instead, so an emptied queue is one toast and never two. ``raw_status`` is the last
    status the engine spoke before ``run()`` folded it into ERROR: a pause keeps its name.
    """
    status = str(status or "ERROR").strip().upper()
    metrics = metrics or {}
    raw = str(raw_status or "").strip().upper()
    detail = _task_counts(tasks)
    if raw and raw not in END_STATES:
        detail = f"{raw} · {detail}"
    event = status
    verdict = ""
    if queue_emptied(tasks):
        event = "QUEUE DONE"
        verdict = status
    return Notification(
        event=event,
        verdict=verdict,
        detail=detail,
        median_ms=metrics.get("latest_ms"),
        cost_usd=metrics.get("spend_usd") or None,
    )


def audit_note(result: dict | None) -> Notification | None:
    """A finished blind audit. None when no audit ran, so a refusal is not announced as a result."""
    if not result:
        return None
    findings = int(result.get("findings", 0) or 0)
    dropped = int(result.get("dropped", 0) or 0)
    if result.get("clean"):
        return Notification(event="AUDIT DONE", detail="clean")
    detail = f"{findings} finding" + ("" if findings == 1 else "s")
    if dropped:
        detail += f", {dropped} dropped as unverifiable"
    return Notification(event="AUDIT DONE", detail=detail)


def review_note(info: dict | None) -> Notification | None:
    """A finished 3-step review; None when the worker came back with nothing to report."""
    info = info or {}
    error = str(info.get("error") or "").strip()
    if error:
        return Notification(event="REVIEW FAILED", detail=error.splitlines()[-1])
    critics = info.get("critics") or []
    if not critics and not str(info.get("text") or "").strip():
        return None
    blocking = sum(1 for item in critics if str(item.get("verdict") or "") == "blocking")
    detail = f"{len(critics)} critique" + ("" if len(critics) == 1 else "s")
    if blocking:
        detail += f", {blocking} blocking"
    return Notification(event="REVIEW DONE", detail=detail)


def toast_kind(event: str) -> str:
    """Which system icon a toast carries: "error", "warning" or "info"."""
    if event in ("ERROR", "REVIEW FAILED"):
        return "error"
    if event in ("BLOCKED", "STOPPED"):
        return "warning"
    return "info"


def split_message(note: Notification) -> tuple[str, str]:
    """(title, body) for a toast: the event names it, the rest explains it."""
    title, _sep, body = format_message(note).partition(" · ")
    return title, body


class DesktopNotifier:
    """Whether a Windows toast is due. It never draws one: ``send`` hands a due note to ``show``.

    Unlike an ntfy POST a toast cannot be retried without being seen twice, so there are no
    retries. ``force`` is the Test button: it ignores the event selection, quiet hours, the
    foreground rule and the dedupe window, never the switch itself.
    """

    def __init__(
        self,
        enabled: bool = True,
        events: frozenset[str] | Iterable[str] = DESKTOP_GROUPS,
        quiet_hours: str = "",
        is_foreground: Callable[[], bool] | None = None,
        dedupe_seconds: float = DESKTOP_DEDUPE_SECONDS,
        clock: Callable[[], float] = time.time,
    ):
        self.enabled = bool(enabled)
        self.events = _expand(events)
        self.quiet_hours = quiet_hours
        self.is_foreground = is_foreground or (lambda: False)
        self.dedupe_seconds = max(0.0, float(dedupe_seconds))
        self.clock = clock
        self._last: dict[str, float] = {}

    def should_send(self, note: Notification, force: bool = False) -> bool:
        if not self.enabled:
            return False
        if force:
            return True
        if note.event not in self.events:
            return False
        if self.is_foreground():
            return False
        return not in_quiet_hours(self.quiet_hours)

    def send(self, note: Notification, show: Callable[[Notification], None], force: bool = False) -> bool:
        if not self.should_send(note, force):
            return False
        message = format_message(note)
        now = self.clock()
        previous = self._last.get(message)
        if not force and previous is not None and now - previous < self.dedupe_seconds:
            return False
        self._last[message] = now
        show(note)
        return True


def desktop_notifier_from_cfg(
    cfg: dict,
    is_foreground: Callable[[], bool] | None = None,
) -> DesktopNotifier:
    """The window's notifier: its own switch, the ntfy quiet hours, and the foreground rule."""
    cfg = cfg or {}
    return DesktopNotifier(
        enabled=bool(cfg.get("desktop_notify", True)),
        events=selected_events(cfg),
        quiet_hours=str(cfg.get("ntfy_quiet_hours", "") or ""),
        is_foreground=is_foreground,
    )
