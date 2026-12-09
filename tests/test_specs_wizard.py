from pathlib import Path

from hal.specs_wizard import (
    SPEC_BLOCKS,
    apply_draft,
    build_wizard_prompt,
    draft_text,
    fact_lines,
    missing_required,
    parse_blocks,
    write_drafts,
)


def block(kind: str, body: str) -> str:
    return f"=== SPEC: {kind} ===\n{body}\n=== END ===\n"


def test_all_six_blocks_parse():
    reply = "".join(
        block(kind, f"{kind} body") for kind in SPEC_BLOCKS
    )
    blocks, errors = parse_blocks(reply)
    assert errors == []
    assert list(blocks) == list(SPEC_BLOCKS)
    assert blocks["auditor"] == "auditor body\n"


def test_three_specs_are_required_and_system_prompts_are_not():
    reply = "".join(block(kind, "x") for kind in ("auditor", "builder", "invariants"))
    blocks, errors = parse_blocks(reply)
    assert errors == [] and missing_required(blocks) == []

    partial, _ = parse_blocks(block("auditor", "x"))
    assert missing_required(partial) == ["Builder contract", "Invariants"]


def test_prose_outside_a_block_is_rejected():
    reply = "Sure! Here are your specs.\n" + block("auditor", "x")
    blocks, errors = parse_blocks(reply)
    assert blocks == {"auditor": "x\n"}
    assert any("prose outside a block" in error for error in errors)


def test_unclosed_unknown_duplicate_and_empty_blocks_are_reported():
    _, errors = parse_blocks("=== SPEC: auditor ===\nno end")
    assert any("never closed" in error for error in errors)

    _, errors = parse_blocks(block("mystery", "x"))
    assert any("unknown artifact" in error for error in errors)

    _, errors = parse_blocks(block("auditor", "a") + block("auditor", "b"))
    assert any("twice" in error for error in errors)

    _, errors = parse_blocks(block("auditor", "   "))
    assert any("empty" in error for error in errors)


def test_a_reply_without_blocks_says_so():
    blocks, errors = parse_blocks("I could not do it.")
    assert blocks == {}
    assert errors and "no === SPEC" in errors[0]


def test_facts_are_rendered_with_explicit_gaps():
    text = fact_lines({"repo": "C:/game", "noise baseline": ""})
    assert "- repo: C:/game" in text
    assert "- noise baseline: (not configured)" in text


def test_wizard_prompt_contains_the_contract_facts_and_names():
    prompt = build_wizard_prompt("THE CONTRACT", {"repo": "C:/game"})
    assert "THE CONTRACT" in prompt
    assert "- repo: C:/game" in prompt
    for kind in SPEC_BLOCKS:
        assert f"`{kind}`" in prompt
    assert "=== SPEC: <name> ===" in prompt


def test_wizard_prompt_can_ask_for_a_subset():
    prompt = build_wizard_prompt("doc", {}, kinds=["auditor"])
    assert "`auditor`" in prompt
    assert "`builder`" not in prompt


def test_drafts_are_written_and_stale_ones_removed(tmp_path):
    write_drafts({"auditor": "a\n", "builder": "b\n"}, tmp_path)
    assert (tmp_path / "prompts" / "drafts" / "auditor.md").is_file()
    assert draft_text(tmp_path, "builder") == "b\n"

    write_drafts({"auditor": "a2\n"}, tmp_path)
    assert not (tmp_path / "prompts" / "drafts" / "builder.md").exists()
    assert draft_text(tmp_path, "auditor") == "a2\n"


def test_apply_replaces_the_target_and_keeps_a_backup(tmp_path):
    target = tmp_path / "prompts" / "auditor.md"
    target.parent.mkdir(parents=True)
    target.write_text("old rules\n", encoding="utf-8")
    write_drafts({"auditor": "new rules\n"}, tmp_path)

    applied, backup = apply_draft("auditor", tmp_path, {"auditor_md_path": str(target)})
    assert applied == target
    assert target.read_text(encoding="utf-8") == "new rules\n"
    assert backup is not None and backup.read_text(encoding="utf-8") == "old rules\n"
    assert not (tmp_path / "prompts" / "drafts" / "auditor.md").exists()


def test_apply_without_a_configured_path_is_a_no_op(tmp_path):
    write_drafts({"auditor": "new\n"}, tmp_path)
    assert apply_draft("auditor", tmp_path, {}) == (None, None)


def test_apply_with_no_draft_is_a_no_op(tmp_path):
    target = tmp_path / "auditor.md"
    assert apply_draft("auditor", tmp_path, {"auditor_md_path": str(target)}) == (None, None)


def test_backup_stamp_is_used_when_given(tmp_path):
    target = tmp_path / "auditor.md"
    target.write_text("old\n", encoding="utf-8")
    write_drafts({"auditor": "new\n"}, tmp_path)
    _, backup = apply_draft("auditor", tmp_path, {"auditor_md_path": str(target)}, stamp="fixed")
    assert Path(backup).name == "auditor-fixed.md"
