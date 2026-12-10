"""Rust gate: `cargo build --release`, then a bench binary per seed x repeat (no Qt).

The contract matches the Godot gates on purpose, so the engine, the trend book and the trusted artifact
stay identical: a bench prints `BENCH_OK_JSON:{...}` (or writes the file named in `$BENCH_OUT`) and the
gate turns those runs into per-seed medians. Nothing here knows about Godot or C#.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

from .godot_gate_impl import (  # noqa: E402
    check_phase_invariants,
    compare_against_baseline,
    extract_metric,
    no_window_flags,
    parse_seeds,
    resolve_bin,
    summarize_seed_runs,
    validate_metric_data,
)


def bench_binary(repo: Path, bench_bin: str) -> Path:
    """Where `cargo build --release` puts the bench: an explicit path wins, else target/release/<name>."""
    name = (bench_bin or "").strip()
    candidate = Path(name)
    if candidate.is_absolute() or os.sep in name or "/" in name:
        path = candidate if candidate.is_absolute() else repo / candidate
    else:
        path = repo / "target" / "release" / name
    if os.name == "nt" and not path.suffix:
        return path.with_suffix(".exe")
    return path


def build_command(cargo_bin: str, manifest: str, bench_bin: str) -> list[str]:
    command = [resolve_bin(cargo_bin or "cargo"), "build", "--release", "--manifest-path", manifest]
    name = (bench_bin or "").strip()
    if name and not Path(name).suffix and "/" not in name and os.sep not in name:
        command += ["--bin", name]
    return command


def parse_bench_json(text: str) -> dict | None:
    """Last `BENCH_OK_JSON:{...}` in the output, or None. Percentiles may be partial in local runs."""
    matches = re.findall(r"BENCH_OK_JSON:(\{.*\})", text or "")
    for raw in reversed(matches):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def run_gate(
    repo: Path,
    cargo_bin: str,
    manifest: str,
    bench_bin: str,
    arm_name: str,
    seeds: list[int],
    repeats: int,
    timeout_s: int = 180,
    target_phase: str | None = None,
    baseline_file: Path | None = None,
    latest_edit_mtime: float = 0.0,
    skip_build: bool = False,
    bench_args: tuple[str, ...] = (),
    log_cb: Callable[[str, str], None] | None = None,
    stop_cb: Callable[[], bool] | None = None,
) -> tuple[bool, dict]:
    def emit(level: str, msg: str) -> None:
        if log_cb is not None:
            log_cb(level, msg)
        else:
            print(msg, flush=True)

    repo = Path(repo).resolve()
    bench = bench_binary(repo, bench_bin)

    if not (bench_bin or "").strip():
        emit("err", "[GATE ERRORS]\nNo bench binary configured (cargo_bench_bin).")
        return False, {"error": "cargo_bench_bin is empty", "passed": False, "errors": ["no bench binary"]}

    if not skip_build:
        command = build_command(cargo_bin, manifest, bench_bin)
        emit("bench", f"[BUILD] {' '.join(command)}")
        try:
            proc = subprocess.run(
                command,
                cwd=str(repo),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=max(1, int(timeout_s)) * 10,
                creationflags=no_window_flags(),
            )
        except subprocess.TimeoutExpired:
            emit("err", "[BUILD FAILED]\ncargo build timed out")
            return False, {"error": "cargo build timed out", "passed": False, "errors": ["build timeout"]}
        if proc.returncode != 0:
            tail = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[-2500:]
            emit("err", f"[BUILD FAILED]\n{tail}")
            return False, {"error": "cargo build failed", "details": tail, "passed": False, "errors": [tail]}
        emit("ok", "[BUILD] Green.")

    if not bench.is_file():
        message = f"Bench binary missing after build: {bench}"
        emit("err", f"[GATE ERRORS]\n{message}")
        return False, {"error": message, "passed": False, "errors": [message]}

    arm_dir = repo / "Artifacts" / "audit" / arm_name
    arm_dir.mkdir(parents=True, exist_ok=True)

    per_seed_medians: dict[int, dict] = {}
    all_errors: list[str] = []
    artifact_paths: list[str] = []

    for seed in seeds:
        runs: list[dict] = []
        for rep in range(1, repeats + 1):
            if stop_cb is not None and stop_cb():
                all_errors.append("Gate aborted by user.")
                break
            out_json = arm_dir / f"seed{seed}_r{rep}.json"
            if out_json.exists():
                out_json.unlink()

            env = os.environ.copy()
            env["BENCH_SEED"] = str(seed)
            env["BENCH_REPEAT"] = str(rep)
            env["BENCH_OUT"] = str(out_json)

            started = time.time()
            try:
                proc = subprocess.run(
                    [str(bench), *bench_args],
                    cwd=str(repo),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=env,
                    timeout=max(1, int(timeout_s)),
                    creationflags=no_window_flags(),
                )
            except subprocess.TimeoutExpired:
                all_errors.append(f"seed{seed}_r{rep}: bench timed out after {timeout_s}s")
                continue
            elapsed = time.time() - started
            combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
            (arm_dir / f"seed{seed}_r{rep}.log").write_text(combined, encoding="utf-8", errors="replace")

            if proc.returncode != 0:
                all_errors.append(f"seed{seed}_r{rep}: bench exited with code {proc.returncode}")
                continue
            if "panicked at" in combined:
                all_errors.append(f"seed{seed}_r{rep}: bench panicked despite exit 0")
                continue

            data = parse_bench_json(combined)
            if data is None and out_json.is_file():
                try:
                    data = json.loads(out_json.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    data = None
            if not isinstance(data, dict):
                all_errors.append(f"seed{seed}_r{rep}: no BENCH_OK_JSON in output and no artifact")
                continue

            if out_json.is_file():
                if latest_edit_mtime and out_json.stat().st_mtime < latest_edit_mtime:
                    all_errors.append(f"seed{seed}_r{rep}: artifact predates the latest source edit")
                    continue
                artifact_paths.append(str(out_json))
            elif latest_edit_mtime and bench.stat().st_mtime < latest_edit_mtime:
                all_errors.append(f"seed{seed}_r{rep}: bench binary predates the latest source edit")
                continue

            metric_errs = validate_metric_data(data, target_phase)
            inv_errs = check_phase_invariants(data, target_phase)
            if metric_errs or inv_errs:
                all_errors.extend(f"seed{seed}_r{rep}: {e}" for e in metric_errs + inv_errs)
                continue
            runs.append(extract_metric(data, target_phase))
            emit("bench", f"[RUN] seed={seed} r={rep} -> {elapsed:.1f}s")

        if stop_cb is not None and stop_cb():
            break
        if not runs:
            all_errors.append(f"seed{seed}: zero valid runs completed")
            continue
        per_seed_medians[seed] = summarize_seed_runs(runs, target_phase)
        emit("bench", f"[MEDIAN] seed={seed}: {per_seed_medians[seed]}")

    if all_errors:
        emit("err", "[GATE ERRORS]\n" + "\n".join(all_errors))

    passed = len(all_errors) == 0 and len(per_seed_medians) == len(seeds)

    if passed and baseline_file and Path(baseline_file).is_file():
        raw_base = json.loads(Path(baseline_file).read_text(encoding="utf-8"))
        base_map = {int(key): value for key, value in raw_base.get("seeds", {}).items()}
        cmp_ok, cmp_notes = compare_against_baseline(per_seed_medians, base_map, target_phase)
        if not cmp_ok:
            passed = False
            all_errors.extend(cmp_notes)
            emit("err", "[BASELINE REGRESSION]\n" + "\n".join(cmp_notes))

    if per_seed_medians:
        agg_p50 = round(statistics.median(v["p50Ms"] for v in per_seed_medians.values()), 3)
        agg_p99 = round(statistics.median(v["p99Ms"] for v in per_seed_medians.values()), 3)
    else:
        agg_p50, agg_p99 = 0.0, 0.0

    summary_payload = {
        "arm": arm_name,
        "median_ms": agg_p99,
        "p50_ms": agg_p50,
        "p99_ms": agg_p99,
        "target_phase": target_phase or "",
        "seeds": {str(key): value for key, value in per_seed_medians.items()},
        "artifacts": artifact_paths,
        "errors": all_errors,
        "passed": passed,
        "gate": "cargo",
    }
    summary_file = arm_dir / "gate_summary.json"
    summary_file.write_text(json.dumps(summary_payload, indent=2), encoding="utf-8")
    emit("raw", "BENCH_OK_JSON:" + json.dumps(summary_payload))
    return passed, summary_payload


def main() -> None:
    parser = argparse.ArgumentParser(description="HAL Cargo Build + Bench Median Gate")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--cargo", default="cargo")
    parser.add_argument("--manifest", default="Cargo.toml")
    parser.add_argument("--bench", required=True, help="bench binary name or path")
    parser.add_argument("--arm", default=f"arm_{int(time.time())}")
    parser.add_argument("--seeds", default="1001,2002,3003")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=180, help="seconds per bench run")
    parser.add_argument("--target-phase", default="")
    parser.add_argument("--baseline", default="")
    parser.add_argument("--edit-mtime", type=float, default=0.0)
    parser.add_argument("--skip-build", action="store_true")
    args = parser.parse_args()

    passed, _ = run_gate(
        repo=Path(args.repo),
        cargo_bin=args.cargo,
        manifest=args.manifest,
        bench_bin=args.bench,
        arm_name=args.arm,
        seeds=parse_seeds(args.seeds),
        repeats=args.repeats,
        timeout_s=args.timeout,
        target_phase=args.target_phase.strip() or None,
        baseline_file=Path(args.baseline).resolve() if args.baseline else None,
        latest_edit_mtime=args.edit_mtime,
        skip_build=args.skip_build,
    )
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
