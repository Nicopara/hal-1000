from pathlib import Path

from hal.runlog import RunLog


def test_runlog_writes_lines_and_summary(tmp_path):
    log = RunLog(tmp_path, "grind", Path("C:/repo"), keep=5)
    log.write("sys", "starting")
    log.write("err", "line one\nline two")
    log.finish("CONVERGED", {"round": "2 / 5", "latest_ms": 12.5, "bugs_fixed": 1}, [
        {"title": "Fix the particles", "severity": "HIGH", "status": "done"}
    ])

    body = log.log_path.read_text(encoding="utf-8")
    assert "[sys] starting" in body
    assert "[err] line one" in body and "[err] line two" in body

    summary = log.summary_path.read_text(encoding="utf-8")
    assert "CONVERGED" in summary
    assert "Fix the particles" in summary
    assert "12.5 ms" in summary


def test_runlog_prunes_to_keep(tmp_path):
    logs = tmp_path / "logs"
    summaries = tmp_path / "summaries"
    logs.mkdir()
    summaries.mkdir()
    for index in range(6):
        (logs / f"run-2020010{index}-000000.log").write_text("old", encoding="utf-8")
        (summaries / f"run-2020010{index}-000000.md").write_text("old", encoding="utf-8")

    log = RunLog(tmp_path, "audit", Path("C:/repo"), keep=3)
    log.write("sys", "new run")
    log.finish("IDLE", {}, [])

    assert len(list(logs.glob("run-*.log"))) == 3
    assert len(list(summaries.glob("run-*.md"))) == 3
    assert log.log_path.exists()
