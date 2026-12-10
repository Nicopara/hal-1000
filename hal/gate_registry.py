"""Gate registry: one spec per toolchain (no Qt).

A spec carries what the shell needs to offer a gate - label, required tools, prompt preset - and the
runner that measures. The engine dispatches through it, both gate combos are built from it, and the
doctor asks it which binaries to look for, so adding a toolchain means a runner plus a spec.

Third-party gates can be added later by calling `register()` from a loader (a `plugins/gates/` folder
is the obvious seam). That loader is deliberately not wired up: gate code runs privileged and is
pinned, so dropping in arbitrary code needs its own trust story first.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .config_defaults import DEFAULT_GATE  # noqa: F401  (re-exported: callers import it from here)
from .gate_modes import run_cargo_gate_mode, run_generic_script_gate, run_godot_gate

# ``DEFAULT_GATE`` is owned by ``config_defaults`` (a leaf module) so that this
# registry can import the runners without an import cycle.

@dataclass(frozen=True)
class GateField:
    """One setting the gate reads, so a future plugin UI can be generated from the spec."""

    key: str
    label: str
    kind: str = "text"
    default: str = ""
    placeholder: str = ""


@dataclass(frozen=True)
class GateSpec:
    key: str
    label: str
    preset: str
    tools: tuple[str, ...] = ()
    fields: tuple[GateField, ...] = field(default_factory=tuple)
    run: Callable[..., tuple[bool, str]] | None = None
    summary: str = ""


_REGISTRY: dict[str, GateSpec] = {}


def register(spec: GateSpec) -> GateSpec:
    _REGISTRY[spec.key] = spec
    return spec


def gates() -> list[GateSpec]:
    return list(_REGISTRY.values())


def gate_spec(key: str) -> GateSpec | None:
    return _REGISTRY.get((key or "").strip())


register(
    GateSpec(
        key="godot_csharp",
        label="Godot C# Build + 3-Seed Median Gate",
        preset="godot_csharp",
        tools=("godot", "dotnet"),
        fields=(
            GateField("godot_bin", "Godot binary", "text", "godot"),
            GateField("csproj", "C# project", "text", "Game.csproj"),
            GateField("seeds", "Seeds", "text", "1001,2002,3003"),
        ),
        run=run_godot_gate,
        summary="dotnet build once, then a rendered tour per seed x repeat, medians of p50/p99.",
    )
)

register(
    GateSpec(
        key="cargo_bench",
        label="Rust Cargo Build + Bench Median Gate",
        preset="generic",
        tools=("cargo",),
        fields=(
            GateField("cargo_bin", "cargo binary", "text", "cargo"),
            GateField("cargo_bench_bin", "Bench binary", "text", "", "target/release/<name>"),
            GateField("cargo_manifest", "Manifest", "text", "Cargo.toml"),
            GateField("cargo_timeout", "Per-run timeout (s)", "int", "180"),
        ),
        run=run_cargo_gate_mode,
        summary="cargo build --release once, then a bench binary that prints BENCH_OK_JSON per run.",
    )
)

register(
    GateSpec(
        key="generic_script",
        label="Generic External Godot Script Gate (.gd)",
        preset="generic",
        tools=("godot",),
        fields=(
            GateField("godot_bin", "Godot binary", "text", "godot"),
            GateField("bench_path", "Bench script", "text", "", "outside the repo"),
        ),
        run=run_generic_script_gate,
        summary="one Godot --headless script per gate, parsed from BENCH_OK_JSON.",
    )
)
