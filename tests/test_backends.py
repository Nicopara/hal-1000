import os
import sys
from pathlib import Path

import pytest

from hal import backends
from hal.backends import (
    Backend,
    detect_candidates,
    probe_backend,
    resolve_chat_backend,
)

ROOT = Path(__file__).resolve().parent.parent
ENV = {**os.environ, "PYTHONPATH": str(ROOT)}

# Answers the probe prompt like a healthy agent.
GOOD_AGENT = r"""
import json, sys
for line in sys.stdin:
    msg = json.loads(line)
    method, mid = msg.get("method"), msg.get("id")
    if method == "initialize":
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": 1, "agentInfo": {"name": "good", "version": "1"},
            "agentCapabilities": {}, "authMethods": []}}), flush=True)
    elif method == "session/new":
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": {"sessionId": "s1"}}), flush=True)
    elif method == "session/prompt":
        print(json.dumps({"jsonrpc": "2.0", "method": "session/update", "params": {
            "sessionId": "s1", "update": {"sessionUpdate": "agent_message_chunk",
                                          "content": {"type": "text", "text": "READY"}}}}), flush=True)
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": {"stopReason": "end_turn"}}), flush=True)
    elif mid is not None:
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "no"}}), flush=True)
"""

# Dies at session/new the way the retired Gemini OAuth tier does.
AUTH_DEAD_AGENT = r"""
import json, sys
for line in sys.stdin:
    msg = json.loads(line)
    method, mid = msg.get("method"), msg.get("id")
    if method == "initialize":
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": 1, "agentInfo": {"name": "dead", "version": "1"},
            "agentCapabilities": {}, "authMethods": [{"id": "oauth-personal"}]}}), flush=True)
    elif method == "session/new":
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "error": {
            "code": -32000, "message": "This client is no longer supported"}}), flush=True)
    elif mid is not None:
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": {}}), flush=True)
"""

# Answers, but with nothing in it.
EMPTY_AGENT = GOOD_AGENT.replace('"text": "READY"', '"text": ""')


def _script(tmp_path: Path, name: str, body: str) -> list[str]:
    path = tmp_path / f"{name}.py"
    path.write_text(body, encoding="utf-8")
    return [sys.executable, str(path)]


def _no_path(monkeypatch):
    monkeypatch.setattr(backends.shutil, "which", lambda _name: None)


def test_explicit_command_wins_and_advertises_vision(tmp_path, monkeypatch):
    _no_path(monkeypatch)
    cfg = {"agent_command_chat": '"' + sys.executable + '" ' + str(tmp_path / "x.py")}
    candidates = detect_candidates(cfg)
    assert [c.name for c in candidates] == ["configured"]
    assert candidates[0].supports_images is True


def test_detection_order_prefers_antigravity_then_gemini_then_codex_then_vibe(monkeypatch):
    def fake_which(name):
        return {
            "agy": "/bin/agy",
            "gemini": "/bin/gemini",
            "codex": "/bin/codex",
            "vibe": "/bin/vibe",
        }.get(name)

    monkeypatch.setattr(backends.shutil, "which", fake_which)
    candidates = detect_candidates({})
    assert [c.name for c in candidates] == ["antigravity", "gemini", "codex", "vibe"]
    assert [c.supports_images for c in candidates] == [True, True, False, False]
    assert candidates[0].command[1:] == ["acp"]


def test_detection_skips_missing_binaries(monkeypatch):
    monkeypatch.setattr(backends.shutil, "which", lambda name: "/bin/vibe" if name == "vibe" else None)
    assert [c.name for c in detect_candidates({})] == ["vibe"]


def test_probe_accepts_a_healthy_agent(tmp_path):
    ok, reason = probe_backend(Backend("good", _script(tmp_path, "good", GOOD_AGENT)), tmp_path)
    assert ok is True
    assert "answered" in reason


def test_probe_rejects_a_dead_credential(tmp_path):
    ok, reason = probe_backend(Backend("dead", _script(tmp_path, "dead", AUTH_DEAD_AGENT)), tmp_path)
    assert ok is False
    assert "no longer supported" in reason


def test_probe_rejects_an_empty_reply(tmp_path):
    ok, reason = probe_backend(Backend("empty", _script(tmp_path, "empty", EMPTY_AGENT)), tmp_path)
    assert ok is False
    assert "empty reply" in reason


def test_probe_rejects_a_missing_binary(tmp_path):
    ok, reason = probe_backend(Backend("ghost", ["definitely-not-here-xyz"]), tmp_path)
    assert ok is False
    assert "not found" in reason.lower() or "no such" in reason.lower()


def test_resolve_falls_through_to_the_first_working_backend(tmp_path, monkeypatch):
    dead = _script(tmp_path, "dead", AUTH_DEAD_AGENT)
    good = _script(tmp_path, "good", GOOD_AGENT)
    monkeypatch.setattr(
        backends,
        "detect_candidates",
        lambda _cfg: [Backend("dead", dead, supports_images=True), Backend("good", good)],
    )
    cfg: dict = {}
    backend, report = resolve_chat_backend(cfg, tmp_path)
    assert backend is not None and backend.name == "good"
    assert [(name, ok) for name, ok, _reason in report] == [("dead", False), ("good", True)]
    assert cfg["chat_backend_name"] == "good"


def test_resolve_reports_nothing_usable(tmp_path, monkeypatch):
    dead = _script(tmp_path, "dead", AUTH_DEAD_AGENT)
    monkeypatch.setattr(backends, "detect_candidates", lambda _cfg: [Backend("dead", dead)])
    backend, report = resolve_chat_backend({}, tmp_path)
    assert backend is None
    assert report[0][1] is False


def test_resolve_remembers_the_winner_without_reprobing(tmp_path, monkeypatch):
    monkeypatch.setattr(
        backends,
        "detect_candidates",
        lambda _cfg: [Backend("dead", ["definitely-not-here-xyz"]), Backend("good", ["whatever"])],
    )
    called: list[str] = []

    def fake_probe(backend, _cwd, **_kwargs):
        called.append(backend.name)
        ready = backend.name == "good"
        return ready, "answered" if ready else "credential retired"

    monkeypatch.setattr(backends, "probe_backend", fake_probe)
    cfg = {"chat_backend_name": "good"}
    backend, report = resolve_chat_backend(cfg, tmp_path)
    assert backend is not None and backend.name == "good"
    assert report == [] and called == []
    # A forced re-probe ignores the remembered name and walks the list.
    backend, report = resolve_chat_backend(cfg, tmp_path, force=True)
    assert called == ["dead", "good"]
    assert backend is not None and backend.name == "good"


def test_resolve_with_no_candidates_is_an_error_not_a_crash(tmp_path, monkeypatch):
    monkeypatch.setattr(backends, "detect_candidates", lambda _cfg: [])
    log: list[tuple[str, str]] = []
    backend, report = resolve_chat_backend({}, tmp_path, log=lambda level, text: log.append((level, text)))
    assert backend is None and report == []
    assert any(level == "err" for level, _text in log)
