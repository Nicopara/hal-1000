"""Shared config defaults (no Qt): one source for the UI, CLI and engine.

Previously the defaults lived inside the Qt window class while the headless
CLI had none at all, so a fresh clone without ``hal_config.json`` behaved
differently depending on the entry point. ``default_config`` is that single
source; path-shaped defaults that depend on the install layout are filled
from ``shared_root`` when given.

This module is a leaf on purpose: it imports nothing from the package. The
gate runners (``gate_modes``) read their config helpers from here and the
gate registry imports the runners, so ``DEFAULT_GATE`` has to be *defined*
here rather than imported from the registry - importing it back would close
the cycle ``config_defaults -> gate_registry -> gate_modes -> config_defaults``
and make the whole package unimportable.
"""

from __future__ import annotations

from pathlib import Path

DEFAULT_GATE = "godot_csharp"
DEFAULT_PRESET = "generic"
DEFAULT_THEME = "ad-astra"


def default_config(shared_root: Path | str | None = None) -> dict:
    root = Path(shared_root) if shared_root is not None else Path(__file__).resolve().parent.parent
    return {
        # Generic on purpose: a clone must not boot pointing at the author's machine.
        "repo_path": "",
        "allowed_folders": "Packages, Game, Tools, Documentation",
        "gate_mode": DEFAULT_GATE,
        "prompt_preset": DEFAULT_PRESET,
        "godot_bin": "godot",
        "csproj": "Game.csproj",
        "seeds": "1001,2002,3003",
        "repeats": 3,
        "tour_seconds": 30,
        "tour_warmup": 3,
        "resolution": "1920x1080",
        "target_phase": "",
        "baseline_json": "",
        "bench_path": str(root / "heldout_bench.gd"),
        "builder_model": "",
        "escalation_model": "",
        "auditor_model": "",
        "refuter_models": "",
        "auditor_md_path": str(root / "prompts" / "auditor_refuter.md"),
        "builder_md_path": str(root / "prompts" / "builder_contract.md"),
        "invariants_md_path": str(root / "prompts" / "invariants.md"),
        "system_auditor_path": "",
        "system_builder_path": "",
        "system_chat_path": "",
        "auto_commit": True,
        "keep_logs": 20,
        "dither_open_close": True,
        "draft_specs_after_review": True,
        "intent": "",
        "intent_scope": "",
        "max_rounds": 5,
        "ui_mode": "simple",
        "delta_between_tranches": True,
        "audit_batching": True,
        "audit_chunk_bytes": 200000,
        "audit_chunk_files": 40,
        "audit_max_calls": 120,
        "audit_failure_threshold": 7,
        "audit_cache": True,
        "audit_parallel_chunks": 3,
        "provider_builder": "text",
        "provider_auditor": "text",
        "provider_chat": "acp",
        "agent_command_builder": "",
        "agent_command_auditor": "",
        "agent_command_chat": "",
        "acp_timeout": 300,
        "provider_timeout": 600,
        "provider_retries": 1,
        "ledger_enabled": True,
        "ledger_path": "",
        "gate_history": True,
        "gate_pin_enforce": True,
        "gate_pin_file": "",
        "notify_enabled": True,
        "ntfy_topic": "",
        "ntfy_server": "https://ntfy.sh",
        "ntfy_title": "HAL-1000",
        "ntfy_priority": "",
        "ntfy_tags": "",
        "ntfy_quiet_hours": "23:00-08:00",
        "ntfy_retries": 2,
        "desktop_notify": True,
        "desktop_notify_events": ["run", "queue", "audit", "review"],
        "cargo_bin": "cargo",
        "cargo_bench_bin": "",
        "cargo_manifest": "Cargo.toml",
        "cargo_timeout": 180,
        "power_action": "none",
        "power_action_command": "",
        "power_dry_run": False,
        "sleep_armed": False,
        "sleep_countdown": 60,
        "theme": DEFAULT_THEME,
        "rain_enabled": True,
        "chat_max_turns": 40,
        "chat_stall_seconds": 600,
        "chat_history_digest": True,
        "chat_backend_name": "",
        "capture_dir": "",
        "capture_keep": 100,
        "capture_days": 30,
        "game_window_title": "Godot",
        "whimsy_level": "full",
        "whimsy_mute": False,
        "require_clean_tree": True,
        "diff_scoped_audit": True,
        "full_confirm_pass": False,
        "enable_static_pregate": True,
        "enable_crlf_guard": True,
        "sandbox_worktree": False,
        "pause_between_tasks": False,
        "builder_deny_shell": True,
        "ui_zoom": 1.0,
        "stack_key": "",
    }


def coerce_int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def merged_config(shared_root: Path | str | None = None, overrides: dict | None = None) -> dict:
    cfg = default_config(shared_root)
    if overrides:
        cfg.update(overrides)
    return cfg
