"""Handoff files and the task they become."""

from __future__ import annotations

from pathlib import Path

import pytest

from hal.handoff import (
    Handoff,
    handoff_message,
    handoff_task,
    read_handoff,
    write_handoff,
)


def test_write_and_read_roundtrip(tmp_path):
    handoff = Handoff(kind="finding", payload={"title": "T", "file": "A.cs"}, profile={"id": "p"})
    path = write_handoff(tmp_path / "handoff", handoff)
    assert path.is_file()
    loaded = read_handoff(path)
    assert loaded is not None
    assert loaded.kind == "finding"
    assert loaded.payload["title"] == "T"
    assert loaded.profile["id"] == "p"
    assert loaded.created_at


def test_unknown_kind_is_rejected():
    with pytest.raises(ValueError):
        Handoff(kind="nonsense")


def test_missing_or_broken_handoff_reads_none(tmp_path):
    assert read_handoff("") is None
    assert read_handoff(tmp_path / "gone.json") is None
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert read_handoff(broken) is None
    wrong = tmp_path / "wrong.json"
    wrong.write_text('{"kind": "nope"}', encoding="utf-8")
    assert read_handoff(wrong) is None


def test_finding_becomes_a_pending_task():
    handoff = Handoff(kind="finding", payload={"title": "Lock in loop", "severity": "LOW"}, source_workspace="C:/w/main")
    task = handoff_task(handoff)
    assert task["status"] == "pending"
    assert task["severity"] == "LOW"
    assert task["source"] == "window:main"


def test_task_handoff_without_a_title_derives_one():
    handoff = Handoff(kind="task", payload={"details": "First line is the title\nsecond"})
    task = handoff_task(handoff)
    assert task["title"] == "First line is the title"
    assert task["status"] == "pending"


def test_message_handoff_goes_to_the_composer_not_the_queue():
    handoff = Handoff(kind="message", payload={"text": "  review this  "})
    assert handoff_task(handoff) is None
    assert handoff_message(handoff) == "review this"
    assert handoff_message(Handoff(kind="task", payload={})) == ""
