"""Standalone CLI entry point for the CRLF line-ending guard.

The canonical implementation lives in ``hal.crlf_guard_impl``; this file
only puts the repo root on ``sys.path`` and delegates.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hal.crlf_guard_impl import *  # noqa: F401,F403,E402
from hal.crlf_guard_impl import main  # noqa: E402

if __name__ == "__main__":
    main()
