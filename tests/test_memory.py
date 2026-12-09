import json
from pathlib import Path

from hal.history import GatePoint, append_point, history_path
from hal.memory import (
    digest,
    latest_transcript,
    parse_transcript,
    queue_rows,
    status_counts,
    transcripts,
)


def write_transcript(chats: Path, stamp: str, turns: list[tuple[str, str]]) -> Path:
    chats.mkdir(parents=True, exist_ok=True)
    path = chats / f"chat-{stamp}.md"
    lines = [f"# Companion chat {stamp}", ""]
    for role, text in turns:
        lines += [f"## {role} · 10:00:00", "", text, ""]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def test_transcripts_are_newest_first_and_count_messages(tmp_path):
    write_transcript(tmp_path, "20261208-100000", [("you", "older question")])
    newer = write_transcript(
        tmp_path, "20261209-100000", [("you", "newest question"), ("reviewer", "answer")]
    )
    rows = transcripts(tmp_path)
    assert [row.path for row in rows] == [newer, tmp_path / "chat-20261208-100000.md"]
    assert rows[0].turns == 2
    assert rows[0].preview == "newest question"
    assert rows[0].label().startswith("20261209-100000 · 2 msg")


def test_missing_chats_dir_is_an_empty_history(tmp_path):
    assert transcripts(tmp_path / "nope") == []
    assert latest_transcript(tmp_path / "nope") is None


def test_parse_transcript_survives_a_missing_file(tmp_path):
    row = parse_transcript(tmp_path / "chat-20260101-000000.md")
    assert row.turns == 0 and row.size == 0 and row.preview == ""


def test_latest_transcript_picks_the_newest(tmp_path):
    write_transcript(tmp_path, "20261208-100000", [("you", "a")])
    newest = write_transcript(tmp_path, "20261209-100000", [("you", "b")])
    assert latest_transcript(tmp_path) == newest


def test_digest_without_any_record_is_empty(tmp_path):
    assert digest(tmp_path) == ""


def test_digest_reports_gate_queue_and_runs(tmp_path):
    path = history_path(tmp_path)
    append_point(
        path,
        GatePoint(
            profile="game",
            mode="tour",
            task="bench",
            arm="arm-a",
            p50_ms=12.5,
            p99_ms=20.0,
            passed=True,
        ),
    )
    (tmp_path / "HAL_QUEUE.json").write_text(
        json.dumps([{"status": "pending"}, {"status": "pending"}, {"status": "done"}]),
        encoding="utf-8",
    )
    summaries = tmp_path / "summaries"
    summaries.mkdir()
    (summaries / "run-20261209-120000.md").write_text(
        "\n".join(
            [
                "# Companion run 20261209-120000",
                "",
                "- Status: **IDLE**",
                "- Duration: 1m 5s",
                "- Round: 2 / 5",
            ]
        ),
        encoding="utf-8",
    )

    text = digest(tmp_path, profile="game")
    assert "GATE (game" in text
    assert "1 attempt(s), 1 clean / 0 failed" in text
    assert "arm-a" in text and "p50 12.50" in text and "CLEAN" in text
    assert "QUEUE: 2 pending · 1 done" in text
    assert "20261209-120000 · IDLE · 1m 5s · round 2 / 5" in text
    assert "not from an earlier agent answer" in text


def test_digest_filters_gate_rows_by_profile(tmp_path):
    path = history_path(tmp_path)
    for profile, p50 in (("game", 10.0), ("tooling", 20.0)):
        append_point(
            path,
            GatePoint(profile=profile, arm=f"{profile}-arm", p50_ms=p50, passed=True),
        )
    text = digest(tmp_path, profile="game")
    assert "game-arm" in text
    assert "tooling-arm" not in text


def test_digest_sheds_detail_to_stay_under_the_cap(tmp_path):
    path = history_path(tmp_path)
    for index in range(30):
        append_point(
            path,
            GatePoint(
                profile="game",
                arm=f"arm-{index:02d}-long-name-here",
                task="a rather long task name for the digest to carry",
                p50_ms=10.0 + index,
                passed=index % 2 == 0,
            ),
        )
    text = digest(tmp_path, profile="game", points=30, max_chars=600)
    assert len(text) <= 600
    assert "GATE (game" in text  # the summary line survives the trim
    assert "not from an earlier agent answer" in text


def test_queue_rows_tolerates_missing_and_broken_files(tmp_path):
    assert queue_rows(tmp_path) == []
    (tmp_path / "HAL_QUEUE.json").write_text("{not json", encoding="utf-8")
    assert queue_rows(tmp_path) == []
    (tmp_path / "HAL_QUEUE.json").write_text(json.dumps({"a": 1}), encoding="utf-8")
    assert queue_rows(tmp_path) == []


def test_status_counts_puts_the_biggest_bucket_first():
    rows = [{"status": "done"}, {"status": "pending"}, {"status": "pending"}, {}]
    counts = status_counts(rows)
    assert counts[0] == ("pending", 3)  # a task with no status is a pending task
    assert ("done", 1) in counts
