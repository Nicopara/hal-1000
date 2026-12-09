"""Frame inspector: the dialog reads a real artifact, the chart paints, the button routes."""

from __future__ import annotations

import json

import hal_app as ec


def _arm(tmp_path, name: str = "task1_r1_1", frames: int = 30):
    repo = tmp_path / "repo"
    folder = repo / "Artifacts" / "audit" / name
    folder.mkdir(parents=True)
    rows = [
        {"t": round(index / 60, 3), "mode": "walk", "frameMs": 16.0 + index * 0.1, "rss": 1048576, "meshes": 40 + index}
        for index in range(frames)
    ]
    rows.append({"t": 1.0, "mode": "walk", "frameMs": 120.0, "rss": 1048576, "meshes": 900})
    payload = {"frames": len(rows), "p50Ms": 17.0, "p99Ms": 120.0, "series": rows}
    (folder / "seed1001_r1.json").write_text(json.dumps(payload), encoding="utf-8")
    return repo


def test_inspect_frames_button_exists(qapp):
    win = ec.CompanionApp()
    try:
        assert win.btn_frames.text() == "Inspect Frames"
    finally:
        win.close()


def test_inspect_frames_needs_a_repo_path(qapp):
    win = ec.CompanionApp()
    try:
        win.cfg["repo_path"] = ""
        logs: list[tuple[str, str]] = []
        win.append_log = lambda level, text: logs.append((level, text))
        win.open_frame_inspector()
        assert logs and "Godot repo path" in logs[0][1]
    finally:
        win.close()


def test_inspect_frames_opens_on_the_configured_repo(tmp_path, qapp, monkeypatch):
    repo = _arm(tmp_path)
    win = ec.CompanionApp()
    seen: list[tuple] = []

    class StubDialog:
        def __init__(self, path, history, parent):
            seen.append((path, history, parent))

        def exec(self):
            return 0

    monkeypatch.setattr(ec, "FrameSeriesDialog", StubDialog)
    try:
        win.cfg["repo_path"] = str(repo)
        win.open_frame_inspector()
        assert seen and seen[0][0] == repo
    finally:
        win.close()


def test_frame_dialog_reads_an_attempt(tmp_path, qapp):
    repo = _arm(tmp_path)
    dialog = ec.FrameSeriesDialog(repo, [{"arm": "task1_r1_1", "task": "particles"}])
    try:
        assert dialog.cb_arm.count() == 1
        assert "particles" in dialog.cb_arm.itemText(0)
        assert dialog.cb_artifact.count() == 1
        assert len(dialog.chart.frames) == 31
        assert "recomputed from series" in dialog.lbl_stats.text()
        assert "artifact claims" in dialog.lbl_stats.text()
        assert "Worst frames" in dialog.lbl_worst.text()
        assert not dialog.chart.grab().isNull()
    finally:
        dialog.close()


def test_frame_dialog_without_attempts(tmp_path, qapp):
    repo = tmp_path / "repo"
    repo.mkdir()
    dialog = ec.FrameSeriesDialog(repo)
    try:
        assert dialog.cb_arm.count() == 0
        assert "No Artifacts/audit folder" in dialog.lbl_stats.text()
        assert not dialog.chart.grab().isNull()
    finally:
        dialog.close()


def test_frame_dialog_reports_an_artifact_without_a_series(tmp_path, qapp):
    repo = tmp_path / "repo"
    folder = repo / "Artifacts" / "audit" / "arm_bare"
    folder.mkdir(parents=True)
    (folder / "seed1001_r1.json").write_text(json.dumps({"frames": 0}), encoding="utf-8")
    dialog = ec.FrameSeriesDialog(repo)
    try:
        assert dialog.cb_artifact.count() == 1
        assert "no 'series' array" in dialog.lbl_stats.text()
    finally:
        dialog.close()
