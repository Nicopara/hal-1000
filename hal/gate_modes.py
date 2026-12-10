"""The gate runners, one per toolchain (Qt-free).

A runner takes the engine because a gate needs its config, metrics and callbacks; the engine keeps only
dispatch. Adding a toolchain is a runner here plus a GateSpec in gate_registry - no engine edit.

All three runners finish through ``_finish_gate`` so metric bookkeeping,
trend recording and the trusted artifact stay identical; a runner only
decides how the measurement happens. The generic-script gate fails closed:
no bench configured, or a bench that reports no metrics, is a failed gate —
never a pass without measurement.
"""

from __future__ import annotations

import json
import re
import secrets
from pathlib import Path

from .config_defaults import coerce_int
from .gates import parse_seeds, run_cargo_gate, run_gate, validate_metric_data
from .proc import child_env


def _cfg_int(engine, key: str, default: int) -> int:
    return coerce_int(engine.cfg.get(key), default)


def _cfg_str(engine, key: str, default: str = "") -> str:
    value = engine.cfg.get(key)
    return str(value).strip() if value is not None else default


def _baseline_file(engine) -> Path | None:
    raw = _cfg_str(engine, "baseline_json")
    return Path(raw).resolve() if raw else None


def _finish_gate(engine, repo, arm_tag, task_title, gate_mode, passed, summary, latest_mtime):
    """Book a gate attempt and shape its return value (shared by all runners)."""
    engine.metrics["benchmark"] = False
    engine.emit_metrics()
    ms = 0.0
    try:
        ms = float(summary.get("median_ms") or 0.0)
    except (TypeError, ValueError, AttributeError):
        ms = 0.0
    if ms > 0:
        if engine.metrics.get("baseline_ms") is None:
            engine.metrics["baseline_ms"] = ms
        engine.metrics["latest_ms"] = ms
        engine.cb.frame(ms)
        engine.emit_metrics()
    target = str(summary.get("target_phase", "") if isinstance(summary, dict) else "")
    if not passed:
        engine.metrics["blocks"] = int(engine.metrics.get("blocks", 0) or 0) + 1
        engine.emit_metrics()
        engine._record_gate_point(
            repo, arm=arm_tag, gate_mode=gate_mode, passed=False, summary=summary,
            target_phase=target, task_title=task_title,
        )
        return False, json.dumps(summary, indent=2)[-2500:]

    trusted_artifact = {
        "gate_mode": gate_mode,
        "arm": summary.get("arm", arm_tag) if isinstance(summary, dict) else arm_tag,
        "passed": True,
        "latest_edit_mtime": round(latest_mtime, 3),
        "p50_ms": summary.get("p50_ms") if isinstance(summary, dict) else None,
        "p99_ms": summary.get("p99_ms") if isinstance(summary, dict) else None,
        "target_phase": summary.get("target_phase", "") if isinstance(summary, dict) else "",
        "seeds": summary.get("seeds", {}) if isinstance(summary, dict) else {},
        "artifact_count": len(summary.get("artifacts", [])) if isinstance(summary, dict) else 0,
        "summary_file": str(repo / "Artifacts" / "audit" / arm_tag / "gate_summary.json"),
        "concurrent_chat": bool(engine.chat_busy()),
    }
    engine._record_gate_point(
        repo, arm=arm_tag, gate_mode=gate_mode, passed=True, summary=summary,
        target_phase=target, task_title=task_title,
    )
    return True, json.dumps(trusted_artifact, indent=2)


def run_godot_gate(engine, repo, code_files, arm_tag, task_title, latest_mtime):
    engine.metrics["benchmark"] = True
    engine.emit_metrics()
    engine.cb.log("bench", f"Running Godot C# build + multi-seed median gate ({arm_tag})...")
    passed, summary = run_gate(
        repo=repo,
        godot_bin=_cfg_str(engine, "godot_bin", "godot") or "godot",
        csproj=_cfg_str(engine, "csproj", "Game.csproj") or "Game.csproj",
        arm_name=arm_tag,
        seeds=parse_seeds(_cfg_str(engine, "seeds", "1001,2002,3003") or "1001,2002,3003"),
        repeats=_cfg_int(engine, "repeats", 3),
        seconds=_cfg_int(engine, "tour_seconds", 30),
        warmup=_cfg_int(engine, "tour_warmup", 3),
        resolution=_cfg_str(engine, "resolution", "1920x1080") or "1920x1080",
        target_phase=_cfg_str(engine, "target_phase") or None,
        baseline_file=_baseline_file(engine),
        latest_edit_mtime=latest_mtime,
        log_cb=engine.cb.log,
        stop_cb=lambda: engine.stop_requested,
    )
    return _finish_gate(engine, repo, arm_tag, task_title, "godot_csharp", passed, summary, latest_mtime)


