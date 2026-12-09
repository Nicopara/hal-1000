"""Two-hop provider verification for the doctor (no Qt)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__
from .providers import command_for

PROBE = "Reply with exactly: OK"


@dataclass
class VerificationReport:
    role: str
    kind: str
    command: list[str]
    ok: bool
    details: dict = field(default_factory=dict)
    error: str = ""

    def summary(self) -> str:
        state = "OK" if self.ok else "FAILED"
        hops = self.details.get("hops")
        hop_text = f" [{ ' -> '.join(hops) }]" if hops else ""
        detail = ", ".join(
            f"{key}={value}" for key, value in self.details.items() if key != "hops"
        )
        text = f"{self.role}/{self.kind} {state}{hop_text}: {detail or 'no details'}"
        if self.error:
            text += f" — {self.error}"
        return text


def _hops(command: list[str]) -> list[str]:
    joined = " ".join(command)
    if "acp_shim" in joined:
        return [f"shim {__version__}", "wrapped CLI"]
    return ["CLI"]


def verify_text(cfg: dict, role: str, cwd: Path) -> VerificationReport:
    from .proc import run_process

    command = command_for(role, cfg)
    started = time.time()
    try:
        rc, out = run_process(command, Path(cwd), stdin_text=PROBE, retries=0)
    except Exception as exc:  # verification must never raise into the UI
        return VerificationReport(role, "text", command, False, error=str(exc))
    duration = round(time.time() - started, 2)
    ok = rc == 0 and bool(out.strip())
    details = {"duration_s": duration, "chars": len(out), "hops": _hops(command)}
    return VerificationReport(role, "text", command, ok, details, "" if ok else out.strip()[:400])


def verify_acp(cfg: dict, role: str, cwd: Path) -> VerificationReport:
    from .acp import AcpClient, AcpError, deny_all

    command = command_for(role, cfg)
    started = time.time()
    client = AcpClient(
        command,
        Path(cwd),
        timeout=float(cfg.get("acp_timeout", 300) or 300),
        policy=deny_all,
    )
    try:
        client.start()
        info = client.initialize()
        session = client.new_session()
        result = client.prompt(session, PROBE)
    except AcpError as exc:
        return VerificationReport(role, "acp", command, False, error=str(exc))
    except Exception as exc:
        return VerificationReport(role, "acp", command, False, error=str(exc))
    finally:
        client.close()
    duration = round(time.time() - started, 2)
    agent = info.get("agentInfo") or {}
    ok = result.stop_reason == "end_turn" and bool(result.text.strip())
    details = {
        "agent": f"{agent.get('name', 'unknown')} {agent.get('version', '')}".strip(),
        "chunks": result.chunks,
        "duration_s": duration,
        "hops": _hops(command),
    }
    return VerificationReport(role, "acp", command, ok, details, "" if ok else "empty reply")


def verify_provider(cfg: dict, role: str, cwd: Path) -> VerificationReport:
    kind = str(cfg.get(f"provider_{role}", "text") or "text").strip().lower()
    if kind == "acp":
        return verify_acp(cfg, role, cwd)
    return verify_text(cfg, role, cwd)
