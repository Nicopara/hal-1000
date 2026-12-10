"""Headless CLI: audit, grind, doctor, ledger (no Qt).

Exit codes are honest: 0 = clean/converged, 1 = defects / stopped / blocked /
a failed check, 2 = operational or configuration error (missing config,
missing queue, unknown profile, invalid repo). Automation can finally trust
``$?`` instead of parsing prose.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config_defaults import merged_config
from .doctor import verify_provider
from .engine import Engine, EngineCallbacks
from .gitutil import changed_files
from .ledger import Ledger
from .power import guards_ok, perform
from .profiles import ProfileStore, apply_to_config
from .specs import format_report, spec_report
from .stacks import format_stacks, load_stacks
from .storage import load_json
from .validation import validate_all

APP_DIR = Path(__file__).resolve().parent.parent

_EXIT_BY_STATUS = {
    "CONVERGED": 0,
    "IDLE": 0,
    "BLOCKED": 1,
    "STOPPED": 1,
    "DIRTY TREE": 1,
    "PAUSED": 1,
    "ERROR": 2,
    "REFUSED": 2,
}


def load_config(path: Path) -> dict:
    """Shared defaults merged under the file; a missing file is an error.

    Corrupt JSON is backed up by ``load_json`` and reported; the CLI then
    refuses with exit 2 rather than silently running on defaults.
    """
    if not path.is_file():
        raise SystemExit(f"config not found: {path}")
    errors: list[str] = []

    def _on_error(message: str) -> None:
        errors.append(message)
        print(message, file=sys.stderr)

    raw = load_json(path, None, on_error=_on_error)
    if errors or not isinstance(raw, dict):
        raise SystemExit(2)
    return merged_config(APP_DIR, raw)


def load_md_specs(cfg: dict) -> dict:
    specs = {
        "invariants_md": "",
        "auditor_md": "",
        "builder_md": "",
        "system_auditor": "",
        "system_builder": "",
        "system_chat": "",
    }
    for key, cfg_key in (
        ("invariants_md", "invariants_md_path"),
        ("auditor_md", "auditor_md_path"),
        ("builder_md", "builder_md_path"),
        ("system_auditor", "system_auditor_path"),
        ("system_builder", "system_builder_path"),
        ("system_chat", "system_chat_path"),
    ):
        raw = str(cfg.get(cfg_key, "") or "").strip()
        if raw and Path(raw).is_file():
            specs[key] = Path(raw).read_text(encoding="utf-8")
    return specs


def _callbacks(quiet: bool = False) -> EngineCallbacks:
    def log(level: str, text: str) -> None:
        if not quiet:
            print(f"[{level}] {text}", flush=True)

    return EngineCallbacks(log=log, status=lambda value: log("status", value))


def _resolve_profile(cfg: dict, name: str) -> dict:
    """Resolve --profile (id or name) into a snapshot, applying its fields to cfg in place."""
    if not name:
        return {}
    profile = ProfileStore(APP_DIR / "audit_profiles.json").get(name)
    if profile is None:
        print(f"profile not found: {name}", file=sys.stderr)
        raise SystemExit(2)
    cfg.update(apply_to_config(profile, cfg))
    return profile.snapshot()


def _load_queue(queue_path: Path) -> list[dict]:
    if not queue_path.is_file():
        print(f"queue not found: {queue_path}", file=sys.stderr)
        raise SystemExit(2)
    errors: list[str] = []

    def _on_error(message: str) -> None:
        errors.append(message)
        print(message, file=sys.stderr)

    tasks = load_json(queue_path, None, on_error=_on_error)
    if errors or not isinstance(tasks, list):
        raise SystemExit(2)
    return tasks


def _engine(args, cfg: dict, mode: str) -> Engine:
    tasks = []
    if mode == "grind":
        tasks = _load_queue(Path(args.queue))
        problems = validate_all(cfg, tasks)
        if problems:
            for problem in problems:
                print(f"REFUSED (validation): {problem}", file=sys.stderr)
            raise SystemExit(2)
    profile = _resolve_profile(cfg, getattr(args, "profile", ""))
    return Engine(
        mode,
        cfg,
        tasks,
        load_md_specs(cfg),
        _callbacks(args.quiet),
        base_dir=APP_DIR,
        profile=profile,
    )


def _exit_for_status(status: str) -> int:
    return _EXIT_BY_STATUS.get(str(status or "").upper(), 2)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hal", description="HAL - Harness for Adversarial Loops")
    parser.add_argument("--config", default=str(APP_DIR / "hal_config.json"))
    parser.add_argument("--quiet", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common(subparser):
        subparser.add_argument("--config", dest="config_sub", default=None)

    audit = sub.add_parser("audit", help="run the blind audit over the allowed folders")
    add_common(audit)
    audit.add_argument("--limit", type=int, default=0, help="cap files (0 = all)")
    audit.add_argument("--profile", default="", help="apply a named audit profile first")

    grind = sub.add_parser("grind", help="run the task queue")
    add_common(grind)
    grind.add_argument("--queue", default=str(APP_DIR / "AUDIT_QUEUE.json"))
    grind.add_argument("--profile", default="", help="apply a named audit profile first")

    doctor = sub.add_parser("doctor", help="verify provider backends")
    add_common(doctor)
    doctor.add_argument("--role", choices=["auditor", "builder", "all"], default="all")

    ledger = sub.add_parser("ledger", help="render the ledger")
    add_common(ledger)
    ledger.add_argument("--render", action="store_true", help="rewrite the Markdown view")

    check = sub.add_parser(
        "check-specs", help="grade the three spec files (see docs/THE_THREE_SPECS.md)"
    )
    add_common(check)

    stacks = sub.add_parser("stacks", help="list the toolchain stacks and refuse the broken ones")
    add_common(stacks)

    mcp = sub.add_parser("mcp", help="serve the MCP control surface on stdin/stdout")
    add_common(mcp)

    code = sub.add_parser("code", help="codemode: run a snippet against the read-only HAL api")
    add_common(code)
    code.add_argument("--workspace", default="", help="state folder the snippet reads")
    code.add_argument("--file", default="", help="read the snippet from this file instead")
    code.add_argument("source", nargs="?", default="", help="inline snippet")

    power = sub.add_parser("power", help="run a guarded power action")
    add_common(power)
    power.add_argument("--action", default="")
    power.add_argument("--dry-run", action="store_true")
    power.add_argument("--force", action="store_true", help="bypass the guards (explicit, logged)")
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0) if isinstance(exc.code, int) else 2

    if args.command == "stacks":
        from .gate_registry import gates

        stacks, problems = load_stacks(APP_DIR, None, {spec.key for spec in gates()})
        print(format_stacks(stacks, problems), flush=True)
        return 0 if not problems else 1

    if args.command == "mcp":
        from .mcp import serve_stdio

        return serve_stdio(APP_DIR)

    if args.command == "code":
        from .mcp import run_code

        source = args.source
        if args.file:
            source = Path(args.file).read_text(encoding="utf-8")
        if not source.strip():
            print("nothing to run: pass a snippet or --file", file=sys.stderr)
            return 2
        outcome = run_code(source, args.workspace or None, APP_DIR)
        print(json.dumps(outcome, ensure_ascii=False, indent=2), flush=True)
        return 0 if outcome["ok"] else 1

    try:
        config_path = getattr(args, "config_sub", None) or args.config
        cfg = load_config(Path(config_path))
    except SystemExit as exc:
        return int(exc.code or 0) if isinstance(exc.code, int) else 2

    if args.command == "check-specs":
        rows = spec_report(cfg)
        print(format_report(rows), flush=True)
        return 0 if all(row["ok"] for row in rows) else 1

    if args.command == "doctor":
        roles = ["auditor", "builder"] if args.role == "all" else [args.role]
        failures = 0
        for role in roles:
            report = verify_provider(cfg, role, Path(cfg.get("repo_path", ".")))
            print(report.summary(), flush=True)
            failures += 0 if report.ok else 1
        return 0 if failures == 0 else 1

    if args.command == "ledger":
        entry = cfg.get("repo_path", ".")
        ledger = Ledger(Path(entry) / "Documentation" / "audit" / "ledger.jsonl")
        if args.render:
            print(f"rendered {ledger.sync_markdown()}")
        for row in ledger.entries():
            print(json.dumps(row, ensure_ascii=False))
        return 0

    if args.command == "power":
        action = args.action or str(cfg.get("power_action", "none"))
        dry_run = args.dry_run or bool(cfg.get("power_dry_run", False))
        if not dry_run and not args.force:
            repo = Path(cfg.get("repo_path", "") or ".")
            dirty = changed_files(repo) if repo.is_dir() else []
            pending = 0
            queue_path = APP_DIR / "AUDIT_QUEUE.json"
            if queue_path.is_file():
                try:
                    rows = json.loads(queue_path.read_text(encoding="utf-8"))
                    pending = sum(
                        1 for row in rows
                        if isinstance(row, dict) and row.get("status") == "pending" and row.get("enabled", True)
                    )
                except (OSError, ValueError):
                    pending = 0
            ok, why = guards_ok(action, active_proc=None, pending_tasks=pending, dirty_files=dirty)
            if not ok:
                print(f"power action refused: {why} (pass --force to bypass, deliberately)", file=sys.stderr)
                return 1
        ok, message = perform(
            action,
            override=str(cfg.get("power_action_command", "")),
            dry_run=dry_run,
        )
        print(message)
        return 0 if ok else 1

    mode = args.command
    repo = Path(cfg.get("repo_path", ""))
    if not repo.is_dir():
        print(f"repo not found: {repo}", file=sys.stderr)
        return 2

    try:
        engine = _engine(args, cfg, mode)
    except SystemExit as exc:
        return int(exc.code or 0) if isinstance(exc.code, int) else 2
    if mode == "audit" and getattr(args, "limit", 0):
        files = engine.collect_folder_files(repo)[: args.limit]
        ok, report = engine.run_blind_audit_on_files(repo, files)
        print(report if not ok else "CLEAN")
        return 0 if ok else 1

    status = engine.run()
    return _exit_for_status(status)
