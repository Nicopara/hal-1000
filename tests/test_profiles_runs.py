"""Profiles (presets) and audit run artifacts."""

from __future__ import annotations

import json
from pathlib import Path

from hal.profiles import (
    DEFAULT_FIELDS,
    PROFILE_FIELDS,
    Profile,
    ProfileStore,
    apply_to_config,
    slugify,
)
from hal.runs import (
    RunStore,
    compare_runs,
    finding_key,
    rubric_digest,
    sort_findings,
)


def make_profile(name: str = "Godot", **fields) -> Profile:
    merged = {"repo_path": "C:/repo", "allowed_folders": "Packages, Game"}
    merged.update(fields)
    return Profile(id=slugify(name), name=name, fields=merged)


# --- profiles -------------------------------------------------------------


def test_slugify_strips_noise():
    assert slugify("Godot Galaxy!") == "godot-galaxy"
    assert slugify("   ") == "profile"


def test_profile_fills_defaults_and_snapshot():
    profile = Profile(id="x", name="X", fields={"repo_path": "C:/r"})
    assert profile.fields["gate_mode"] == DEFAULT_FIELDS["gate_mode"]
    snap = profile.snapshot()
    assert snap["repo_path"] == "C:/r"
    assert snap["id"] == "x" and snap["slug"] == "x"
    assert set(PROFILE_FIELDS).issubset(snap)


def test_profile_ignores_unknown_fields():
    profile = Profile(id="x", name="X", fields={"repo_path": "C:/r", "bogus": 1})
    assert "bogus" not in profile.fields


def test_store_roundtrip_and_upsert(tmp_path: Path):
    store = ProfileStore(tmp_path / "audit_profiles.json")
    store.upsert(make_profile("Alpha"))
    store.upsert(make_profile("Beta"))
    assert [p.name for p in store.load()] == ["Alpha", "Beta"]

    store.upsert(make_profile("Alpha", repo_path="D:/other"))
    profiles = store.load()
    assert len(profiles) == 2
    assert profiles[0].fields["repo_path"] == "D:/other"


def test_store_get_by_id_and_name(tmp_path: Path):
    store = ProfileStore(tmp_path / "p.json")
    store.upsert(make_profile("Alpha"))
    assert store.get("alpha") is not None
    assert store.get("Alpha") is not None
    assert store.get("missing") is None


def test_store_delete(tmp_path: Path):
    store = ProfileStore(tmp_path / "p.json")
    store.upsert(make_profile("Alpha"))
    store.upsert(make_profile("Beta"))
    remaining = store.delete("alpha")
    assert [p.name for p in remaining] == ["Beta"]


def test_store_tolerates_corrupt_file(tmp_path: Path):
    path = tmp_path / "p.json"
    path.write_text("{not json", encoding="utf-8")
    assert ProfileStore(path).load() == []


def test_store_accepts_wrapped_payload(tmp_path: Path):
    path = tmp_path / "p.json"
    path.write_text(json.dumps({"profiles": [{"name": "Wrapped"}]}), encoding="utf-8")
    assert [p.name for p in ProfileStore(path).load()] == ["Wrapped"]


def test_ensure_default_seeds_from_config(tmp_path: Path):
    store = ProfileStore(tmp_path / "p.json")
    cfg = {"repo_path": "C:/the target Godot project", "allowed_folders": "Packages"}
    profiles = store.ensure_default(cfg)
    assert len(profiles) == 1
    assert profiles[0].name == "the target Godot project"
    assert profiles[0].fields["allowed_folders"] == "Packages"
    assert store.ensure_default(cfg) == profiles


def test_apply_to_config_sets_fields_and_active_profile():
    profile = make_profile("Alpha", audit_chunk_files="1")
    cfg = apply_to_config(profile, {"repo_path": "old", "unrelated": 7})
    assert cfg["repo_path"] == "C:/repo"
    assert cfg["active_profile_id"] == "alpha"
    assert cfg["active_profile_name"] == "Alpha"
    assert cfg["unrelated"] == 7


# --- runs -----------------------------------------------------------------


def finding(file="A.cs", line="10", title="Lock in loop", severity="HIGH"):
    return {"file": file, "line": line, "title": title, "severity": severity}


