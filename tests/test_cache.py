from pathlib import Path

from hal.cache import AuditCache, file_digest, identity_salt


def test_cache_roundtrip_and_clean_marker(tmp_path):
    cache = AuditCache(tmp_path, identity_salt("rubric", "model"))
    cache.put("Game/a.cs", "digest1", [{"title": "T", "file": "Game/a.cs"}])
    cache.put("Game/b.cs", "digest1", [])
    assert cache.get("Game/a.cs", "digest1")[0]["title"] == "T"
    assert cache.get("Game/b.cs", "digest1") == []
    assert cache.get("Game/missing.cs", "digest1") is None


def test_cache_misses_when_content_changes(tmp_path):
    cache = AuditCache(tmp_path, identity_salt("rubric", "model"))
    cache.put("Game/a.cs", "digest1", [])
    assert cache.get("Game/a.cs", "digest2") is None


def test_cache_is_salted_by_rubric_and_model(tmp_path):
    old = AuditCache(tmp_path, identity_salt("rubric-v1", "model"))
    new = AuditCache(tmp_path, identity_salt("rubric-v2", "model"))
    old.put("Game/a.cs", "d", [{"title": "stale"}])
    assert new.get("Game/a.cs", "d") is None


def test_cache_disabled_writes_nothing(tmp_path):
    cache = AuditCache(tmp_path, identity_salt("r", "m"), enabled=False)
    cache.put("Game/a.cs", "d", [])
    assert cache.get("Game/a.cs", "d") is None
    assert not (tmp_path / "cache").exists()


def test_file_digest_changes_with_content(tmp_path):
    path = tmp_path / "a.cs"
    path.write_text("one", encoding="utf-8")
    first = file_digest(path)
    path.write_text("two", encoding="utf-8")
    assert first != file_digest(path)
