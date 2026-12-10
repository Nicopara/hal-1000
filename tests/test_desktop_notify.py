"""Windows toasts: what HAL says when a run, an audit, a review or the whole queue ends."""

from __future__ import annotations

import pytest

import hal_app as ec
from hal.engine import Engine, EngineCallbacks
from hal.notify import (
    DESKTOP_DEDUPE_SECONDS,
    Notification,
    DesktopNotifier,
    audit_note,
    desktop_notifier_from_cfg,
    format_message,
    queue_emptied,
    review_note,
    run_end_note,
    selected_events,
    split_message,
    toast_kind,
)


def _text(note) -> str:
    assert note is not None
    return format_message(note)


def _task(status: str = "pending", enabled: bool = True) -> dict:
    task: dict = {"title": "Particle hot path", "status": status}
    if not enabled:
        task["enabled"] = False
    return task


def test_queue_is_emptied_once_every_task_was_attempted():
    assert queue_emptied([_task("done"), _task("failed"), _task("blocked")]) is True


def test_a_task_still_waiting_keeps_the_queue_open():
    assert queue_emptied([_task("done"), _task("pending")]) is False


def test_a_disabled_task_is_never_waited_for():
    assert queue_emptied([_task("done"), _task("pending", enabled=False)]) is True


def test_run_end_note_names_the_outcome_and_the_task_counts():
    tasks = [_task("done"), _task("done"), _task("failed"), _task("pending")]
    note = run_end_note("CONVERGED", tasks, {"latest_ms": 4.55})
    assert note.event == "CONVERGED"
    assert _text(note) == "CONVERGED · 4.55 ms · 2 done, 1 failed, 1 left"


def test_an_emptied_queue_replaces_the_outcome_with_queue_done():
    note = run_end_note("STOPPED", [_task("done"), _task("failed")], {})
    assert _text(note) == "QUEUE DONE · STOPPED · 1 done, 1 failed"


def test_a_run_stopped_with_work_left_says_how_much():
    note = run_end_note("STOPPED", [_task("done"), _task("pending"), _task("pending")], {})
    assert _text(note) == "STOPPED · 1 done, 2 left"


def test_a_pause_is_named_rather_than_left_as_a_bare_error():
    note = run_end_note("ERROR", [_task("done"), _task("pending")], {}, raw_status="PAUSED")
    assert _text(note) == "ERROR · PAUSED · 1 done, 1 left"


def test_a_clean_audit_says_so():
    assert _text(audit_note({"clean": True, "findings": 0})) == "AUDIT DONE · clean"


def test_an_audit_counts_its_findings():
    note = audit_note({"clean": False, "findings": 12, "dropped": 3})
    assert _text(note) == "AUDIT DONE · 12 findings, 3 dropped as unverifiable"


def test_findings_dropped_as_unverifiable_are_not_called_clean():
    note = audit_note({"clean": False, "findings": 0, "dropped": 3})
    assert _text(note) == "AUDIT DONE · 0 findings, 3 dropped as unverifiable"


def test_an_audit_that_never_ran_raises_no_toast():
    assert audit_note(None) is None


def test_a_finished_review_counts_its_critiques():
    critics = [{"verdict": "blocking"}, {"verdict": "clean"}, {"verdict": "clean"}]
    note = review_note({"text": "merged body", "critics": critics})
    assert _text(note) == "REVIEW DONE · 3 critiques, 1 blocking"


def test_a_failed_review_says_it_failed():
    note = review_note({"error": "provider down\nHTTP 500"})
    assert note is not None
    assert note.event == "REVIEW FAILED"
    assert _text(note).endswith("HTTP 500")


def test_an_empty_review_result_raises_no_toast():
    assert review_note({}) is None


def test_selected_events_accepts_groups_and_single_names():
    events = selected_events({"desktop_notify_events": ["queue", "BLOCKED"]})
    assert "QUEUE DONE" in events and "BLOCKED" in events
    assert "CONVERGED" not in events


def test_selected_events_default_to_every_event():
    assert selected_events({}) == selected_events(
        {"desktop_notify_events": ["run", "queue", "audit", "review"]}
    )


@pytest.mark.parametrize(
    "event,kind",
    [
        ("ERROR", "error"),
        ("REVIEW FAILED", "error"),
        ("BLOCKED", "warning"),
        ("STOPPED", "warning"),
        ("CONVERGED", "info"),
        ("QUEUE DONE", "info"),
    ],
)
def test_toast_severity_follows_the_event(event, kind):
    assert toast_kind(event) == kind


# -- whether a toast is due at all ---------------------------------------------


def _notifier(**overrides) -> DesktopNotifier:
    options: dict = {"clock": lambda: 1000.0}
    options.update(overrides)
    return DesktopNotifier(**options)


def test_a_selected_event_reaches_the_toast():
    shown: list = []
    note = Notification(event="QUEUE DONE", detail="CONVERGED · 3 done")
    assert _notifier().send(note, shown.append) is True
    assert [item.event for item in shown] == ["QUEUE DONE"]


