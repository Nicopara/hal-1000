"""The gate runners, one per toolchain (Qt-free).

A runner takes the engine because a gate needs its config, metrics and callbacks; the engine keeps only
dispatch. Adding a toolchain is a runner here plus a GateSpec in gate_registry - no engine edit.
"""

from __future__ import annotations

import json
import re
import secrets
from pathlib import Path

from .gates import normalize_file_to_head, parse_seeds, run_cargo_gate, run_gate


def run_godot_gate(engine, repo, code_files, arm_tag, task_title, latest_mtime):
    engine.metrics["benchmark"] = True
    engine.emit_metrics()
    engine.cb.log("bench", f"Running Godot C# build + multi-seed median gate ({arm_tag})...")
    passed, summary = run_gate(
        repo=repo,
        godot_bin=engine.cfg.get("godot_bin", "godot").strip() or "godot",
        csproj=engine.cfg.get("csproj", "Game.csproj").strip() or "Game.csproj",
        arm_name=arm_tag,
        seeds=parse_seeds(engine.cfg.get("seeds", "1001,2002,3003")),
        repeats=int(engine.cfg.get("repeats", 3)),
        seconds=int(engine.cfg.get("tour_seconds", 30)),
        warmup=int(engine.cfg.get("tour_warmup", 3)),
        resolution=engine.cfg.get("resolution", "1920x1080").strip() or "1920x1080",
        target_phase=engine.cfg.get("target_phase", "").strip() or None,
        baseline_file=(
            Path(engine.cfg["baseline_json"]).resolve()
            if engine.cfg.get("baseline_json", "").strip()
            else None
        ),
        latest_edit_mtime=latest_mtime,
        log_cb=engine.cb.log,
        stop_cb=lambda: engine.stop_requested,
    )
    engine.metrics["benchmark"] = False
    engine.emit_metrics()
    ms = float(summary.get("median_ms") or 0.0)
    if ms > 0:
        if engine.metrics["baseline_ms"] is None:
            engine.metrics["baseline_ms"] = ms
        engine.metrics["latest_ms"] = ms
        engine.cb.frame(ms)
        engine.emit_metrics()
    if not passed:
        engine.metrics["blocks"] += 1
        engine.emit_metrics()
        engine._record_gate_point(
            repo,
            arm=arm_tag,
            gate_mode="godot_csharp",
            passed=False,
            summary=summary,
            target_phase=str(summary.get("target_phase", "")),
            task_title=task_title,
        )
        return False, json.dumps(summary, indent=2)[-2500:]

    trusted_artifact = {
        "gate_mode": "godot_csharp",
        "arm": summary.get("arm", arm_tag),
        "passed": True,
        "latest_edit_mtime": round(latest_mtime, 3),
        "p50_ms": summary.get("p50_ms"),
        "p99_ms": summary.get("p99_ms"),
        "target_phase": summary.get("target_phase", ""),
        "seeds": summary.get("seeds", {}),
        "artifact_count": len(summary.get("artifacts", [])),
        "summary_file": str(repo / "Artifacts" / "audit" / arm_tag / "gate_summary.json"),
        "concurrent_chat": bool(engine.chat_busy()),
    }
    engine._record_gate_point(
        repo,
        arm=arm_tag,
        gate_mode="godot_csharp",
        passed=True,
        summary=summary,
        target_phase=str(summary.get("target_phase", "")),
        task_title=task_title,
    )
    return True, json.dumps(trusted_artifact, indent=2)


