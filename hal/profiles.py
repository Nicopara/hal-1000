"""Named audit profiles (no Qt).

A profile is a *preset*: repo, folder scope, gate mode, seeds, rubric and model. Activating one
applies it to the app config, so the grind's write jail and gate come from the same values the audit
used. Runs record the snapshot they used, so history stays truthful when a profile is edited later.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

PROFILE_FIELDS = (
    "repo_path",
    "allowed_folders",
    "gate_mode",
    "seeds",
    "auditor_md_path",
    "auditor_model",
)

DEFAULT_FIELDS = {
    "repo_path": "",
    "allowed_folders": "Packages, Game, Tools, Documentation",
    "gate_mode": "godot_csharp",
    "seeds": "1001,2002,3003",
    "auditor_md_path": "",
    "auditor_model": "",
}


def slugify(text: str, fallback: str = "profile") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", str(text or "").strip()).strip("-").lower()
    return cleaned[:48] or fallback


@dataclass
class Profile:
    id: str
    name: str
    fields: dict = field(default_factory=dict)
    created_at: str = ""

    def __post_init__(self) -> None:
        merged = dict(DEFAULT_FIELDS)
        merged.update({key: value for key, value in (self.fields or {}).items() if key in PROFILE_FIELDS})
        self.fields = merged
        if not self.created_at:
            self.created_at = time.strftime("%Y-%m-%dT%H:%M:%S")

    @property
    def slug(self) -> str:
        return slugify(self.name or self.id)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "created_at": self.created_at,
            "fields": dict(self.fields),
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "Profile":
        return cls(
            id=str(payload.get("id") or slugify(payload.get("name", ""))),
            name=str(payload.get("name") or "unnamed"),
            fields=dict(payload.get("fields") or {}),
            created_at=str(payload.get("created_at") or ""),
        )

    def snapshot(self) -> dict:
        """What a run must record: the values it actually used, not the current profile."""
        snap = {key: self.fields.get(key, "") for key in PROFILE_FIELDS}
        snap.update({"id": self.id, "name": self.name, "slug": self.slug})
        return snap


class ProfileStore:
    """JSON list beside the app, tolerant of a hand-edited or missing file."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> list[Profile]:
        if not self.path.is_file():
            return []
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        if isinstance(payload, dict):
            payload = payload.get("profiles") or []
        profiles: list[Profile] = []
        for item in payload if isinstance(payload, list) else []:
            if isinstance(item, dict):
                profiles.append(Profile.from_dict(item))
        return profiles

    def save(self, profiles: list[Profile]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps([profile.to_dict() for profile in profiles], indent=2) + "\n",
            encoding="utf-8",
        )

    def upsert(self, profile: Profile) -> list[Profile]:
        profiles = self.load()
        for index, existing in enumerate(profiles):
            if existing.id == profile.id:
                profiles[index] = profile
                break
        else:
            profiles.append(profile)
        self.save(profiles)
        return profiles

    def delete(self, profile_id: str) -> list[Profile]:
        profiles = [profile for profile in self.load() if profile.id != profile_id]
        self.save(profiles)
        return profiles

    def get(self, key: str) -> Profile | None:
        for profile in self.load():
            if profile.id == key or profile.name.lower() == str(key).lower():
                return profile
        return None

    def ensure_default(self, cfg: dict) -> list[Profile]:
        """Seed a profile from the current config the first time the store is used."""
        profiles = self.load()
        if profiles:
            return profiles
        seed = Profile(
            id=slugify(Path(str(cfg.get("repo_path", "") or "")).name or "default"),
            name=Path(str(cfg.get("repo_path", "") or "")).name or "default",
            fields={key: str(cfg.get(key, DEFAULT_FIELDS[key])) for key in PROFILE_FIELDS},
        )
        self.save([seed])
        return [seed]


def apply_to_config(profile: Profile, cfg: dict) -> dict:
    """Return a config with the profile's fields applied (caller decides whether to persist)."""
    merged = dict(cfg)
    for key in PROFILE_FIELDS:
        merged[key] = profile.fields.get(key, merged.get(key, DEFAULT_FIELDS[key]))
    merged["active_profile_id"] = profile.id
    merged["active_profile_name"] = profile.name
    return merged
