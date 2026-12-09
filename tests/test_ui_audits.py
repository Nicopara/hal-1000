"""Audits tab: profiles drive Setup & Gate, runs are artifacts, the queue is never wiped."""

from __future__ import annotations

import hal_app as ec


def _win(qapp):
    return ec.CompanionApp()


def _run(profile: dict, findings: list[dict], run_id: str = "20240101-000000") -> dict:
    return {
        "id": run_id,
        "profile": profile,
        "repo": "C:/repo",
        "findings": findings,
        "counts": {
            "total": len(findings),
            "new": sum(1 for item in findings if item.get("status") == "new"),
            "carried": sum(1 for item in findings if item.get("status") == "carried"),
            "resolved": 0,
        },
    }


def _finding(**over) -> dict:
    base = {"file": "Game/A.cs", "line": 3, "title": "Lock inside loop", "severity": "HIGH", "status": "new"}
    base.update(over)
    return base


def test_audits_tab_seeds_one_active_profile(qapp):
    win = _win(qapp)
    try:
        tabs = [win.tabs.tabText(i) for i in range(win.tabs.count())]
        assert "Audits" in tabs
        assert win.profile_list.count() == 1
        active = win.profile_list.item(0)
        assert active.text().startswith("● ")
        assert win.active_profile_id == active.data(ec.Qt.UserRole)
        assert win.pf_name.text()
    finally:
        win.deleteLater()


def test_save_and_activate_pushes_fields_into_setup(qapp):
    win = _win(qapp)
    try:
        win.pf_name.setText("Godot")
        win.pf_repo.setText("C:/repo")
        win.pf_folders.setText("Packages, Game")
        win.pf_gate.setCurrentIndex(win.pf_gate.findData("generic_script"))
        win.pf_seeds.setText("1,2,3")
        win.pf_model.setText("other/family")
        win.save_active_profile()

        assert win.profiles_store.get("godot").name == "Godot"
        assert win.cfg["repo_path"] == "C:/repo"
        assert win.ed_repo.text() == "C:/repo"
        assert win.ed_folders.text() == "Packages, Game"
        assert win.cmb_gate.currentData() == "generic_script"
        assert win.ed_seeds.text() == "1,2,3"
        assert win.ed_auditor_model.text() == "other/family"
    finally:
        win.deleteLater()


def test_capture_from_setup_updates_the_selected_profile(qapp):
    win = _win(qapp)
    try:
        win.ed_folders.setText("Only/This")
        win.ed_seeds.setText("7,8,9")
        win.capture_profile_from_setup()
        profile = win.selected_profile()
        assert profile.fields["allowed_folders"] == "Only/This"
        assert profile.fields["seeds"] == "7,8,9"
    finally:
        win.deleteLater()


def test_new_and_duplicate_profiles(qapp):
    win = _win(qapp)
    try:
        win.new_profile()
        assert win.profile_list.count() == 2
        created = win.selected_profile()
        win.duplicate_profile()
        assert win.profile_list.count() == 3
        assert win.selected_profile().name == f"{created.name} copy"
    finally:
        win.deleteLater()


def test_run_history_shows_findings_for_the_selected_profile(qapp):
    win = _win(qapp)
    try:
        profile = win.selected_profile()
        win.runs_store.write(_run(profile.snapshot(), [_finding()]))
        win.refresh_runs()
        assert win.run_list.count() == 1
        assert win.findings_table.rowCount() == 1
        assert win.findings_table.item(0, 1).text() == "HIGH"
        assert win.findings_table.item(0, 4).text() == "Lock inside loop"
    finally:
        win.deleteLater()


def test_enqueue_high_keeps_existing_queue_and_skips_duplicates(qapp):
    win = _win(qapp)
    try:
        profile = win.selected_profile()
        win.runs_store.write(_run(profile.snapshot(), [_finding(), _finding(severity="LOW", title="Style nit")]))
        win.refresh_runs()
        win.tasks = [{"title": "existing work", "file": "Old.cs", "line": 1}]

        win.enqueue_high_findings()
        assert [task.get("title") for task in win.tasks] == ["existing work", "Lock inside loop"]

        win.enqueue_high_findings()
        assert len(win.tasks) == 2
    finally:
        win.deleteLater()


def test_enqueue_selected_only_takes_selected_rows(qapp):
    win = _win(qapp)
    try:
        profile = win.selected_profile()
        win.runs_store.write(
            _run(profile.snapshot(), [_finding(title="First"), _finding(title="Second", file="B.cs")])
        )
        win.refresh_runs()
        win.findings_table.selectRow(1)
        win.tasks = []

        win.enqueue_selected_findings()
        assert [task["title"] for task in win.tasks] == ["Second"]
    finally:
        win.deleteLater()


def test_reaudit_merges_into_the_queue_instead_of_replacing_it(qapp):
    win = _win(qapp)
    try:
        win.tasks = [{"title": "old", "file": "A.cs", "line": 1}]
        win.on_audit_tasks_ready([{"title": "new", "file": "B.cs", "line": 2, "severity": "LOW"}])
        assert [task["title"] for task in win.tasks] == ["old", "new"]
        win.on_audit_tasks_ready([{"title": "new", "file": "B.cs", "line": 2}])
        assert len(win.tasks) == 2
    finally:
        win.deleteLater()


def test_fresh_and_resume_toggle_the_audit_cache(qapp, monkeypatch):
    win = _win(qapp)
    try:
        started: list[str] = []
        monkeypatch.setattr(win, "start_worker", lambda mode: started.append(mode))

        win.start_profile_audit(fresh=True)
        assert started == ["audit"] and win.cfg["audit_cache"] is False

        win.start_profile_audit(fresh=False)
        assert win.cfg["audit_cache"] is True
        assert win.profiles_store.get(win.active_profile_id) is not None
    finally:
        win.deleteLater()


def test_worker_carries_the_profile_snapshot(qapp):
    win = _win(qapp)
    try:
        snapshot = win.active_profile_snapshot()
        worker = ec.PipelineWorker("audit", dict(win.cfg), [], {}, profile=snapshot)
        try:
            assert worker.engine.profile == snapshot
            assert snapshot["slug"]
        finally:
            worker.deleteLater()
    finally:
        win.deleteLater()


def test_ad_hoc_snapshot_when_no_profile_resolves(qapp):
    win = _win(qapp)
    try:
        win.active_profile_id = "does-not-exist"
        assert win.active_profile_snapshot()["slug"] == "profile"
    finally:
        win.deleteLater()
