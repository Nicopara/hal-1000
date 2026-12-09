"""Thin gate bridge: keeps tools/ importable without Qt and re-exports the gate API."""

import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from cargo_gate import run_gate as run_cargo_gate  # noqa: E402,F401
from crlf_guard import normalize_file_to_head  # noqa: E402,F401
from godot_csharp_gate import parse_seeds, run_gate  # noqa: E402,F401

__all__ = ["normalize_file_to_head", "parse_seeds", "run_cargo_gate", "run_gate"]
