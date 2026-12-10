"""Gate bridge: the implementations live in the ``hal`` package now.

Previously this mutated ``sys.path`` at import time to reach loose modules in
``tools/`` — which meant a pip-installed HAL (where ``tools/`` is not package
data) broke on ``import hal.gates``, and ``tools/*.py`` scripts could drift
from what the engine actually ran. The implementations are
``hal.godot_gate_impl`` / ``hal.cargo_gate_impl`` / ``hal.crlf_guard_impl``;
``tools/*.py`` remain as standalone CLI entry points that delegate here when
the package is importable and carry their pre-existing CLI behaviour
otherwise. ``validate_metric_data`` is re-exported for the gate modes.
"""

from .cargo_gate_impl import run_gate as run_cargo_gate  # noqa: E402,F401
from .crlf_guard_impl import normalize_file_to_head  # noqa: E402,F401
from .godot_gate_impl import parse_seeds, run_gate, validate_metric_data  # noqa: E402,F401

__all__ = [
    "normalize_file_to_head",
    "parse_seeds",
    "run_cargo_gate",
    "run_gate",
    "validate_metric_data",
]
