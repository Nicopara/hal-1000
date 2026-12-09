"""Frame series: tolerant parsing, percentiles, hitch detection, artifact discovery."""

from __future__ import annotations

import json
from pathlib import Path

from hal.frames import (
    Frame,
    artifact_label,
    find_arms,
    find_artifacts,
    load_artifact,
    load_frames,
    percentile,
    extract_frames,
    summarize,
)


def _row(frame_ms: float, mode: str = "walk", **kw) -> dict:
    base = {
        "t": round(kw.pop("t", frame_ms / 1000), 3),
        "mode": mode,
        "frameMs": frame_ms,
        "rss": 262144000,
        "meshes": 300,
        "procMs": 1.0,
        "physMs": 0.5,
        "alt": 10.0,
        "clipped": False,
    }
    base.update(kw)
    return base


def _artifact(rows: list[dict], **kw) -> dict:
    base = {"p50Ms": 10.0, "p99Ms": 20.0, "frames": len(rows), "series": rows}
    base.update(kw)
    return base


# --- parsing ---------------------------------------------------------------


def test_percentile_interpolates():
    assert percentile([1.0], 0.5) == 1.0
    assert percentile([], 0.99) == 0.0
    assert percentile([1.0, 2.0, 3.0, 4.0], 0.5) == 2.5
    assert percentile([1.0, 2.0, 3.0, 4.0], 1.0) == 4.0
    assert percentile([1.0, 2.0], 0.0) == 1.0


def test_missing_keys_default_instead_of_raising():
    frame = Frame.from_row({"mode": "walk"})
    assert frame.frame_ms == 0.0
    assert frame.mode == "walk"
    assert frame.clipped is False


def test_non_dict_rows_are_ignored():
    frames = [Frame.from_row(row) for row in [None, "x", {"frameMs": 4.0}]]
    assert [f.frame_ms for f in frames] == [0.0, 0.0, 4.0]


def test_truncated_artifact_reads_as_empty(tmp_path):
    path = tmp_path / "seed1001.json"
    path.write_text('{"series": [', encoding="utf-8")
    assert load_artifact(path) == {}
    assert load_frames(path) == []
    assert load_artifact(tmp_path / "missing.json") == {}


# --- summary ---------------------------------------------------------------


def test_summary_matches_the_gate_rule_and_skips_space_frames():
    rows = [_row(10.0)] * 9 + [_row(100.0, mode="space")] + [_row(30.0)]
    summary = summarize(extract_frames(_artifact(rows)))
    assert summary["frames"] == 11
    assert summary["space"] == 1
    assert summary["gated"] == 10
    assert summary["p50"] == 10.0
    assert summary["max"] == 30.0
    assert summary["modes"] == {"space": 1, "walk": 10}


def test_hitches_are_ranked_and_capped():
    rows = [_row(10.0)] * 5 + [_row(25.0), _row(80.0), _row(40.0)]
    summary = summarize(extract_frames(_artifact(rows)))
    assert summary["hitch_threshold"] == 20.0
    assert summary["hitch_count"] == 3
    assert [item["frame_ms"] for item in summary["hitches"]] == [80.0, 40.0, 25.0]


def test_space_frames_never_count_as_hitches():
    rows = [_row(10.0)] * 3 + [_row(500.0, mode="space")]
    summary = summarize(extract_frames(_artifact(rows)))
    assert summary["hitch_count"] == 0
    assert summary["max"] == 10.0


def test_summary_of_an_empty_series():
    summary = summarize([])
    assert summary["frames"] == 0
    assert summary["p50"] == 0.0
    assert summary["modes"] == {}
    assert summary["hitches"] == []


def test_rss_and_mesh_ranges_come_from_gated_frames():
    rows = [_row(10.0, rss=1048576, meshes=120), _row(11.0, rss=4194304, meshes=800)]
    summary = summarize(extract_frames(_artifact(rows)))
    assert summary["rss_max_mb"] == 4.0
    assert summary["meshes_min"] == 120
    assert summary["meshes_max"] == 800


# --- discovery -------------------------------------------------------------


def test_find_arms_and_artifacts(tmp_path):
    repo = tmp_path / "repo"
    old = repo / "Artifacts" / "audit" / "arm_old"
    new = repo / "Artifacts" / "audit" / "arm_new"
    for folder in (old, new):
        folder.mkdir(parents=True)
    (old / "seed1001.json").write_text("{}", encoding="utf-8")
    (new / "seed3003_r2.json").write_text("{}", encoding="utf-8")
    (new / "seed1001_r1.json").write_text("{}", encoding="utf-8")
    (new / "notes.txt").write_text("x", encoding="utf-8")

    assert set(find_arms(repo)) == {"arm_old", "arm_new"}
    assert [path.name for path in find_artifacts(repo, "arm_new")] == [
        "seed1001_r1.json",
        "seed3003_r2.json",
    ]


def test_missing_repo_is_empty_not_an_error(tmp_path):
    assert find_arms(tmp_path / "nope") == []
    assert find_artifacts(tmp_path / "nope", "arm") == []


def test_artifact_labels_read_like_the_gate_log():
    assert artifact_label(Path("seed1001_r2.json")) == "seed 1001 · run 2"
    assert artifact_label(Path("seed2002.json")) == "seed 2002"


def test_real_shaped_artifact_round_trips(tmp_path):
    path = tmp_path / "seed1001.json"
    path.write_text(json.dumps(_artifact([_row(12.5), _row(13.5)])), encoding="utf-8")
    summary = summarize(load_frames(path))
    assert summary["frames"] == 2
    assert summary["p50"] == 13.0
