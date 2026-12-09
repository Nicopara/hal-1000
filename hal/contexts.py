"""One live workspace's state, so a single window can hold several (no Qt).

The window used to be the state: ``self.cfg`` and ``self.ws`` were the only workspace it knew. A
context owns everything that belongs to one workspace, so switching means swapping the context and
repainting, while workers in the hidden one keep running against their own cfg and paths.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from hal.workspace import Workspace


@dataclass
class WorkspaceContext:
    ws: Workspace
    cfg: dict = field(default_factory=dict)
    profiles: object | None = None
    runs: object | None = None
    chat_session: object | None = None
    chat_thread: object | None = None
    worker: object | None = None
    chat_worker: object | None = None
    three_step_worker: object | None = None
    spec_wizard: object | None = None
    rewrite_worker: object | None = None
    logs: list[str] = field(default_factory=list)
    drawer_open: bool = False
    review: dict | None = None
    pending: int = 0

    @property
    def key(self) -> str:
        return str(self.ws.root)

    @property
    def label(self) -> str:
        return "HAL-1000" if not self.ws.is_sibling else self.ws.root.name

    def busy(self) -> list[str]:
        """What is running here, by the names the window uses in the log."""
        running: list[str] = []
        for name, attribute in (
            ("audit", "worker"),
            ("chat", "chat_worker"),
            ("3-step review", "three_step_worker"),
            ("spec draft", "spec_wizard"),
            ("rewrite", "rewrite_worker"),
        ):
            job = getattr(self, attribute, None)
            if job is not None and getattr(job, "isRunning", lambda: True)():
                running.append(name)
        return running

    def review_file(self, stamp: str) -> Path:
        folder = self.ws.root / "reviews"
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"{stamp}.json"
