"""Provider layer: text CLIs and ACP agents behind one call (no Qt)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .proc import run_process, split_command

Update = Callable[[str, str], None]


@dataclass
class ProviderResult:
    text: str = ""
    rc: int = 0
    cost_usd: float | None = None
    duration_s: float = 0.0
    transport_failed: bool = False
    meta: dict = field(default_factory=dict)


def vibe_text_command(role: str, cfg: dict, model: str | None = None) -> list[str]:
    if role == "auditor":
        # The agent TOML declares no tools; these flags are belt-and-braces if it is missing.
        # "grep" is not a Vibe tool name (it warns and matches nothing); bash is.
        cmd = [
            "vibe", "-p", "--trust",
            "--agent", "hal-adversarial-auditor",
            "--disabled-tools", "read_file",
            "--disabled-tools", "bash",
            "--max-turns", "4", "--output", "text",
        ]
        if cfg.get("auditor_model"):
            cmd.extend(["--model", cfg["auditor_model"]])
        return cmd
    cmd = [
        "vibe", "-p", "--trust", "--auto-approve",
        "--max-turns", "12", "--max-price", "1.50", "--time-limit", "300",
        "--output", "text",
    ]
    if model:
        cmd.extend(["--model", model])
    return cmd


def command_for(role: str, cfg: dict, model: str | None = None) -> list[str]:
    raw = str(cfg.get(f"agent_command_{role}", "") or "").strip()
    if raw:
        return split_command(raw)
    return vibe_text_command(role, cfg, model)


def run_text(
    role: str,
    prompt: str,
    cwd: Path,
    cfg: dict,
    log: Callable[[str, str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    model: str | None = None,
) -> ProviderResult:
    started = time.time()
    rc, out = run_process(
        command_for(role, cfg, model),
        Path(cwd),
        stdin_text=prompt,
        retries=int(cfg.get("provider_retries", 1) or 0),
        log=log,
        should_stop=should_stop,
    )
    return ProviderResult(text=out, rc=rc, duration_s=time.time() - started)


def run_acp(
    role: str,
    prompt: str,
    cwd: Path,
    cfg: dict,
    log: Callable[[str, str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    on_update: Update | None = None,
) -> ProviderResult:
    from .acp import AcpClient, AcpError, allow_all, deny_all, sandboxed_builder_policy

    started = time.time()
    deny_shell = bool(cfg.get("builder_deny_shell", True))
    if role == "auditor":
        policy = deny_all
    elif deny_shell:
        policy = sandboxed_builder_policy
    else:
        policy = allow_all
    client = AcpClient(
        command_for(role, cfg),
        Path(cwd),
        timeout=float(cfg.get("acp_timeout", 300) or 300),
        log=log,
        should_stop=should_stop,
        policy=policy,
    )
    try:
        client.start()
        info = client.initialize()
        session = client.new_session()
        result = client.prompt(session, prompt, on_update=on_update)
        return ProviderResult(
            text=result.text,
            rc=0 if result.stop_reason == "end_turn" else 1,
            duration_s=time.time() - started,
            meta={"agent": info, "stop_reason": result.stop_reason, "chunks": result.chunks},
        )
    except AcpError as exc:
        return ProviderResult(
            text=str(exc), rc=1, duration_s=time.time() - started, meta={"error": str(exc)}
        )
    finally:
        client.close()


def run_agent(
    role: str,
    prompt: str,
    cwd: Path,
    cfg: dict,
    log: Callable[[str, str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    on_update: Update | None = None,
    model: str | None = None,
) -> ProviderResult:
    kind = str(cfg.get(f"provider_{role}", "text") or "text").strip().lower()
    if kind == "acp":
        return run_acp(role, prompt, cwd, cfg, log=log, should_stop=should_stop, on_update=on_update)
    return run_text(role, prompt, cwd, cfg, log=log, should_stop=should_stop, model=model)


class ScriptedProvider:
    """Deterministic provider for tests: replays responses and records prompts."""

    def __init__(self, responses: list[str]):
        self.responses = list(responses)
        self.prompts: list[str] = []

    def __call__(self, prompt: str, **_kwargs) -> ProviderResult:
        self.prompts.append(prompt)
        text = self.responses.pop(0) if self.responses else ""
        return ProviderResult(text=text, rc=0)