def test_finding_key_normalises_title():
    assert finding_key(finding(title="  Lock IN Loop "))[2] == "lock in loop"


def test_rubric_digest_is_stable_and_short():
    assert rubric_digest("abc") == rubric_digest("abc")
    assert rubric_digest("abc") != rubric_digest("abd")
    assert len(rubric_digest("abc")) == 16


def test_compare_runs_tags_new_carried_resolved():
    previous = [finding(), finding(file="B.cs", title="Gone")]
    current = [finding(), finding(file="C.cs", title="Fresh")]
    annotated, resolved = compare_runs(previous, current)
    statuses = {item["title"]: item["status"] for item in annotated}
    assert statuses == {"Lock in loop": "carried", "Fresh": "new"}
    assert [item["title"] for item in resolved] == ["Gone"]
    assert resolved[0]["status"] == "resolved"


def test_compare_runs_first_run_marks_everything_new():
    annotated, resolved = compare_runs([], [finding()])
    assert annotated[0]["status"] == "new"
    assert resolved == []


def test_sort_findings_by_severity_then_file():
    items = [finding(severity="LOW", file="Z.cs"), finding(severity="CRITICAL", file="A.cs")]
    assert [item["severity"] for item in sort_findings(items)] == ["CRITICAL", "LOW"]


def test_run_store_writes_json_and_markdown(tmp_path: Path):
    store = RunStore(tmp_path)
    run = {
        "id": "20240101-000000",
        "profile": {"name": "Alpha", "slug": "alpha"},
        "repo": "C:/r",
        "commit": "abc123",
        "coverage": "2 files",
        "findings": [dict(finding(), status="new")],
        "counts": {"total": 1, "new": 1, "carried": 0, "resolved": 0},
    }
    path = store.write(run)
    assert path == tmp_path / "audits" / "alpha" / "20240101-000000.json"
    assert path.is_file()
    assert path.with_suffix(".md").is_file()
    md = path.with_suffix(".md").read_text(encoding="utf-8")
    assert "Lock in loop" in md and "new" in md
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 1


def test_run_store_list_is_newest_first_and_latest(tmp_path: Path):
    store = RunStore(tmp_path)
    for run_id in ("20240101-000000", "20240102-000000"):
        store.write({"id": run_id, "profile": {"name": "A", "slug": "a"}, "findings": []})
    assert [run["id"] for run in store.list("a")] == ["20240102-000000", "20240101-000000"]
    assert store.latest("a")["id"] == "20240102-000000"
    assert store.list("other") == []
    assert store.latest("other") is None


def test_run_store_markdown_without_findings(tmp_path: Path):
    store = RunStore(tmp_path)
    path = store.write({"id": "1", "profile": {"name": "A", "slug": "a"}, "findings": []})
    assert "_No findings._" in path.with_suffix(".md").read_text(encoding="utf-8")


def test_run_store_skips_corrupt_run_file(tmp_path: Path):
    store = RunStore(tmp_path)
    store.write({"id": "2", "profile": {"name": "A", "slug": "a"}, "findings": []})
    (tmp_path / "audits" / "a" / "1.json").write_text("{bad", encoding="utf-8")
    assert [run["id"] for run in store.list("a")] == ["2"]


def test_resume_cost_counts_cached_files(tmp_path: Path):
    from hal.cache import AuditCache, file_digest, identity_salt
    from hal.runs import resume_cost

    repo = tmp_path / "repo"
    (repo / "A").mkdir(parents=True)
    (repo / "A" / "a.cs").write_text("a", encoding="utf-8")
    (repo / "A" / "b.cs").write_text("b", encoding="utf-8")
    base = tmp_path / "app"

    cache = AuditCache(base, identity_salt("RUBRIC", "model"))
    cache.put("A/a.cs", file_digest(repo / "A" / "a.cs"), [])

    assert resume_cost(repo, base, "RUBRIC", "model", ["A/a.cs", "A/b.cs"]) == (1, 1)
    assert resume_cost(repo, base, "OTHER", "model", ["A/a.cs", "A/b.cs"]) == (0, 2)
