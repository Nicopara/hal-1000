import sys
from pathlib import Path

from hal import proc


def test_broken_pipe_on_huge_payload_does_not_raise():
    rc, out = proc.run_process(
        [sys.executable, "-c", "import sys; sys.exit(3)"],
        Path.cwd(),
        stdin_text="x" * 12_000_000,
    )
    assert rc == 3
    assert isinstance(out, str)


def test_retry_on_transport_failure_without_output(monkeypatch):
    calls = []
    sequence = [(127, "", True, False), (0, "OK", False, True)]

    def fake_run_once(*args, **kwargs):
        calls.append(1)
        return sequence[len(calls) - 1]

    monkeypatch.setattr(proc, "run_once", fake_run_once)
    monkeypatch.setattr(proc.time, "sleep", lambda _s: None)
    logs = []
    rc, out = proc.run_process(["fake"], Path.cwd(), retries=1, log=lambda l, t: logs.append((l, t)))
    assert (rc, out) == (0, "OK")
    assert len(calls) == 2
    assert any("retry 1/1" in text for _level, text in logs)


def test_no_retry_when_child_answered(monkeypatch):
    calls = []
    monkeypatch.setattr(
        proc,
        "run_once",
        lambda *a, **k: (calls.append(1), (1, "Error: context length exceeded", True, True))[1],
    )
    monkeypatch.setattr(proc.time, "sleep", lambda _s: None)
    rc, out = proc.run_process(["fake"], Path.cwd(), retries=3)
    assert rc == 1 and "context length" in out
    assert len(calls) == 1


def test_stop_short_circuits(monkeypatch):
    rc, out = proc.run_process(["fake"], Path.cwd(), should_stop=lambda: True)
    assert rc == 130 and "Stopped" in out
