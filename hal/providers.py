"""Provider layer: text CLIs and ACP agents behind one call (no Qt).

Model selection is threaded through every transport. Where a transport
genuinely cannot honour it (a fixed ``agent_command_*``, an ACP agent with
no model knob), the call logs a loud warning and records
``meta["model_ignored"]`` — a refuter panel that silently grades with one
model three times is worse than no panel at all, and HAL says so out loud.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .integrity import protected_roots
from .proc import passthrough_from_config, provider_env, run_process, split_command

Update = Callable[[str, str], None]

# Tools disabled for read-only text roles. ``bash`` covers shell execution on
# the Vibe CLI; file tools cover read/write. The builder (the only role that
# may write) keeps the default tool set inside the engine's write jail.
READONLY_DISABLED_TOOLS = ("read_file", "bash", "write_file", "edit_file")


def _warn(log, message: str) -> None:
    if log is not None:
        log("warn", message)


@dataclass
class ProviderResult:
    text: str = ""
    rc: int = 0
    cost_usd: float | None = None
    duration_s: float = 0.0
    transport_failed: bool = False
    meta: dict = field(default_factory=dict)


def vibe_text_command(role: str, cfg: dict, model: str | None = None) -> list[str]:
    effective = model or (str(cfg.get("auditor_model", "") or "").strip() if role == "auditor" else "")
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
        if effective:
            cmd.extend(["--model", effective])
        return cmd
    if role == "chat":
        # Chat is read-only by construction (the ACP path enforces it with a
        # permission policy); the text path must not silently become an
        # auto-approved editor. Disable write/shell tools and cap the price.
        cmd = [
            "vibe", "-p", "--trust",
            "--max-turns", "12", "--max-price", "1.50", "--time-limit", "300",
            "--output", "text",
        ]
        for tool in READONLY_DISABLED_TOOLS:
            cmd.extend(["--disabled-tools", tool])
        if effective:
            cmd.extend(["--model", effective])
        return cmd
    cmd = [
        "vibe", "-p", "--trust", "--auto-approve",
        "--max-turns", "12", "--max-price", "1.50", "--time-limit", "300",
        "--output", "text",
    ]
    if effective:
        cmd.extend(["--model", effective])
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
    on_proc: Callable[[object], None] | None = None,
) -> ProviderResult:
    started = time.time()
    raw_command = str(cfg.get(f"agent_command_{role}", "") or "").strip()
    meta: dict = {}
    if model and raw_command:
        meta["model_ignored"] = "fixed agent command cannot select a model"
        _warn(
            log,
            f"provider {role}: model {model!r} requested but agent_command_{role} is fixed; "
            "the panel member will run whatever that command runs.",
        )
    timeout = float(cfg.get("provider_timeout", 600) or 600)
    # The child gets the allowlisted provider environment (its own API keys and
    # endpoints, nothing else), plus whatever the user opted in to.
    env = provider_env(passthrough=passthrough_from_config(cfg))
    for attempt in range(1 + max(0, int(cfg.get("provider_retries", 1) or 0))):
        rc, out = run_process(
            command_for(role, cfg, model),
            Path(cwd),
            stdin_text=prompt,
            env=env,
            retries=0,
            log=log,
            should_stop=should_stop,
            on_proc=on_proc,
            timeout_s=timeout,
            provider_env_flag=True,
        )
        transport_failed = rc in (126, 127) and not out.strip()
        if not transport_failed or attempt >= int(cfg.get("provider_retries", 1) or 0):
            return ProviderResult(
                text=out, rc=rc, duration_s=time.time() - started,
                transport_failed=transport_failed, meta=meta,
            )
        _warn(log, f"provider {role} transport failure (rc={rc}); retrying once.")
    return ProviderResult(text=out, rc=rc, duration_s=time.time() - started, meta=meta)


def run_acp(
    role: str,
    prompt: str,
    cwd: Path,
    cfg: dict,
    log: Callable[[str, str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    on_update: Update | None = None,
    model: str | None = None,
) -> ProviderResult:
    from .acp import (
        AcpClient,
        AcpError,
        allow_all,
        deny_all,
        make_builder_policy,
        make_readonly_policy,
    )

    started = time.time()
    meta: dict = {}
    repo = Path(cwd)
    if model:
        meta["model_ignored"] = "ACP transport has no model-selection knob in HAL"
        _warn(
            log,
            f"provider {role}: model {model!r} requested but the ACP transport cannot select models; "
            "expect a degenerate panel if several models were configured.",
        )
    deny_shell = bool(cfg.get("builder_deny_shell", True))
    # App code, prompt specs, the stack catalog and the gate pins are never
    # tool targets, whichever side of the repo boundary they sit on.
    deny_roots = protected_roots(cfg, repo=repo)
    if role == "auditor":
        policy = deny_all
    elif role == "chat":
        policy = make_readonly_policy(repo, deny_roots=deny_roots)
    elif deny_shell:
        folders = [p.strip().replace("\\", "/").strip("/") for p in str(cfg.get("allowed_folders", "") or "").split(",") if p.strip()]
        policy = make_builder_policy(repo, allowed_folders=folders, deny_roots=deny_roots)
    else:
        policy = allow_all
    client = AcpClient(
        command_for(role, cfg, model),
        repo,
        timeout=float(cfg.get("acp_timeout", 300) or 300),
        log=log,
        should_stop=should_stop,
        policy=policy,
        env=provider_env(passthrough=passthrough_from_config(cfg)),
        max_seconds=float(cfg.get("provider_timeout", 600) or 600),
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
            meta={**meta, "agent": info, "stop_reason": result.stop_reason, "chunks": result.chunks},
        )
    except AcpError as exc:
        return ProviderResult(
            text=str(exc), rc=1, duration_s=time.time() - started,
            transport_failed=True, meta={**meta, "error": str(exc)},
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
    on_proc: Callable[[object], None] | None = None,
) -> ProviderResult:
    kind = str(cfg.get(f"provider_{role}", "text") or "text").strip().lower()
    if kind == "acp":
        return run_acp(role, prompt, cwd, cfg, log=log, should_stop=should_stop, on_update=on_update, model=model)
    return run_text(role, prompt, cwd, cfg, log=log, should_stop=should_stop, model=model, on_proc=on_proc)


class ScriptedProvider:
    """Deterministic provider for tests: replays responses and records prompts."""

    def __init__(self, responses: list[str]):
        self.responses = list(responses)
        self.prompts: list[str] = []

    def __call__(self, prompt: str, **_kwargs) -> ProviderResult:
        self.prompts.append(prompt)
        text = self.responses.pop(0) if self.responses else ""
        return ProviderResult(text=text, rc=0)
