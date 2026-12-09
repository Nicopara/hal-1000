"""Synthesised UI sounds (no Qt import, no audio assets).

The clips are generated from sine waves with an exponential decay and written to a temp directory on
first use, so the repo carries code instead of WAVs. Playback lives in the Qt layer; this module only
knows how to make the files and what they are called.
"""

from __future__ import annotations

import math
import struct
import tempfile
import wave
from pathlib import Path

SAMPLE_RATE = 44_100
DEFAULT_VOLUME = 0.2

# Short plucks, pitched by control group so a click tells you which cluster you hit.
CLIPS: dict[str, list[tuple[float, float]]] = {
    "context": [(392.0, 0.10)],          # G4
    "vision": [(523.25, 0.10)],          # C5
    "send": [(659.25, 0.12)],            # E5
    "chime": [(523.25, 0.10), (659.25, 0.10), (783.99, 0.16)],
    "error": [(196.0, 0.12), (146.83, 0.18)],
}


def _samples_for(notes: list[tuple[float, float]], decay: float = 12.0) -> list[int]:
    samples: list[int] = []
    for frequency, duration in notes:
        count = int(SAMPLE_RATE * duration)
        for index in range(count):
            envelope = math.exp(-decay * index / max(count, 1))
            # A quiet second harmonic keeps it from sounding like a test tone.
            value = math.sin(2 * math.pi * frequency * index / SAMPLE_RATE)
            value += 0.25 * math.sin(4 * math.pi * frequency * index / SAMPLE_RATE)
            samples.append(int(max(-1.0, min(1.0, value * envelope * 0.6)) * 32767))
    return samples


def write_clip(path: Path, notes: list[tuple[float, float]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(b"".join(struct.pack("<h", value) for value in _samples_for(notes)))
    return path


def build_bank(directory: Path | None = None) -> dict[str, Path]:
    """Write every clip once and return name → path."""
    target = Path(directory) if directory else Path(tempfile.mkdtemp(prefix="hal-sounds-"))
    return {name: write_clip(target / f"{name}.wav", notes) for name, notes in CLIPS.items()}


class SoundBank:
    """Lazy QSoundEffect player. Silent no-op when audio is unavailable."""

    def __init__(self, directory: Path | None = None, volume: float = DEFAULT_VOLUME):
        self._directory = directory
        self.volume = float(volume)
        self.enabled = True
        self._effects: dict[str, object] = {}
        self._paths: dict[str, Path] = {}
        self.failed_reason = ""

    def _ensure(self) -> bool:
        if self._effects:
            return True
        if self.failed_reason:
            return False
        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtMultimedia import QSoundEffect
        except Exception as exc:  # QtMultimedia missing or no audio backend
            self.failed_reason = f"{exc.__class__.__name__}: {exc}"
            return False
        try:
            self._paths = build_bank(self._directory)
            for name, path in self._paths.items():
                effect = QSoundEffect()
                effect.setSource(QUrl.fromLocalFile(str(path)))
                effect.setVolume(self.volume)
                self._effects[name] = effect
        except Exception as exc:
            self.failed_reason = f"{exc.__class__.__name__}: {exc}"
            return False
        return True

    def play(self, kind: str) -> bool:
        if not self.enabled or kind not in CLIPS:
            return False
        if not self._ensure():
            return False
        effect = self._effects.get(kind)
        if effect is None:
            return False
        try:
            effect.play()
        except Exception as exc:
            self.failed_reason = f"{exc.__class__.__name__}: {exc}"
            return False
        return True

    def clip_paths(self) -> dict[str, Path]:
        return dict(self._paths)
