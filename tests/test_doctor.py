import os
import sys
from pathlib import Path

from hal.doctor import verify_provider
from hal.providers import ScriptedProvider, command_for, run_text

ROOT = Path(__file__).resolve().parent.parent
ENV = {**os.environ, "PYTHONPATH": str(ROOT)}


def test_default_text_command_is_the_vibe_auditor_invocation():
    cfg = {"auditor_model": "m1"}
    cmd = command_for("auditor", cfg)
    assert cmd[:2] == ["vibe", "-p"]
    assert "--agent" in cmd and "hal-adversarial-auditor" in cmd
    assert cmd[-2:] == ["--model", "m1"]


def test_agent_command_override_wins():
    cfg = {"agent_command_builder": 'my-agent --flag "a b"'}
    assert command_for("builder", cfg) == ["my-agent", "--flag", "a b"]


def test_run_text_uses_the_override_command(tmp_path):
    cfg = {"agent_command_auditor": f'"{sys.executable}" -c "print(\'OK\')"'}
    result = run_text("auditor", "ignored", tmp_path, cfg)
    assert result.rc == 0 and "OK" in result.text


def test_scripted_provider_replays_and_records():
    provider = ScriptedProvider(["one", "two"])
    assert provider("prompt-a").text == "one"
    assert provider("prompt-b").text == "two"
    assert provider.prompts == ["prompt-a", "prompt-b"]


def test_doctor_verifies_a_text_provider(tmp_path):
    cfg = {
        "provider_auditor": "text",
        "agent_command_auditor": f'"{sys.executable}" -c "print(\'OK\')"',
    }
    report = verify_provider(cfg, "auditor", tmp_path)
    assert report.ok is True
    assert "OK" in report.summary()


def test_doctor_reports_a_failing_text_provider(tmp_path):
    cfg = {
        "provider_auditor": "text",
        "agent_command_auditor": f'"{sys.executable}" -c "import sys; sys.exit(2)"',
    }
    report = verify_provider(cfg, "auditor", tmp_path)
    assert report.ok is False


def test_doctor_verifies_the_acp_shim_two_hops(tmp_path):
    cfg = {
        "provider_auditor": "acp",
        "agent_command_auditor": (
            f'"{sys.executable}" -m hal.acp_shim -- '
            f'"{sys.executable}" -c "print(\'OK\')"'
        ),
        "acp_timeout": 30,
    }
    os.environ["PYTHONPATH"] = str(ROOT)
    report = verify_provider(cfg, "auditor", tmp_path)
    assert report.ok is True, report.summary()
    assert report.details["agent"].startswith("hal-text-shim")
    assert report.details["hops"][0].startswith("shim")
    assert report.details["chunks"] >= 1