def run_cargo_gate_mode(engine, repo, code_files, arm_tag, task_title, latest_mtime):
    engine.metrics["benchmark"] = True
    engine.emit_metrics()
    bench_name = _cfg_str(engine, "cargo_bench_bin")
    engine.cb.log(
        "bench",
        f"Running Cargo build + bench median gate ({arm_tag}, bench={bench_name or '-'})...",
    )
    passed, summary = run_cargo_gate(
        repo=repo,
        cargo_bin=_cfg_str(engine, "cargo_bin", "cargo") or "cargo",
        manifest=_cfg_str(engine, "cargo_manifest", "Cargo.toml") or "Cargo.toml",
        bench_bin=bench_name,
        arm_name=arm_tag,
        seeds=parse_seeds(_cfg_str(engine, "seeds", "1001,2002,3003") or "1001,2002,3003"),
        repeats=_cfg_int(engine, "repeats", 3),
        timeout_s=_cfg_int(engine, "cargo_timeout", 180),
        target_phase=_cfg_str(engine, "target_phase") or None,
        baseline_file=_baseline_file(engine),
        latest_edit_mtime=latest_mtime,
        log_cb=engine.cb.log,
        stop_cb=lambda: engine.stop_requested,
    )
    return _finish_gate(engine, repo, arm_tag, task_title, "cargo_bench", passed, summary, latest_mtime)


def run_generic_script_gate(engine, repo, code_files, arm_tag, task_title, latest_mtime):
    bench = _cfg_str(engine, "bench_path")
    if not bench:
        engine.metrics["blocks"] = int(engine.metrics.get("blocks", 0) or 0) + 1
        engine.emit_metrics()
        engine.cb.log("err", "REFUSED: generic_script gate has no bench configured (bench_path empty); Gate 1 cannot pass unmeasured.")
        return False, "BLOCKED: generic_script gate requires bench_path; refusing to pass without measurement."
    bench_path = Path(bench).expanduser().resolve()
    if not bench_path.is_file():
        return False, f"Benchmark not found: {bench_path}"
    if repo.resolve() in bench_path.parents:
        engine.metrics["blocks"] = int(engine.metrics.get("blocks", 0) or 0) + 1
        engine.emit_metrics()
        return False, "BLOCKED: Move external benchmark OUTSIDE the measured repo."

    env = child_env({"BENCH_SEED": str(secrets.randbelow(10_000_000))})
    godot_bin = _cfg_str(engine, "godot_bin", "godot") or "godot"

    engine.metrics["benchmark"] = True
    engine.emit_metrics()
    engine.cb.log("bench", f"Running held-out Godot script gate (seed {env['BENCH_SEED']})...")
    try:
        rc, out = engine.run_cmd(
            [godot_bin, "--headless", "--path", str(repo), "--script", str(bench_path)],
            repo,
            env=env,
        )
    except Exception as exc:  # a bench that cannot even start is a failed gate
        engine.metrics["benchmark"] = False
        engine.emit_metrics()
        return False, f"bench script could not run: {exc}"

    bad_tokens = ("SCRIPT ERROR", "Parse Error", "ERROR:")
    has_error = rc != 0 or any(tok in (out or "") for tok in bad_tokens)

    parsed_bench = None
    m_json = re.search(r"BENCH_OK_JSON:(\{.*\})", out or "")
    if m_json:
        try:
            candidate = json.loads(m_json.group(1))
            if isinstance(candidate, dict):
                parsed_bench = candidate
        except (ValueError, TypeError):
            parsed_bench = None

    metric_errors: list[str] = []
    if parsed_bench is None:
        metric_errors.append("bench produced no BENCH_OK_JSON payload")
    else:
        normalised = dict(parsed_bench)
        if "p50Ms" not in normalised and "p50_ms" in normalised:
            normalised["p50Ms"] = normalised["p50_ms"]
        if "p99Ms" not in normalised and "p99_ms" in normalised:
            normalised["p99Ms"] = normalised["p99_ms"]
        if "maxMs" not in normalised and "max_ms" in normalised:
            normalised["maxMs"] = normalised["max_ms"]
        if "p50Ms" not in normalised and "median_ms" in normalised:
            normalised["p50Ms"] = normalised["median_ms"]
            normalised.setdefault("p99Ms", normalised["median_ms"])
            normalised.setdefault("maxMs", normalised["median_ms"])
        metric_errors = validate_metric_data(normalised, _cfg_str(engine, "target_phase") or None)
        if not metric_errors:
            parsed_bench = normalised

    if has_error and rc == 0:
        engine.metrics["blocks"] = int(engine.metrics.get("blocks", 0) or 0) + 1
        engine.emit_metrics()
        engine.cb.log("err", "Caught silent Godot exit-0 error in output log.")

    if has_error or metric_errors:
        engine.metrics["benchmark"] = False
        engine.emit_metrics()
        detail = ("; ".join(metric_errors) + "\n" if metric_errors else "") + (out or "")[-2500:]
        engine._record_gate_point(
            repo, arm=arm_tag, gate_mode="generic_script", passed=False,
            summary=parsed_bench, task_title=task_title,
        )
        return False, detail

    summary = {
        "arm": arm_tag,
        "median_ms": parsed_bench.get("p99Ms", parsed_bench.get("median_ms", 0.0)),
        "p50_ms": parsed_bench.get("p50Ms"),
        "p99_ms": parsed_bench.get("p99Ms"),
        "target_phase": _cfg_str(engine, "target_phase"),
        "seeds": {},
        "artifacts": [],
        "passed": True,
    }
    passed, artifact = _finish_gate(engine, repo, arm_tag, task_title, "generic_script", True, summary, latest_mtime)
    if not passed:
        return False, artifact
    payload = json.loads(artifact)
    payload.update({
        "script": bench_path.name,
        "bench_json_present": True,
        "metrics": parsed_bench or {},
    })
    return True, json.dumps(payload, indent=2)
