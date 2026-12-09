from pathlib import Path

from hal.ledger import Ledger, LedgerEntry


def test_append_and_render(tmp_path):
    ledger = Ledger(tmp_path / "Documentation" / "audit" / "ledger.jsonl")
    assert ledger.append(LedgerEntry(task="Fix particles", commit="abc123", verdict="CLEAN", before_ms=4.7, after_ms=3.9))
    markdown = ledger.sync_markdown()
    body = markdown.read_text(encoding="utf-8")
    assert "Fix particles" in body and "abc123" in body and "4.7" in body


def test_append_is_idempotent_per_task_and_commit(tmp_path):
    ledger = Ledger(tmp_path / "ledger.jsonl")
    entry = LedgerEntry(task="Fix particles", commit="abc123")
    assert ledger.append(entry) is True
    assert ledger.append(entry) is False
    assert len(ledger.entries()) == 1


def test_same_task_with_new_commit_is_recorded(tmp_path):
    ledger = Ledger(tmp_path / "ledger.jsonl")
    ledger.append(LedgerEntry(task="Fix particles", commit="abc123"))
    assert ledger.append(LedgerEntry(task="Fix particles", commit="def456")) is True
    assert len(ledger.entries()) == 2


def test_bad_lines_are_ignored(tmp_path):
    path = tmp_path / "ledger.jsonl"
    path.write_text('{"task": "ok", "commit": "1"}\nnot json\n', encoding="utf-8")
    ledger = Ledger(path)
    assert len(ledger.entries()) == 1
