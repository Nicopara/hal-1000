"""Agent -> backend readout: who runs on the ACP backend and who runs on text providers."""

from __future__ import annotations

from pathlib import Path

import hal_app as ec
from hal.chat import ChatSession, ChatThread


def _win(qapp):
    return ec.CompanionApp()


def test_text_provider_labels_itself_instead_of_not_probed():
    cfg = {"provider_chat": "text"}
    session = ChatSession(cfg, Path("."), ChatThread(Path(".")))
    assert session.describe().startswith("text · vibe CLI")
    assert "turn(s)" in session.describe()


def test_text_provider_with_a_configured_command_says_so():
    cfg = {"provider_chat": "text", "agent_command_chat": "my-agent --flag"}
    session = ChatSession(cfg, Path("."), ChatThread(Path(".")))
    assert "configured CLI" in session.describe()


class _Backend:
    def label(self) -> str:
        return "vibe (shim)"


class _Session:
    backend = _Backend()


def test_agent_line_separates_acp_side_from_the_engine(qapp):
    win = _win(qapp)
    try:
        win.cfg["provider_auditor"] = "text"
        win.cfg["auditor_model"] = "glm-4.6"
        win.chat_session = _Session()
        line = win.agent_backend_line()
        assert "chat · critics · writer: vibe (shim)" in line
        assert "audit · builder: text · glm-4.6" in line
    finally:
        win.chat_session = None
        win.close()


def test_agent_line_reports_the_text_chat_path(qapp):
    win = _win(qapp)
    try:
        win.chat_session = None
        win.cfg["provider_chat"] = "text"
        assert "text · vibe CLI" in win.agent_backend_line()
        win.cfg["agent_command_chat"] = "custom --acp"
        assert "text · configured CLI" in win.agent_backend_line()
    finally:
        win.close()


def test_labels_refresh_on_the_window_and_the_drawer(qapp):
    win = _win(qapp)
    try:
        win.cfg["provider_chat"] = "text"
        win.refresh_agent_labels()
        assert "text · vibe CLI" in win.lbl_agents.text()
        assert win.review_drawer.lbl_agents.text() == win.lbl_agents.text()
    finally:
        win.close()
