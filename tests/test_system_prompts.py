"""Optional per-role system prompts: prepended, editable, blank by default."""

from __future__ import annotations

from pathlib import Path

from hal.audit import build_auditor_toml
from hal.chat import ChatSession, ChatThread, build_prompt
from hal.engine import Engine, EngineCallbacks


def _engine(tmp_path: Path, **specs) -> Engine:
    md = {"builder_md": "CONTRACT", "auditor_md": "RUBRIC", "invariants_md": ""}
    md.update(specs)
    return Engine(
        "grind",
        {"repo_path": str(tmp_path)},
        [],
        md,
        EngineCallbacks(),
        base_dir=tmp_path / "app",
    )


def test_builder_system_prompt_comes_first(tmp_path):
    engine = _engine(tmp_path, system_builder="You are surgical.")
    prompt = engine.build_builder_prompt({"details": "D"}, "CONTRACT", ["Packages"])
    assert prompt.startswith("=== SYSTEM (builder) ===\nYou are surgical.")
    assert prompt.index("SYSTEM") < prompt.index("CONTRACT")


def test_builder_without_system_prompt_is_unchanged(tmp_path):
    engine = _engine(tmp_path)
    prompt = engine.build_builder_prompt({"details": "D"}, "CONTRACT", ["Packages"])
    assert prompt.startswith("CONTRACT")
    assert "SYSTEM" not in prompt


def test_auditor_payload_prepends_the_system_prompt(tmp_path):
    (tmp_path / "Game").mkdir()
    (tmp_path / "Game" / "A.cs").write_text("void A() {}\n", encoding="utf-8")
    engine = _engine(tmp_path, system_auditor="Be adversarial.")
    payload, _hits = engine.build_stripped_payload(tmp_path, ["Game/A.cs"])
    assert payload.startswith("=== SYSTEM (auditor) ===\nBe adversarial.")
    assert payload.index("SYSTEM") < payload.index("ADVERSARIAL AUDIT PAYLOAD")


def test_auditor_payload_without_system_starts_at_the_header(tmp_path):
    (tmp_path / "Game").mkdir()
    (tmp_path / "Game" / "A.cs").write_text("void A() {}\n", encoding="utf-8")
    payload, _hits = _engine(tmp_path).build_stripped_payload(tmp_path, ["Game/A.cs"])
    assert payload.startswith("=== ADVERSARIAL AUDIT PAYLOAD ===")


def test_auditor_toml_folds_the_system_prompt_before_the_rubric():
    toml = build_auditor_toml("RUBRIC BODY", "SYSTEM BODY")
    assert "SYSTEM BODY" in toml
    assert toml.index("SYSTEM BODY") < toml.index("RUBRIC BODY")
    assert "enabled_tools = []" in toml


def test_auditor_toml_without_system_is_unchanged():
    toml = build_auditor_toml("RUBRIC BODY")
    assert "RUBRIC BODY" in toml
    assert toml.count("RUBRIC BODY") == 1


def test_chat_prompt_prepends_the_role_system():
    prompt = build_prompt("", [], "why?", Path("C:/repo"), role_system="You are terse.")
    assert prompt.startswith("=== SYSTEM (chat) ===\nYou are terse.")
    assert prompt.index("SYSTEM") < prompt.index("ADVERSARIAL REVIEWER")


def test_chat_prompt_without_system_is_unchanged():
    prompt = build_prompt("", [], "why?", Path("C:/repo"))
    assert prompt.startswith("=== ADVERSARIAL REVIEWER ===")


def test_chat_session_reads_the_configured_system_file(tmp_path):
    system_file = tmp_path / "system_chat.md"
    system_file.write_text("House style: short answers.\n", encoding="utf-8")
    thread = ChatThread(tmp_path)
    session = ChatSession({"system_chat_path": str(system_file)}, tmp_path, thread)
    assert session.role_system() == "House style: short answers."


def test_chat_session_ignores_a_missing_system_file(tmp_path):
    thread = ChatThread(tmp_path)
    session = ChatSession({"system_chat_path": str(tmp_path / "gone.md")}, tmp_path, thread)
    assert session.role_system() == ""
    assert ChatSession({}, tmp_path, thread).role_system() == ""