def run_cargo_gate_mode(engine, repo, code_files, arm_tag, task_title, latest_mtime):
    engine.metrics["benchmark"] = True
    engine.emit_metrics()
    bench_name = str(engine.cfg.get("cargo_bench_bin", "") or "").strip()
    engine.cb.log(
        "bench",
        f"Running Cargo build + bench median gate ({arm_tag}, bench={bench_name or '-'})...",
    )
    passed, summary = run_cargo_gate(
        repo=repo,
        cargo_bin=str(engine.cfg.get("cargo_bin", "cargo") or "cargo"),
        manifest=str(engine.cfg.get("cargo_manifest", "Cargo.toml") or "Cargo.toml"),
        bench_bin=bench_name,
        arm_name=arm_tag,
        seeds=parse_seeds(engine.cfg.get("seeds", "1001,2002,3003")),
        repeats=int(engine.cfg.get("repeats", 3)),
        timeout_s=int(engine.cfg.get("cargo_timeout", 180)),
        target_phase=engine.cfg.get("target_phase", "").strip() or None,
        baseline_file=(
            Path(engine.cfg["baseline_json"]).resolve()
            if engine.cfg.get("baseline_json", "").strip()
            else None
        ),
        latest_edit_mtime=latest_mtime,
        log_cb=engine.cb.log,
        stop_cb=lambda: engine.stop_requested,
    )
    engine.metrics["benchmark"] = False
    engine.emit_metrics()
    ms = float(summary.get("median_ms") or 0.0)
    if ms > 0:
        if engine.metrics["baseline_ms"] is None:
            engine.metrics["baseline_ms"] = ms
        engine.metrics["latest_ms"] = ms
        engine.cb.frame(ms)
        engine.emit_metrics()
    if not passed:
        engine.metrics["blocks"] += 1
        engine.emit_metrics()
        engine._record_gate_point(
            repo,
            arm=arm_tag,
            gate_mode="cargo_bench",
            passed=False,
            summary=summary,
            target_phase=str(summary.get("target_phase", "")),
            task_title=task_title,
        )
        return False, json.dumps(summary, indent=2)[-2500:]

    trusted_artifact = {
        "gate_mode": "cargo_bench",
        "arm": summary.get("arm", arm_tag),
        "passed": True,
        "latest_edit_mtime": round(latest_mtime, 3),
        "p50_ms": summary.get("p50_ms"),
        "p99_ms": summary.get("p99_ms"),
        "target_phase": summary.get("target_phase", ""),
        "seeds": summary.get("seeds", {}),
        "artifact_count": len(summary.get("artifacts", [])),
        "summary_file": str(repo / "Artifacts" / "audit" / arm_tag / "gate_summary.json"),
        "concurrent_chat": bool(engine.chat_busy()),
    }
    engine._record_gate_point(
        repo,
        arm=arm_tag,
        gate_mode="cargo_bench",
        passed=True,
        summary=summary,
        target_phase=str(summary.get("target_phase", "")),
        task_title=task_title,
    )
    return True, json.dumps(trusted_artifact, indent=2)


def run_generic_script_gate(engine, repo, code_files, arm_tag, task_title, latest_mtime):
    bench = engine.cfg.get("bench_path", "").strip()
    if not bench:
        engine.cb.log("warn", "No external Godot benchmark configured. Skipping Gate 1.")
        return True, ""
    bench_path = Path(bench).resolve()
    if not bench_path.is_file():
        return False, f"Benchmark not found: {bench_path}"
    if repo.resolve() in bench_path.parents:
        engine.metrics["blocks"] += 1
        engine.emit_metrics()
        return False, "BLOCKED: Move external benchmark OUTSIDE the Godot repo."

    env = os.environ.copy()
    env["BENCH_SEED"] = str(secrets.randbelow(10_000_000))
    godot_bin = engine.cfg.get("godot_bin", "godot").strip() or "godot"

    engine.metrics["benchmark"] = True
    engine.emit_metrics()
    engine.cb.log("bench", f"Running held-out Godot script gate (seed {env['BENCH_SEED']})...")
    rc, out = engine.run_cmd(
        [godot_bin, "--headless", "--path", str(repo), "--script", str(bench_path)],
        repo,
        env=env,
    )
    engine.metrics["benchmark"] = False
    engine.emit_metrics()

    bad_tokens = ("SCRIPT ERROR", "Parse Error", "ERROR:")
    has_error = rc != 0 or any(tok in out for tok in bad_tokens)
    if has_error and rc == 0:
        engine.metrics["blocks"] += 1
        engine.emit_metrics()
        engine.cb.log("err", "Caught silent Godot exit-0 error in output log.")

    parsed_bench = None
    m_json = re.search(r"BENCH_OK_JSON:(\{.*\})", out)
    if m_json:
        try:
            parsed_bench = json.loads(m_json.group(1))
            if "median_ms" in parsed_bench:
                ms = float(parsed_bench["median_ms"])
                if engine.metrics["baseline_ms"] is None:
                    engine.metrics["baseline_ms"] = ms
                engine.metrics["latest_ms"] = ms
                engine.cb.frame(ms)
                engine.emit_metrics()
        except Exception:
            parsed_bench = None

    if has_error:
        engine._record_gate_point(
            repo,
            arm=arm_tag,
            gate_mode="generic_script",
            passed=False,
            summary=parsed_bench,
            task_title=task_title,
        )
        return False, out[-2500:]

    trusted_artifact = {
        "gate_mode": "generic_script",
        "passed": True,
        "latest_edit_mtime": round(latest_mtime, 3),
        "script": bench_path.name,
        "bench_json_present": parsed_bench is not None,
        "metrics": parsed_bench or {},
        "concurrent_chat": bool(engine.chat_busy()),
    }
    engine._record_gate_point(
        repo,
        arm=arm_tag,
        gate_mode="generic_script",
        passed=True,
        summary=parsed_bench,
        task_title=task_title,
    )
    return True, json.dumps(trusted_artifact, indent=2)
