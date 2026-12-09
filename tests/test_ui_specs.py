"""Spec wizard wiring: the dialog applies drafts with backups, and a bad reply writes nothing."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import hal_app as ec
from hal.specs_wizard import SPEC_BLOCKS, write_drafts


GOOD_REPLY = """
=== SPEC: auditor ===
Auditor: cite verbatim lines, never invent a finding.
=== END ===

=== SPEC: builder ===
Builder: touch only Packages/ and Game/.
=== END ===

=== SPEC: invariants ===
Invariants: the 16.6 ms budget holds at 60 Hz.
=== END ===
"""


def _cfg_for(tmp_path: Path) -> dict:
    prompts = tmp_path / "prompts"
    prompts.mkdir(parents=True, exist_ok=True)
    return {
        "auditor_md_path": str(prompts / "auditor_refuter.md"),
        "builder_md_path": str(prompts / "builder_contract.md"),
        "invariants_md_path": str(prompts / "invariants.md"),
        "system_auditor_path": str(prompts / "system_auditor.md"),
        "system_builder_path": str(prompts / "system_builder.md"),
        "system_chat_path": str(prompts / "system_chat.md"),
    }


def test_dialog_applies_a_draft_and_keeps_a_backup(qapp, tmp_path):
    cfg = _cfg_for(tmp_path)
    target = Path(cfg["auditor_md_path"])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("old rubric", encoding="utf-8")
    write_drafts({"auditor": "new rubric"}, tmp_path)

    applied = []
    dialog = ec.SpecDraftsDialog(tmp_path, cfg, lambda *args: applied.append(args))
    try:
        assert dialog.status_for("auditor") == "changed"
        assert dialog.list.count() == 1
        dialog.apply_all()
        assert target.read_text(encoding="utf-8") == "new rubric"
        backups = list((tmp_path / "prompts" / "history").glob("auditor_refuter-*.md"))
        assert len(backups) == 1
        assert backups[0].read_text(encoding="utf-8") == "old rubric"
        assert applied and applied[0][0] == "auditor"
        # Applying consumes the draft, so the list is empty and Apply all is greyed out again.
        assert dialog.list.count() == 0
        assert not (tmp_path / "prompts" / "drafts" / "auditor.md").exists()
        assert dialog.btn_apply_all.isEnabled() is False
    finally:
        dialog.close()


def test_dialog_lists_only_drafts_that_exist(qapp, tmp_path):
    cfg = _cfg_for(tmp_path)
    write_drafts({"builder": "builder text"}, tmp_path)
    dialog = ec.SpecDraftsDialog(tmp_path, cfg)
    try:
        assert dialog.list.count() == 1
        assert dialog._kinds == ["builder"]
    finally:
        dialog.close()


def test_bad_reply_writes_no_draft_and_says_why(qapp, tmp_path, monkeypatch):
    win = ec.CompanionApp()
    try:
        monkeypatch.setattr(win, "ws", SimpleNamespace(prompts_dir=tmp_path / "prompts"))
        win._on_specs_drafted({"text": "I could not comply.", "error": ""})
        win._finish_reveals()
        assert not (tmp_path / "prompts" / "drafts").exists()
        assert "did not parse" in win.lbl_banner.text().lower()
    finally:
        win.close()


def test_missing_required_block_is_refused(qapp, tmp_path, monkeypatch):
    win = ec.CompanionApp()
    try:
        monkeypatch.setattr(win, "ws", SimpleNamespace(prompts_dir=tmp_path / "prompts"))
        partial = "=== SPEC: auditor ===\nonly the rubric\n=== END ===\n"
        win._on_specs_drafted({"text": partial, "error": ""})
        win._finish_reveals()
        assert not (tmp_path / "prompts" / "drafts").exists()
        assert "builder" in win.lbl_banner.text().lower()
    finally:
        win.close()


def test_good_reply_writes_all_six_panes(qapp, tmp_path, monkeypatch):
    win = ec.CompanionApp()
    opened = []
    try:
        monkeypatch.setattr(win, "ws", SimpleNamespace(prompts_dir=tmp_path / "prompts"))
        monkeypatch.setattr(win, "open_spec_drafts", lambda: opened.append(True))
        win._on_specs_drafted({"text": GOOD_REPLY, "error": ""})
        drafts = tmp_path / "prompts" / "drafts"
        written = {kind for kind in SPEC_BLOCKS if (drafts / f"{kind}.md").is_file()}
        assert written == {"auditor", "builder", "invariants"}
        assert opened == [True]
        assert win.btn_draft_specs.isEnabled() is True
        assert win.spec_wizard is None
    finally:
        win.close()
