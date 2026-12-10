"""Standalone CLI entry point for the Godot C# gate.

The canonical implementation lives in ``hal.godot_gate_impl`` so the engine
and this script can never drift apart; this file only puts the repo root on
``sys.path`` (for direct ``python tools/godot_csharp_gate.py`` runs) and
delegates. Tests import ``hal.gates`` for the same objects.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hal.godot_gate_impl import *  # noqa: F401,F403,E402
from hal.godot_gate_impl import main  # noqa: E402

if __name__ == "__main__":
    main()
