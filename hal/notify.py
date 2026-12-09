"""Phone and web notifications via ntfy (no Qt, no dependency, never blocks the pipeline)."""

from __future__ import annotations

import base64
import os
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable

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
