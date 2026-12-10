import argparse
import json
import math
import os
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable


def resolve_bin(name: str) -> str:
    return shutil.which(name) or name


def no_window_flags() -> int:
    if os.name == "nt":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0


def parse_seeds(raw: str) -> list[int]:
    return [int(x.strip()) for x in raw.split(",") if x.strip()]


def check_phase_invariants(data: dict, target_phase: str | None = None) -> list[str]:
    """Verify samples + skipped == phaseTicks on every phase (Trap §5.4).

    When a target phase is configured its presence is not optional: a gate
    that measured everything except the phase it was asked about has not
    measured anything HAL can trust.
    """
    errors = []
    phase_ticks = data.get("phaseTicks")
    phases = data.get("phases")
    if target_phase and (not isinstance(phases, dict) or target_phase not in phases):
        errors.append(f"Target phase '{target_phase}' missing from artifact phases")
    if phase_ticks is None or not isinstance(phases, dict):
        return errors
    for name, info in phases.items():
        if not isinstance(info, dict):
            errors.append(f"Phase '{name}' entry is not an object")
            continue
        samples = info.get("samples")
        skipped = info.get("skipped")
        if samples is None or skipped is None:
            errors.append(f"Phase '{name}' missing samples/skipped counts")
            continue
        if int(samples) + int(skipped) != int(phase_ticks):
            errors.append(
                f"Phase '{name}' invariant broken: samples({samples}) + skipped({skipped}) != phaseTicks({phase_ticks})"
            )
    return errors


