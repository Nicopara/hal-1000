"""The chat header never clips: the roster gets a line of its own, below the reviewer's title.

Offscreen has no real font (every glyph is a box), so these tests check the layout's shape, not
whether text fits; whether it fits is measured with real fonts before a README screenshot.
"""

from __future__ import annotations

import pytest

import hal_app as ec

ROSTER = "chat · critics · writer: vibe (shim)   |   audit · builder: text · a-long-model-name"


def _window(qapp, width: int):
    win = ec.CompanionApp()
    win.lbl_agents.setText(ROSTER)
    win.resize(width, 860)
    win.show()
    qapp.processEvents()
    return win


def _close(win) -> None:
    win._quitting = True
    win.close()


def _reviewer_title(win):
    panel = win.lbl_agents.parentWidget()
    return next(
        label
        for label in panel.findChildren(ec.QLabel)
        if label.text().startswith("ADVERSARIAL REVIEWER")
    )


@pytest.mark.parametrize("width", [1360, 1760])
def test_the_roster_gets_the_whole_width_of_the_panel(qapp, width):
    # Nothing else competes for its line, so however long the roster gets, it has all the room.
    win = _window(qapp, width)
    try:
        panel = win.lbl_agents.parentWidget()
        assert win.lbl_agents.width() >= panel.width() - 24
    finally:
        _close(win)


def test_the_roster_sits_below_the_header_row(qapp):
    win = _window(qapp, 1360)
    try:
        title = _reviewer_title(win)
        assert win.lbl_agents.y() > title.y() + title.height()
    finally:
        _close(win)


def test_a_long_roster_never_widens_the_chat_pane(qapp):
    win = ec.CompanionApp()
    before = win.lbl_chat_meta.parentWidget().minimumSizeHint().width()
    win.lbl_agents.setText("model · " + "x" * 400)
    try:
        assert win.lbl_agents.sizePolicy().horizontalPolicy() == ec.QSizePolicy.Policy.Ignored
        assert win.lbl_chat_meta.parentWidget().minimumSizeHint().width() == before
    finally:
        _close(win)
