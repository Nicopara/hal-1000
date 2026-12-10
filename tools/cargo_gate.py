"""Standalone CLI entry point for the cargo bench gate.

The canonical implementation lives in ``hal.cargo_gate_impl``; this file
only puts the repo root on ``sys.path`` and delegates, so both entry points
run identical measurement code.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hal.cargo_gate_impl import *  # noqa: F401,F403,E402
from hal.cargo_gate_impl import main  # noqa: E402

if __name__ == "__main__":
    main()
