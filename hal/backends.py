"""Chat backend discovery: probe candidates and keep the first that actually answers.

Vendors retire auth tiers and exhaust quotas without warning, so a hardcoded agent command is a
latent outage. Candidates are probed with a real ACP handshake and one tiny prompt, and the winner
is remembered until the user re-probes.
"""

from __future__ import annotations

import shutil
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .acp import AcpError, AcpSession, deny_all
from .proc import split_command

PROBE_PROMPT = "Reply with the single word READY."
PROBE_STALL_SECONDS = 20.0
PROBE_MAX_SECONDS = 75.0


@dataclass
class Backend:
    name: str
    command: list[str]
    kind: str = "acp"  # "acp" for a native agent, "shim" for a wrapped text CLI
    supports_images: bool = False
    note: str = ""
    detail: dict = field(default_factory=dict)

    def label(self) -> str:
        suffix = " +vision" if self.supports_images else ""
        return f"{self.name} ({self.kind}{suffix})"


def _shim_command(inner: list[str]) -> list[str]:
    return [sys.executable, "-m", "hal.acp_shim", "--", *inner]


def detect_candidates(cfg: dict) -> list[Backend]:
    """Ordered candidates: an explicit command always wins, then anything installed."""
    candidates: list[Backend] = []
    explicit = str(cfg.get("agent_command_chat", "") or "").strip()
    if explicit:
        candidates.append(
            Backend(
                name="configured",
                command=split_command(explicit),
                kind="acp",
                # An explicit ACP agent is the only path that can carry image blocks.
                supports_images=True,
                note="agent_command_chat",
            )
        )

    agy = shutil.which("agy")
    if agy:
        candidates.append(
            Backend(
                name="antigravity",
                command=[agy, "acp"],
                kind="acp",
                supports_images=True,
                note="Antigravity ACP (Gemini models); accepts flat image blocks",
            )
        )

    gemini = shutil.which("gemini")
    if gemini:
        candidates.append(
            Backend(
                name="gemini",
                command=[gemini, "--acp"],
                kind="acp",
                supports_images=True,
                note="native ACP; needs a working credential (API key, not the retired OAuth tier)",
            )
        )

    codex = shutil.which("codex")
    if codex:
        candidates.append(
            Backend(
                name="codex",
                command=_shim_command(
                    [codex, "exec", "--skip-git-repo-check", "-s", "read-only", "-"]
                ),
                kind="shim",
                supports_images=False,
                note="text via shim (codex -i can see images, but not through ACP)",
            )
        )

    vibe = shutil.which("vibe")
    if vibe:
        candidates.append(
            Backend(
                name="vibe",
                command=_shim_command([vibe, "-p", "--trust", "--output", "text"]),
                kind="shim",
                supports_images=False,
                note="text-only shim over the Vibe CLI",
            )
        )
    return candidates


def probe_backend(
    backend: Backend,
    cwd: Path,
    log: Callable[[str, str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    stall_seconds: float = PROBE_STALL_SECONDS,
    max_seconds: float = PROBE_MAX_SECONDS,
) -> tuple[bool, str]:
    """True only if the candidate completes a handshake and answers one prompt."""
    emit = log or (lambda _level, _text: None)
    started = time.time()
    session = AcpSession(
        backend.command,
        Path(cwd),
        timeout=stall_seconds,
        log=emit,
        should_stop=should_stop,
        policy=deny_all,
        max_seconds=max_seconds,
    )
    try:
        session.start()
        result = session.prompt(PROBE_PROMPT)
    except AcpError as exc:
        return False, str(exc).strip().splitlines()[0][:200]
    except Exception as exc:  # a broken shim can raise anything
        return False, f"{exc.__class__.__name__}: {exc}"[:200]
    finally:
        session.close()
    elapsed = time.time() - started
    if result.stop_reason != "end_turn":
        return False, f"stop_reason={result.stop_reason} after {elapsed:.1f}s"
    if not result.text.strip():
        return False, f"empty reply after {elapsed:.1f}s"
    return True, f"answered in {elapsed:.1f}s"


def resolve_chat_backend(
    cfg: dict,
    cwd: Path,
    log: Callable[[str, str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    force: bool = False,
) -> tuple[Backend | None, list[tuple[str, bool, str]]]:
    """Return the first candidate that answers, plus the full probe report.

    A remembered winner is trusted without spending a prompt; ``force`` re-probes everything.
    """
    emit = log or (lambda _level, _text: None)
    candidates = detect_candidates(cfg)
    if not candidates:
        emit("err", "No chat backend available: install vibe, codex or gemini, or set a command.")
        return None, []

    remembered = str(cfg.get("chat_backend_name", "") or "").strip()
    if remembered and not force:
        for candidate in candidates:
            if candidate.name == remembered:
                emit("sys", f"chat backend: {candidate.label()} (remembered)")
                return candidate, []

    report: list[tuple[str, bool, str]] = []
    for candidate in candidates:
        if should_stop and should_stop():
            break
        ok, reason = probe_backend(candidate, cwd, log=emit, should_stop=should_stop)
        report.append((candidate.name, ok, reason))
        emit("ok" if ok else "warn", f"chat probe {candidate.name}: {'ready' if ok else reason}")
        if ok:
            cfg["chat_backend_name"] = candidate.name
            emit("ok", f"chat backend selected: {candidate.label()}")
            return candidate, report
    emit("err", "No chat backend answered. Fix a credential, or set agent_command_chat.")
    return None, report
