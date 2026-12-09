import os
import sys
from pathlib import Path

import pytest

from hal.acp import AcpClient, AcpError, allow_all, deny_all

ROOT = Path(__file__).resolve().parent.parent
ENV = {**os.environ, "PYTHONPATH": str(ROOT)}

FAKE_AGENT = r'''
import json, sys

for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get("method")
    mid = msg.get("id")
    if method == "initialize":
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": 1,
            "agentInfo": {"name": "fake-agent", "version": "1.0"},
            "agentCapabilities": {}, "authMethods": []}}), flush=True)
    elif method == "session/new":
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": {"sessionId": "s-1"}}), flush=True)
    elif method == "session/prompt":
        print(json.dumps({"jsonrpc": "2.0", "id": 900, "method": "session/request_permission",
                          "params": {"sessionId": "s-1", "toolCall": {"title": "write file", "kind": "edit"},
                                     "options": [{"optionId": "allow-1", "name": "Allow", "kind": "allow_once"},
                                                 {"optionId": "deny-1", "name": "Deny", "kind": "reject_once"}]}}), flush=True)
        answer = json.loads(sys.stdin.readline())
        granted = answer.get("result", {}).get("outcome", {}).get("outcome") == "selected"
        print(json.dumps({"jsonrpc": "2.0", "method": "session/update", "params": {
            "sessionId": "s-1", "update": {"sessionUpdate": "agent_message_chunk",
                                           "content": {"type": "text", "text": "granted" if granted else "denied"}}}}), flush=True)
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": {"stopReason": "end_turn"}}), flush=True)
    elif mid is not None:
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "nope"}}), flush=True)
'''


def _fake_agent(tmp_path: Path) -> list[str]:
    script = tmp_path / "fake_agent.py"
    script.write_text(FAKE_AGENT, encoding="utf-8")
    return [sys.executable, str(script)]


def _run_client(tmp_path: Path, policy):
    client = AcpClient(_fake_agent(tmp_path), tmp_path, timeout=20, policy=policy, env=ENV)
    with client:
        info = client.initialize()
        session = client.new_session()
        result = client.prompt(session, "hello")
    return info, result


def test_acp_handshake_session_and_streamed_reply(tmp_path):
    info, result = _run_client(tmp_path, allow_all)
    assert info["agentInfo"]["name"] == "fake-agent"
    assert result.stop_reason == "end_turn"
    assert result.text == "granted"
    assert result.chunks == 1


def test_permission_policy_can_deny(tmp_path):
    _info, result = _run_client(tmp_path, deny_all)
    assert result.text == "denied"


def test_missing_agent_binary_is_reported(tmp_path):
    client = AcpClient(["definitely-not-a-real-agent-xyz"], tmp_path, timeout=5)
    with pytest.raises(AcpError):
        client.start()
