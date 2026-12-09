import os
import sys
from pathlib import Path

import pytest

from hal.acp import AcpClient, AcpError

ROOT = Path(__file__).resolve().parent.parent
ENV = {**os.environ, "PYTHONPATH": str(ROOT)}


def _shim(wrapped: list[str]) -> list[str]:
    return [sys.executable, "-m", "hal.acp_shim", "--", *wrapped]


def _run(tmp_path: Path, wrapped: list[str]):
    client = AcpClient(_shim(wrapped), tmp_path, timeout=30, env=ENV)
    with client:
        info = client.initialize()
        session = client.new_session()
        result = client.prompt(session, "ignored prompt")
    return info, result


def test_shim_reports_itself_and_streams_wrapped_cli_output(tmp_path):
    info, result = _run(
        tmp_path,
        [sys.executable, "-c", "print('hello'); print('world')"],
    )
    assert info["agentInfo"]["name"] == "hal-text-shim"
    assert result.stop_reason == "end_turn"
    assert "hello" in result.text and "world" in result.text
    assert result.chunks >= 2


def test_shim_forwards_the_prompt_on_stdin(tmp_path):
    script = tmp_path / "echo_stdin.py"
    script.write_text("import sys; print(sys.stdin.read().strip().upper())", encoding="utf-8")
    _info, result = _run(tmp_path, [sys.executable, str(script)])
    assert "IGNORED PROMPT" in result.text


def test_shim_turns_a_failing_cli_into_an_acp_error(tmp_path):
    client = AcpClient(
        _shim([sys.executable, "-c", "import sys; print('bad thing'); sys.exit(3)"]),
        tmp_path,
        timeout=30,
        env=ENV,
    )
    with client:
        client.initialize()
        session = client.new_session()
        with pytest.raises(AcpError) as excinfo:
            client.prompt(session, "ignored")
    assert "exited with 3" in str(excinfo.value)
    assert "bad thing" in str(excinfo.value)


def test_shim_rejects_unknown_methods(tmp_path):
    client = AcpClient(_shim([sys.executable, "-c", "print('x')"]), tmp_path, timeout=30, env=ENV)
    with client:
        client.initialize()
        with pytest.raises(AcpError) as excinfo:
            client._request("session/bogus", {})
    assert "unsupported" in str(excinfo.value)
