from pathlib import Path

from hal.chunking import (
    AuditCoverage,
    Chunk,
    dedupe_findings,
    finding_key,
    package_key,
    plan_chunks,
)


def _touch(root: Path, rel: str, size: int) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x" * size, encoding="utf-8")


def test_package_key_groups_packages_and_top_folders():
    assert package_key("Packages/GodotGalaxy.WorldLod/A/B.cs") == "Packages/GodotGalaxy.WorldLod"
    assert package_key("Game/Audio/X.cs") == "Game"
    assert package_key("root.cs") == "."


def test_plan_chunks_respects_file_count(tmp_path):
    for index in range(5):
        _touch(tmp_path, f"Game/A/file{index}.cs", 10)
    chunks = plan_chunks([f"Game/A/file{i}.cs" for i in range(5)], tmp_path, max_bytes=10_000, max_files=2)
    assert [len(chunk.files) for chunk in chunks] == [2, 2, 1]
    assert all(chunk.group == "Game" for chunk in chunks)


def test_plan_chunks_respects_byte_budget(tmp_path):
    _touch(tmp_path, "Game/a.cs", 60)
    _touch(tmp_path, "Game/b.cs", 60)
    _touch(tmp_path, "Game/c.cs", 10)
    chunks = plan_chunks(["Game/a.cs", "Game/b.cs", "Game/c.cs"], tmp_path, max_bytes=100, max_files=40)
    assert [chunk.files for chunk in chunks] == [("Game/a.cs",), ("Game/b.cs", "Game/c.cs")]


def test_plan_chunks_never_mixes_packages(tmp_path):
    _touch(tmp_path, "Game/a.cs", 10)
    _touch(tmp_path, "Packages/Pkg/b.cs", 10)
    chunks = plan_chunks(["Game/a.cs", "Packages/Pkg/b.cs"], tmp_path, max_bytes=10_000, max_files=40)
    assert {chunk.group for chunk in chunks} == {"Game", "Packages/Pkg"}


def test_oversized_file_gets_its_own_chunk(tmp_path):
    _touch(tmp_path, "Game/big.cs", 500)
    _touch(tmp_path, "Game/small.cs", 10)
    chunks = plan_chunks(["Game/big.cs", "Game/small.cs"], tmp_path, max_bytes=100, max_files=40)
    assert chunks[0].files == ("Game/big.cs",)


def test_dedupe_collapses_same_file_line_and_title():
    tasks = [
        {"file": "a.cs", "line_start": 10, "title": "Lock in loop", "severity": "HIGH"},
        {"file": "a.cs", "line_start": 10, "title": "lock  in LOOP", "severity": "MEDIUM"},
        {"file": "a.cs", "line_start": 11, "title": "Lock in loop"},
    ]
    unique = dedupe_findings(tasks)
    assert len(unique) == 2
    assert finding_key(tasks[0]) == finding_key(tasks[1])


def test_coverage_summary_reports_gaps():
    coverage = AuditCoverage(total_files=10, audited_files=7, cached_files=2, chunks_total=5, chunks_done=4)
    coverage.aborted = "call ceiling 120 reached"
    text = coverage.summary()
    assert "7/10 files" in text
    assert "2 cached" in text
    assert "aborted: call ceiling 120 reached" in text