def test_an_event_that_is_switched_off_stays_silent():
    shown: list = []
    notifier = _notifier(events=selected_events({"desktop_notify_events": ["run"]}))
    assert notifier.send(Notification(event="AUDIT DONE"), shown.append) is False
    assert shown == []


def test_no_toast_while_hal_is_in_the_foreground():
    shown: list = []
    notifier = _notifier(is_foreground=lambda: True)
    assert notifier.send(Notification(event="CONVERGED"), shown.append) is False
    assert shown == []


def test_quiet_hours_silence_the_desktop_too(monkeypatch):
    monkeypatch.setattr("hal.notify.in_quiet_hours", lambda window: True)
    notifier = _notifier(quiet_hours="23:00-08:00")
    assert notifier.send(Notification(event="CONVERGED"), [].append) is False


def test_the_same_toast_is_not_repeated_within_the_dedupe_window():
    shown: list = []
    now = [1000.0]
    notifier = _notifier(clock=lambda: now[0])
    note = Notification(event="ERROR", detail="round 3")
    assert notifier.send(note, shown.append) is True
    assert notifier.send(note, shown.append) is False
    now[0] += DESKTOP_DEDUPE_SECONDS + 1
    assert notifier.send(note, shown.append) is True
    assert len(shown) == 2


def test_switching_toasts_off_silences_even_a_test():
    shown: list = []
    notifier = _notifier(enabled=False)
    assert notifier.send(Notification(event="TEST"), shown.append, force=True) is False
    assert shown == []


def test_a_test_toast_ignores_foreground_quiet_hours_and_dedupe(monkeypatch):
    monkeypatch.setattr("hal.notify.in_quiet_hours", lambda window: True)
    shown: list = []
    notifier = _notifier(quiet_hours="23:00-08:00", is_foreground=lambda: True)
    note = Notification(event="TEST", detail="desktop notifications wired up")
    assert notifier.send(note, shown.append, force=True) is True
    assert notifier.send(note, shown.append, force=True) is True
    assert len(shown) == 2


def test_config_builds_the_notifier_on_the_shared_quiet_hours():
    notifier = desktop_notifier_from_cfg({"desktop_notify": False, "ntfy_quiet_hours": "22:00-07:00"})
    assert notifier.enabled is False
    assert notifier.quiet_hours == "22:00-07:00"
    assert desktop_notifier_from_cfg({}).enabled is True
    assert desktop_notifier_from_cfg({}).events == selected_events({})


def test_a_toast_is_titled_by_its_event():
    note = Notification(event="AUDIT DONE", detail="12 findings", duration_s=95)
    assert split_message(note) == ("AUDIT DONE", "1m35s · 12 findings")


def test_a_bare_event_has_no_body():
    assert split_message(Notification(event="CONVERGED")) == ("CONVERGED", "")


# -- the engine records what its audit produced --------------------------------


def _audit_engine(tmp_path, monkeypatch) -> Engine:
    monkeypatch.setattr("hal.engine.validate_all", lambda cfg, tasks: [])
    engine = Engine(
        "audit",
        {"repo_path": str(tmp_path), "intent": ""},
        [],
        {},
        EngineCallbacks(),
        base_dir=tmp_path,
    )
    monkeypatch.setattr(engine, "collect_folder_files", lambda repo: ["a.py"])
    return engine


