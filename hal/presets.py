"""Prompt presets: the .md specs a toolchain ships with (no Qt).

`presets/<name>/` holds the shipped specs; `prompts/` holds the working copies the app edits. A preset
is only ever written into `prompts/` when doing so cannot destroy work: missing files are filled in, and
a folder that is still a byte-for-byte copy of another preset is switched wholesale. The executable
bundles only the generic preset, so a download carries no Godot/C# assumptions.
"""

from __future__ import annotations

import shutil
from pathlib import Path

DEFAULT_PRESET = "generic"


def presets_root(app_dir: Path | str) -> Path:
    return Path(app_dir) / "presets"


def available(presets_dir: Path | str) -> list[str]:
    root = Path(presets_dir)
    if not root.is_dir():
        return []
    return sorted(path.name for path in root.iterdir() if path.is_dir())


def preset_files(presets_dir: Path | str, name: str) -> list[Path]:
    folder = Path(presets_dir) / (name or DEFAULT_PRESET)
    if not folder.is_dir():
        return []
    return sorted(path for path in folder.glob("*.md") if path.is_file())


def preset_names(presets_dir: Path | str, name: str) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in preset_files(presets_dir, name)}


def matching_preset(presets_dir: Path | str, prompts_dir: Path | str) -> str:
    """Which preset `prompts/` is an exact copy of, or '' once any file has been edited.

    "" and "no files" both mean 'safe to write'; an edited folder means 'hands off'.
    """
    target = Path(prompts_dir)
    files = sorted(path for path in target.glob("*.md") if path.is_file())
    if not files:
        return ""
    for name in available(presets_dir):
        expected = preset_names(presets_dir, name)
        if files and all(expected.get(path.name) == path.read_bytes() for path in files):
            return name
    return ""


def apply_preset(presets_dir: Path | str, prompts_dir: Path | str, name: str) -> list[str]:
    """Copy one preset over the working prompts folder. Callers must know that is lossless."""
    target = Path(prompts_dir)
    target.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for source in preset_files(presets_dir, name):
        destination = target / source.name
        try:
            shutil.copy2(source, destination)
        except OSError:
            continue
        written.append(source.name)
    return written


def ensure_prompts(presets_dir: Path | str, prompts_dir: Path | str, name: str = DEFAULT_PRESET) -> list[str]:
    """Fill in only the preset files that are missing; never overwrite an existing spec.

    The old all-or-nothing version skipped the whole preset as soon as one file existed, which is how a
    folder ended up with a rubric and no invariants.
    """
    target = Path(prompts_dir)
    target.mkdir(parents=True, exist_ok=True)
    chosen = name if preset_files(presets_dir, name) else DEFAULT_PRESET
    written: list[str] = []
    for source in preset_files(presets_dir, chosen):
        destination = target / source.name
        if destination.exists():
            continue
        try:
            shutil.copy2(source, destination)
        except OSError:
            continue
        written.append(source.name)
    return written
