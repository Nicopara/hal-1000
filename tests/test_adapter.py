from pathlib import Path

import hal_app as ec


def test_adapter_exposes_engine_surface(qapp):
    worker = ec.PipelineWorker("audit", {"repo_path": ".", "keep_logs": 3}, [], {})
    assert worker.cfg["keep_logs"] == 3
    assert worker.metrics["bugs_found"] == 0
    assert worker.active_proc is None
    assert worker.tasks == []


def test_worker_crash_is_caught_and_reported(monkeypatch, qapp):
    worker = ec.PipelineWorker("audit", {"repo_path": ".", "keep_logs": 2}, [], {})
    statuses = []
    logs = []
    worker.status_changed.connect(statuses.append)
    worker.log_line.connect(lambda tag, text: logs.append((tag, text)))

    def boom():
        raise RuntimeError("synthetic pipeline crash")

    monkeypatch.setattr(worker.engine, "run", boom)
    worker.run()
    assert "ERROR" in statuses
    assert any(tag == "err" and "synthetic pipeline crash" in text for tag, text in logs)


def test_worker_writes_runlog_and_summary(monkeypatch, qapp, tmp_path):
    monkeypatch.setattr(ec, "APP_DIR", tmp_path)
    worker = ec.PipelineWorker(
        "audit", {"repo_path": str(tmp_path), "keep_logs": 2}, [], {}
    )
    worker.run()
    logs = list((tmp_path / "logs").glob("run-*.log"))
    summaries = list((tmp_path / "summaries").glob("run-*.md"))
    assert len(logs) == 1 and len(summaries) == 1
    assert "Status" in summaries[0].read_text(encoding="utf-8")