def _valid_ms(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number < 0:
        return None
    return number


def validate_metric_data(data: dict, target_phase: str | None = None) -> list[str]:
    """Schema-check a bench artifact. Missing or insane metrics are errors,
    never silently zero — a gate that reports 0 ms for everything must fail."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["artifact is not a JSON object"]
    p50 = _valid_ms(data.get("p50Ms"))
    p99 = _valid_ms(data.get("p99Ms"))
    peak = _valid_ms(data.get("maxMs"))
    for key, value in (("p50Ms", p50), ("p99Ms", p99), ("maxMs", peak)):
        if value is None:
            errors.append(f"artifact missing or invalid {key}: {data.get(key)!r}")
    if p50 is not None and p99 is not None and p50 > p99:
        errors.append(f"p50Ms ({p50}) greater than p99Ms ({p99})")
    if p99 is not None and peak is not None and p99 > peak:
        errors.append(f"p99Ms ({p99}) greater than maxMs ({peak})")
    if target_phase:
        phases = data.get("phases")
        phase = phases.get(target_phase) if isinstance(phases, dict) else None
        if not isinstance(phase, dict):
            errors.append(f"target phase '{target_phase}' missing or invalid in artifact")
        else:
            for key in ("p50", "p99", "max"):
                if _valid_ms(phase.get(key)) is None:
                    errors.append(f"target phase '{target_phase}' missing or invalid {key}: {phase.get(key)!r}")
    return errors


def check_provenance(artifact_path: Path, latest_edit_mtime: float) -> bool:
    """Ensure the JSON artifact postdates the latest source edit."""
    if not artifact_path.is_file():
        return False
    return artifact_path.stat().st_mtime >= latest_edit_mtime


def extract_metric(data: dict, target_phase: str | None) -> dict:
    """Call only after ``validate_metric_data`` passes: missing values raise."""
    res = {
        "p50Ms": float(data["p50Ms"]),
        "p99Ms": float(data["p99Ms"]),
        "maxMs": float(data["maxMs"]),
    }
    if target_phase and isinstance(data.get("phases"), dict):
        p = data["phases"].get(target_phase, {})
        if isinstance(p, dict):
            res["phase_p50"] = float(p["p50"])
            res["phase_p99"] = float(p["p99"])
            res["phase_max"] = float(p["max"])
    return res


def summarize_seed_runs(runs: list[dict], target_phase: str | None) -> dict:
    summary = {
        "p50Ms": round(statistics.median(r["p50Ms"] for r in runs), 3),
        "p99Ms": round(statistics.median(r["p99Ms"] for r in runs), 3),
        "maxMs": round(statistics.median(r["maxMs"] for r in runs), 3),
        "repeats": len(runs),
    }
    if target_phase and all("phase_p50" in r for r in runs):
        summary["phase_p50"] = round(statistics.median(r["phase_p50"] for r in runs), 3)
        summary["phase_p99"] = round(statistics.median(r["phase_p99"] for r in runs), 3)
        summary["phase_max"] = round(statistics.median(r["phase_max"] for r in runs), 3)
    return summary


def compare_against_baseline(
    current: dict[int, dict],
    baseline: dict[int, dict],
    target_phase: str | None,
    p99_noise_band_ms: float = 20.0,
    p50_noise_band_ms: float = 3.9,
) -> tuple[bool, list[str]]:
    """Evaluate 3-repeat medians against baseline with explicit noise-band rules."""
    notes = []
    ok = True
    overlaps = 0
    for seed, cur in current.items():
        base = baseline.get(seed)
        if not base:
            continue
        overlaps += 1
        p99_delta = cur["p99Ms"] - base["p99Ms"]
        p50_delta = cur["p50Ms"] - base["p50Ms"]
        if p99_delta > p99_noise_band_ms:
            ok = False
            notes.append(
                f"Seed {seed}: total p99 regressed beyond noise ({base['p99Ms']} -> {cur['p99Ms']} ms, +{p99_delta:.2f} ms)"
            )
        if p50_delta > p50_noise_band_ms:
            ok = False
            notes.append(
                f"Seed {seed}: total p50 regressed beyond noise ({base['p50Ms']} -> {cur['p50Ms']} ms, +{p50_delta:.2f} ms)"
            )
        if target_phase and "phase_p50" in cur and "phase_p50" in base:
            ph_delta = cur["phase_p50"] - base["phase_p50"]
            if ph_delta > 0.35:
                ok = False
                notes.append(
                    f"Seed {seed}: target phase '{target_phase}' p50 regressed ({base['phase_p50']} -> {cur['phase_p50']} ms)"
                )
    if overlaps == 0:
        ok = False
        notes.append(
            f"Baseline has no overlapping seeds with the current run ({sorted(current)} vs {sorted(baseline)}): "
            "nothing was actually compared."
        )
    return ok, notes


def run_gate(
    repo: Path,
    godot_bin: str,
    csproj: str,
    arm_name: str,
    seeds: list[int],
    repeats: int,
    seconds: int,
    warmup: int,
    resolution: str,
    target_phase: str | None,
    baseline_file: Path | None,
    latest_edit_mtime: float,
    skip_build: bool = False,
    log_cb: Callable[[str, str], None] | None = None,
    stop_cb: Callable[[], bool] | None = None,
    build_timeout_s: float = 900.0,
    tour_timeout_s: float | None = None,
) -> tuple[bool, dict]:
    def emit(level: str, msg: str) -> None:
        if log_cb is not None:
            log_cb(level, msg)
        else:
            print(msg, flush=True)

    # 1. Build once before any seed starts (Trap §5.6: never rebuild mid-gate)
    if not skip_build:
        build_cmd = [resolve_bin("dotnet"), "build", csproj, "-v", "q", "--nologo"]
        emit("bench", f"[BUILD] {' '.join(build_cmd)}")
        try:
            bproc = subprocess.run(
                build_cmd,
                cwd=str(repo),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=max(1.0, float(build_timeout_s)),
                creationflags=no_window_flags(),
            )
        except subprocess.TimeoutExpired:
            emit("err", f"[BUILD FAILED]\ndotnet build timed out after {build_timeout_s:.0f}s")
            return False, {"error": "dotnet build timed out", "passed": False, "errors": ["build timeout"]}
        if bproc.returncode != 0:
            err_msg = ((bproc.stdout or "") + "\n" + (bproc.stderr or "")).strip()[-2500:]
            emit("err", f"[BUILD FAILED]\n{err_msg}")
            return False, {"error": "dotnet build failed", "details": err_msg}
        emit("ok", "[BUILD] Green.")

    arm_dir = repo / "Artifacts" / "audit" / arm_name
    arm_dir.mkdir(parents=True, exist_ok=True)

    per_seed_medians: dict[int, dict] = {}
    all_errors: list[str] = []
    artifact_paths: list[str] = []

    for seed in seeds:
        runs = []
        for rep in range(1, repeats + 1):
            if stop_cb is not None and stop_cb():
                all_errors.append("Gate aborted by user.")
                break
            out_json = arm_dir / f"seed{seed}_r{rep}.json"
            if out_json.exists():
                out_json.unlink()

            cmd = [
                resolve_bin(godot_bin),
                "--path",
                str(repo),
                "--",
                "--audit",
                "--audit-planets",
                "1",
                "--audit-seconds",
                str(seconds),
                "--audit-warmup",
                str(warmup),
                "--audit-seed",
                str(seed),
                "--audit-resolution",
                resolution,
                "--audit-out",
                str(out_json),
            ]
            emit("bench", f"[TOUR] seed={seed} repeat={rep}/{repeats} -> {out_json.name}")
            tour_timeout = tour_timeout_s if tour_timeout_s is not None else max(120.0, (seconds + warmup) * 4.0)
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=str(repo),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=max(1.0, float(tour_timeout)),
                    creationflags=no_window_flags(),
                )
            except subprocess.TimeoutExpired:
                all_errors.append(f"seed{seed}_r{rep}: Godot tour timed out after {tour_timeout:.0f}s")
                continue
            except OSError as exc:
                all_errors.append(f"seed{seed}_r{rep}: Godot could not start ({exc})")
                continue
            combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
            log_path = arm_dir / f"seed{seed}_r{rep}.log"
            log_path.write_text(combined, encoding="utf-8", errors="replace")

            if proc.returncode != 0:
                all_errors.append(f"seed{seed}_r{rep}: Godot exited with code {proc.returncode}")
                continue

            if "SCRIPT ERROR" in combined or "Parse Error" in combined:
                all_errors.append(f"seed{seed}_r{rep}: Caught SCRIPT ERROR / Parse Error despite exit 0")
                continue

            error_lines = [ln for ln in combined.splitlines() if "ERROR:" in ln]
            if error_lines:
                all_errors.append(
                    f"seed{seed}_r{rep}: {len(error_lines)} engine ERROR: line(s), first: {error_lines[0][:160]}"
                )

            if not check_provenance(out_json, latest_edit_mtime):
                all_errors.append(f"seed{seed}_r{rep}: Artifact missing or predates latest source edit")
                continue

            try:
                data = json.loads(out_json.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                all_errors.append(f"seed{seed}_r{rep}: artifact is not valid JSON ({exc})")
                continue
            metric_errs = validate_metric_data(data, target_phase)
            inv_errs = check_phase_invariants(data, target_phase)
            if metric_errs or inv_errs:
                all_errors.extend(f"seed{seed}_r{rep}: {e}" for e in metric_errs + inv_errs)
                continue

            artifact_paths.append(str(out_json))
            runs.append(extract_metric(data, target_phase))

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

    if passed and baseline_file and baseline_file.is_file():
        raw_base = json.loads(baseline_file.read_text(encoding="utf-8"))
        base_map = {int(k): v for k, v in raw_base.get("seeds", {}).items()}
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
        "seeds": {str(k): v for k, v in per_seed_medians.items()},
        "artifacts": artifact_paths,
        "errors": all_errors,
        "passed": passed,
    }
    summary_file = arm_dir / "gate_summary.json"
    summary_file.write_text(json.dumps(summary_payload, indent=2), encoding="utf-8")
    emit("raw", "BENCH_OK_JSON:" + json.dumps(summary_payload))
    return passed, summary_payload


def main() -> None:
    parser = argparse.ArgumentParser(description="the target Godot project C# 3-Seed Median Audit Gate")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--godot", required=True)
    parser.add_argument("--csproj", default="Game.csproj")
    parser.add_argument("--arm", default=f"arm_{int(time.time())}")
    parser.add_argument("--seeds", default="1001,2002,3003")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--warmup", type=int, default=3)
    parser.add_argument("--resolution", default="1920x1080")
    parser.add_argument("--target-phase", default="")
    parser.add_argument("--baseline", default="")
    parser.add_argument("--edit-mtime", type=float, default=0.0)
    parser.add_argument("--skip-build", action="store_true")
    args = parser.parse_args()

    passed, _ = run_gate(
        repo=Path(args.repo).resolve(),
        godot_bin=args.godot,
        csproj=args.csproj,
        arm_name=args.arm,
        seeds=parse_seeds(args.seeds),
        repeats=args.repeats,
        seconds=args.seconds,
        warmup=args.warmup,
        resolution=args.resolution,
        target_phase=args.target_phase.strip() or None,
        baseline_file=Path(args.baseline).resolve() if args.baseline else None,
        latest_edit_mtime=args.edit_mtime,
        skip_build=args.skip_build,
    )
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
