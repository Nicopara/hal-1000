from pathlib import Path

from hal.power import action_command, guards_ok, perform


def test_action_commands():
    assert action_command("sleep") == ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"]
    assert action_command("lock") == ["rundll32.exe", "user32.dll,LockWorkStation"]
    assert action_command("hibernate") == ["shutdown", "/h"]
    assert action_command("shutdown") == ["shutdown", "/s", "/t", "0"]
    assert action_command("none") is None
    assert action_command("sleep", override="my-tool --suspend") == ["my-tool", "--suspend"]


def test_guards_refuse_unsafe_states():
    ok, why = guards_ok("sleep", active_proc=object(), pending_tasks=0, dirty_files=[])
    assert ok is False and "child process" in why
    ok, why = guards_ok("sleep", active_proc=None, pending_tasks=2, dirty_files=[])
    assert ok is False and "pending" in why
    ok, why = guards_ok("sleep", active_proc=None, pending_tasks=0, dirty_files=["a.cs"])
    assert ok is False and "uncommitted" in why
    ok, why = guards_ok("none", active_proc=None, pending_tasks=0, dirty_files=[])
    assert ok is False and "none" in why
    ok, why = guards_ok("sleep", active_proc=None, pending_tasks=0, dirty_files=[])
    assert ok is True


def test_dry_run_does_not_execute():
    calls = []
    ok, message = perform("sleep", dry_run=True, runner=lambda *a, **k: calls.append(1))
    assert ok is True and "would run" in message and calls == []


def test_perform_runs_the_mapped_command():
    calls = []
    ok, message = perform("lock", runner=lambda cmd, **kw: calls.append(cmd))
    assert ok is True
    assert calls == [["rundll32.exe", "user32.dll,LockWorkStation"]]


def test_override_wins_over_action():
    calls = []
    perform("sleep", override="custom.exe /sleep", runner=lambda cmd, **kw: calls.append(cmd))
    assert calls == [["custom.exe", "/sleep"]]


def test_none_action_is_refused():
    ok, message = perform("none")
    assert ok is False and "none" in message
