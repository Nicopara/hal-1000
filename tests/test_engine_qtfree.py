import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("module", ["hal.engine", "hal.audit", "hal.proc", "hal.runlog"])
def test_engine_modules_do_not_import_qt(module):
    code = f"import sys; sys.path.insert(0, r'{ROOT}'); import {module}; print('PySide6' in sys.modules)"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False", f"{module} pulled in PySide6"
