import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
from PySide6.QtCore import QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture(autouse=True)
def isolated_app_state(tmp_path, monkeypatch):
    """Keep tests away from the user's live config and queue.

    UI tests build real windows, and every handler that saves settings writes CONFIG_FILE. Without
    this, a test that switches the theme or the whimsy level edits the config the app actually uses.
    """
    import hal_app as ec

    # A missing config means the app boots on its code defaults: deterministic, and it cannot
    # inherit a theme or whimsy level that a previous run happened to save.
    config = tmp_path / "hal_config.json"
    queue = tmp_path / "HAL_QUEUE.json"
    monkeypatch.setattr(ec, "CONFIG_FILE", config)
    monkeypatch.setattr(ec, "QUEUE_FILE", queue)
    # Profiles, run artifacts and captures also live beside the app.
    monkeypatch.setattr(ec, "APP_DIR", tmp_path)
    yield config
    # CompanionApp spawns parentless top-level widgets (menus, frames, whimsy
    # buttons) that outlive the window a test deleteLater()s; without flushing
    # deferred deletions they accumulate across tests and every later window
    # construction gets slower (measured: 0.1s growing past 7s per test).
    app = QApplication.instance()
    if app is not None:
        for widget in list(app.topLevelWidgets()):
            try:
                widget.deleteLater()
            except RuntimeError:
                pass  # already destroyed by the test's own teardown
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
