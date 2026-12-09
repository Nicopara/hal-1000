import argparse
import json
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


def check_phase_invariants(data: dict) -> list[str]:
    """Verify samples + skipped == phaseTicks on every phase (Trap §5.4)."""
    errors = []
    phase_ticks = data.get("phaseTicks")
    phases = data.get("phases")
    if phase_ticks is None or not isinstance(phases, dict):
        return errors
    for name, info in phases.items():
        if not isinstance(info, dict):
            continue
        samples = info.get("samples")
        skipped = info.get("skipped")
        if samples is not None and skipped is not None:
            if int(samples) + int(skipped) != int(phase_ticks):
                errors.append(
                    f"Phase '{name}' invariant broken: samples({samples}) + skipped({skipped}) != phaseTicks({phase_ticks})"
                )
    return errors


def check_provenance(artifact_path: Path, latest_edit_mtime: float) -> bool:
    """Ensure the JSON artifact postdates the latest source edit."""
    if not artifact_path.is_file():
        return False
    return artifact_path.stat().st_mtime >= latest_edit_mtime


def extract_metric(data: dict, target_phase: str | None) -> dict:
    res = {
        "p50Ms": float(data.get("p50Ms", 0.0)),
        "p99Ms": float(data.get("p99Ms", 0.0)),
        "maxMs": float(data.get("maxMs", 0.0)),
    }
    if target_phase and isinstance(data.get("phases"), dict):
        p = data["phases"].get(target_phase, {})
        if isinstance(p, dict):
            res["phase_p50"] = float(p.get("p50", 0.0))
            res["phase_p99"] = float(p.get("p99", 0.0))
            res["phase_max"] = float(p.get("max", 0.0))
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
    for seed, cur in current.items():
        base = baseline.get(seed)
        if not base:
            continue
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
        bproc = subprocess.run(
            build_cmd,
            cwd=str(repo),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=no_window_flags(),
        )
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
            proc = subprocess.run(
                cmd,
                cwd=str(repo),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=no_window_flags(),
            )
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

            data = json.loads(out_json.read_text(encoding="utf-8"))
            inv_errs = check_phase_invariants(data)
            if inv_errs:
                all_errors.extend(f"seed{seed}_r{rep}: {e}" for e in inv_errs)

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
