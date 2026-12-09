import time
from pathlib import Path

from hal.notify import Notification, Notifier, format_message, in_quiet_hours


def _clock(minutes_into_day: int):
    moment = time.struct_time((2026, 1, 1, minutes_into_day // 60, minutes_into_day % 60, 0, 0, 0, 0))
    return moment


def test_message_is_minimal_and_has_no_paths():
    note = Notification(event="CONVERGED", task="Particle hot path", verdict="CLEAN", median_ms=4.55, cost_usd=0.42, duration_s=192)
    message = format_message(note)
    assert message.startswith("CONVERGED")
    assert "4.55 ms" in message and "$0.42" in message and "3m12s" in message
    assert "C:\\" not in message and "Documents" not in message


def test_quiet_hours_wrap_midnight():
    assert in_quiet_hours("23:00-08:00", _clock(23 * 60 + 30)) is True
    assert in_quiet_hours("23:00-08:00", _clock(7 * 60 + 59)) is True
    assert in_quiet_hours("23:00-08:00", _clock(8 * 60)) is False
    assert in_quiet_hours("23:00-08:00", _clock(12 * 60)) is False
    assert in_quiet_hours("", _clock(12 * 60)) is False
    assert in_quiet_hours("bad-window", _clock(12 * 60)) is False


def test_disabled_without_topic(monkeypatch):
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    notifier = Notifier("", sender=lambda topic, message: True)
    assert notifier.enabled is False
    assert notifier.send(Notification(event="CONVERGED")) is False


def test_topic_can_come_from_environment(monkeypatch):
    monkeypatch.setenv("NTFY_TOPIC", "env-topic")
    notifier = Notifier("", sender=lambda topic, message: topic == "env-topic")
    assert notifier.enabled is True
    assert notifier.send(Notification(event="CONVERGED")) is True


def test_dedupe_suppresses_repeats():
    sent = []
    now = [1000.0]
    notifier = Notifier("t", sender=lambda topic, msg: sent.append(msg) or True, clock=lambda: now[0])
    note = Notification(event="CONVERGED")
    assert notifier.send(note) is True
    assert notifier.send(note) is False
    now[0] += 61
    assert notifier.send(note) is True
    assert len(sent) == 2


def test_quiet_hours_suppress_sending(monkeypatch):
    monkeypatch.setattr("hal.notify.in_quiet_hours", lambda window: True)
    notifier = Notifier("t", quiet_hours="23:00-08:00", sender=lambda topic, msg: True)
    assert notifier.send(Notification(event="CONVERGED")) is False


def test_retries_then_succeeds(monkeypatch):
    calls = []

    def flaky(topic, message):
        calls.append(1)
        return len(calls) >= 3

    monkeypatch.setattr("hal.notify.time.sleep", lambda _s: None)
    notifier = Notifier("t", sender=flaky, retries=2)
    assert notifier.send(Notification(event="CONVERGED")) is True
    assert len(calls) == 3


def test_sender_exception_is_swallowed(monkeypatch):
    monkeypatch.setattr("hal.notify.time.sleep", lambda _s: None)

    def boom(topic, message):
        raise RuntimeError("network down")

    notifier = Notifier("t", sender=boom, retries=1)
    assert notifier.send(Notification(event="ERROR")) is False


def test_async_send_joins(tmp_path):
    sent = []
    notifier = Notifier("t", sender=lambda topic, msg: sent.append(msg) or True)
    thread = notifier.send_async(Notification(event="CONVERGED"))
    thread.join(timeout=5)
    assert sent