def test_a_clean_audit_is_recorded_as_clean(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    engine = _audit_engine(tmp_path, monkeypatch)
    monkeypatch.setattr(engine, "run_blind_audit_on_files", lambda repo, files, diff_scoped=False: (True, "CLEAN"))
    engine._pipeline()
    assert engine.audit_result == {"clean": True, "findings": 0}


def test_an_audit_records_how_many_findings_survived_verification(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    engine = _audit_engine(tmp_path, monkeypatch)
    monkeypatch.setattr(engine, "run_blind_audit_on_files", lambda repo, files, diff_scoped=False: (False, "report"))
    findings = [{"path": "a.py", "line": 1}, {"path": "a.py", "line": 2}]
    meta = {"format": "json", "dropped": 3, "reasons": []}
    monkeypatch.setattr("hal.engine.parse_findings_report", lambda report, repo: (findings, meta))
    engine._pipeline()
    assert engine.audit_result == {"clean": False, "findings": 2, "dropped": 3}


def test_an_audit_that_cannot_start_leaves_no_result(tmp_path, monkeypatch):
    engine = _audit_engine(tmp_path, monkeypatch)
    monkeypatch.setattr(engine, "collect_folder_files", lambda repo: [])
    engine.audit_result = {"clean": True, "findings": 0}
    engine._pipeline()  # no source files: nothing ran, so the old result must not survive
    assert engine.audit_result is None


# -- the window hands what is due to the tray icon ----------------------------


class _FakeTray:
    def __init__(self) -> None:
        self.messages: list = []

    def supportsMessages(self) -> bool:
        return True

    def isVisible(self) -> bool:
        return True

    def showMessage(self, title, body, icon, msecs) -> None:
        self.messages.append((title, body, icon, msecs))


class _FakeEngine:
    def __init__(self, status: str, metrics: dict) -> None:
        self.final_status = status
        self.metrics = metrics
        self.audit_result: dict | None = None


class _FakeWorker:
    def __init__(self, mode: str, status: str, tasks: list, metrics: dict) -> None:
        self.mode = mode
        self.engine = _FakeEngine(status, metrics)
        self.tasks = tasks
        self._last_status = status


def _window(qapp) -> ec.CompanionApp:
    win = ec.CompanionApp()
    win.cfg["ntfy_quiet_hours"] = ""  # never make a test depend on the wall clock
    win.tray = _FakeTray()
    return win


def _close(win) -> None:
    win._quitting = True
    win.close()


def _texts(tray: _FakeTray) -> list:
    return [(title, body) for title, body, _icon, _msecs in tray.messages]


def test_a_toast_is_titled_by_its_event_on_the_tray_icon(qapp):
    win = _window(qapp)
    try:
        note = Notification(event="AUDIT DONE", detail="12 findings")
        assert win.desktop_toast(note, force=True) is True
        title, body, icon, msecs = win.tray.messages[0]
        assert (title, body) == ("AUDIT DONE", "12 findings")
        assert icon == ec.QSystemTrayIcon.Information
        assert msecs == ec.DESKTOP_TIMEOUT_MS
    finally:
        _close(win)


def test_an_error_toast_carries_the_error_icon(qapp):
    win = _window(qapp)
    try:
        win.desktop_toast(Notification(event="ERROR", detail="round 3"))
        assert win.tray.messages[0][2] == ec.QSystemTrayIcon.Critical
    finally:
        _close(win)


def test_a_finished_grind_raises_one_toast_naming_the_emptied_queue(qapp):
    win = _window(qapp)
    try:
        win.worker = _FakeWorker("grind", "CONVERGED", [{"title": "a", "status": "done"}], {"latest_ms": 4.5})
        win.on_worker_finished()
        assert _texts(win.tray) == [("QUEUE DONE", "CONVERGED · 4.50 ms · 1 done")]
    finally:
        _close(win)


def test_a_grind_stopped_with_work_left_toasts_the_outcome(qapp):
    win = _window(qapp)
    try:
        tasks = [{"title": "a", "status": "done"}, {"title": "b", "status": "pending"}]
        win.worker = _FakeWorker("grind", "STOPPED", tasks, {})
        win.on_worker_finished()
        assert _texts(win.tray) == [("STOPPED", "1 done, 1 left")]
    finally:
        _close(win)


def test_a_finished_audit_toasts_its_finding_count(qapp):
    win = _window(qapp)
    try:
        win.worker = _FakeWorker("audit", "IDLE", [], {})
        win.worker.engine.audit_result = {"clean": False, "findings": 12, "dropped": 0}
        win.on_worker_finished()
        assert _texts(win.tray) == [("AUDIT DONE", "12 findings")]
    finally:
        _close(win)


def test_a_finished_worker_whose_audit_never_ran_raises_no_toast(qapp):
    win = _window(qapp)
    try:
        win.worker = _FakeWorker("audit", "IDLE", [], {})
        win.on_worker_finished()
        assert win.tray.messages == []
    finally:
        _close(win)


def test_a_finished_review_toasts_even_when_it_failed(qapp):
    win = _window(qapp)
    try:
        win._on_three_step_done({"error": "provider down\nHTTP 500"})
        assert _texts(win.tray) == [("REVIEW FAILED", "HTTP 500")]
    finally:
        _close(win)


def test_no_toast_while_hal_is_the_active_window(qapp, monkeypatch):
    win = _window(qapp)
    try:
        monkeypatch.setattr(win, "_hal_is_foreground", lambda: True)
        assert win.desktop_toast(Notification(event="CONVERGED")) is False
        assert win.tray.messages == []
    finally:
        _close(win)


def test_without_a_system_tray_nothing_is_drawn(qapp):
    win = _window(qapp)
    try:
        win.tray = None
        assert win.desktop_toast(Notification(event="CONVERGED"), force=True) is False
    finally:
        _close(win)


def test_toasts_are_on_by_default_and_the_switch_in_setup_turns_them_off(qapp):
    win = _window(qapp)
    try:
        assert win.chk_desktop_notify.isChecked() is True
        win.chk_desktop_notify.setChecked(False)
        assert win.cfg["desktop_notify"] is False
        assert win.desktop_toast(Notification(event="CONVERGED"), force=True) is False
        assert win.tray.messages == []
    finally:
        _close(win)


def test_the_test_button_toasts_even_in_the_foreground(qapp, monkeypatch):
    win = _window(qapp)
    try:
        monkeypatch.setattr(win, "_hal_is_foreground", lambda: True)
        win.on_test_desktop()
        assert _texts(win.tray) == [("TEST", "desktop notifications wired up")]
    finally:
        _close(win)
