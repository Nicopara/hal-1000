"""Per-window workspace (no Qt).

One app folder holds the code and the shared prompt specs; every window owns the mutable state it
writes: config, queue, profiles, plans, captures, chats, logs, cache and sandboxes. That split is
what lets a second process run beside the first without the two overwriting one queue or one config.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path

MUTABLE_DIRS = ("plans", "captures", "chats", "logs", "cache", "worktrees", "handoff")
LEGACY_FILES = {"companion_config.json": "hal_config.json", "AUDIT_QUEUE.json": "HAL_QUEUE.json"}
WORKSPACES_DIRNAME = "workspaces"


@dataclass(frozen=True)
class Workspace:
    """Where one window reads and writes. `shared_root` is read-only: prompts and code assets."""

    root: Path
    shared_root: Path
    is_sibling: bool = False

    @classmethod
    def main(cls, app_dir: Path) -> "Workspace":
        return cls(root=Path(app_dir), shared_root=Path(app_dir))

    @classmethod
    def sibling(cls, app_dir: Path, slug: str) -> "Workspace":
        app_dir = Path(app_dir)
        return cls(
            root=app_dir / WORKSPACES_DIRNAME / (slug or "sibling"),
            shared_root=app_dir,
            is_sibling=True,
        )

    def ensure(self) -> "Workspace":
        self.root.mkdir(parents=True, exist_ok=True)
        for name in MUTABLE_DIRS:
            (self.root / name).mkdir(parents=True, exist_ok=True)
        self.migrate_legacy()
        return self

    def migrate_legacy(self) -> None:
        """HAL renamed the state files; copy the older names once so settings survive."""
        for legacy, current in LEGACY_FILES.items():
            source, target = self.root / legacy, self.root / current
            if source.is_file() and not target.is_file():
                try:
                    shutil.copy2(source, target)
                except OSError:
                    continue

    # -- shared, read-only from a sibling ----------------------------------
    @property
    def prompts_dir(self) -> Path:
        return self.shared_root / "prompts"

    @property
    def tools_dir(self) -> Path:
        return self.shared_root / "tools"

    # -- per window --------------------------------------------------------
    @property
    def config_file(self) -> Path:
        return self.root / "hal_config.json"

    @property
    def queue_file(self) -> Path:
        return self.root / "HAL_QUEUE.json"

    @property
    def profiles_file(self) -> Path:
        return self.root / "audit_profiles.json"

    @property
    def plans_dir(self) -> Path:
        return self.root / "plans"

    @property
    def captures_dir(self) -> Path:
        return self.root / "captures"

    @property
    def chats_dir(self) -> Path:
        return self.root / "chats"

    @property
    def logs_dir(self) -> Path:
        return self.root / "logs"

    @property
    def cache_dir(self) -> Path:
        return self.root / "cache"

    @property
    def worktrees_dir(self) -> Path:
        return self.root / "worktrees"

    @property
    def handoff_dir(self) -> Path:
        return self.root / "handoff"

    def seed_profile(self, profile: dict) -> Path:
        """Copy one profile into this workspace so a freshly spawned window can apply it on boot."""
        path = self.profiles_file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps([profile], indent=2) + "\n", encoding="utf-8")
        return path

    def describe(self) -> str:
        kind = "sibling" if self.is_sibling else "main"
        return f"{kind} workspace {self.root}"
