"""Per-task plans: storage, chat parsing, and where the plan lands in the builder prompt."""

from __future__ import annotations

from pathlib import Path

from hal.engine import Engine, EngineCallbacks
from hal.findings import tasks_from_text
from hal.plans import PlanStore, plan_slug


# --- plan store -----------------------------------------------------------


def test_plan_slug_is_filename_safe():
    assert plan_slug("Reduce particles hot-path cost (p50 4.5-4.7)") == "reduce-particles-hot-path-cost-p50-4.5-4.7"
    assert plan_slug("///") == "plan"


def test_save_and_load_roundtrip(tmp_path: Path):
    store = PlanStore(tmp_path)
    path = store.save("particles", "1. measure\n2. slice\n3. verify")
    assert path == tmp_path / "plans" / "particles.md"
    assert store.load("particles") == "1. measure\n2. slice\n3. verify"
    assert store.load(str(path)) == "1. measure\n2. slice\n3. verify"


def test_save_archives_the_previous_version(tmp_path: Path):
    store = PlanStore(tmp_path)
    store.save("p", "old plan")
    store.save("p", "new plan")
    history = sorted((tmp_path / "plans" / "history").glob("p-*.md"))
    assert len(history) == 1
    assert history[0].read_text(encoding="utf-8") == "old plan\n"
    assert store.load("p") == "new plan"


def test_attach_points_the_task_at_its_plan(tmp_path: Path):
    store = PlanStore(tmp_path)
    task = {"title": "Reduce particles cost", "details": "x"}
    store.attach(task, "1. step")
    assert task["plan_path"] == str(tmp_path / "plans" / "reduce-particles-cost.md")
    assert task["plan_slug"] == "reduce-particles-cost"
    assert store.text_for_task(task) == "1. step"


def test_missing_plan_reads_empty(tmp_path: Path):
    store = PlanStore(tmp_path)
    assert store.load("nope") == ""
    assert store.load("") == ""
    assert store.text_for_task({}) == ""
    assert store.text_for_task({"plan_path": str(tmp_path / "ghost.md")}) == ""


def test_load_is_capped(tmp_path: Path):
    store = PlanStore(tmp_path)
    store.save("big", "x" * 5000)
    assert len(store.load("big", limit=100)) == 100


# --- chat answer -> task --------------------------------------------------


def test_labelled_answer_becomes_a_structured_task():
    answer = (
        "Here is what I would do.\n\n"
        "SEVERITY: HIGH\n"
        "TITLE: Cache the step list\n"
        "LOCATION: VoxelLodWorldHost.cs:L120\n"
        "VERBATIM: foreach (var step in steps)\n"
        "FIX: Hoist the array into a field.\n"
    )
    tasks = tasks_from_text(answer)
    assert len(tasks) == 1
    task = tasks[0]
    assert task["severity"] == "HIGH"
    assert task["title"] == "Cache the step list"
    assert task["location"] == "VoxelLodWorldHost.cs:L120"
    assert "Hoist the array" in task["fix"]


def test_multiple_labelled_blocks_become_multiple_tasks():
    answer = (
        "SEVERITY: HIGH\nTITLE: One\nFIX: a\n---FINDING---\n"
        "SEVERITY: LOW\nTITLE: Two\nFIX: b\n"
    )
    assert [task["title"] for task in tasks_from_text(answer)] == ["One", "Two"]


def test_prose_answer_becomes_one_task_keeping_every_line():
    answer = "Try hoisting the lookup.\nThen re-run the seeds."
    tasks = tasks_from_text(answer)
    assert len(tasks) == 1
    assert tasks[0]["title"] == "Try hoisting the lookup."
    assert tasks[0]["details"] == answer
    assert tasks[0]["status"] == "pending"


def test_empty_answer_yields_nothing():
    assert tasks_from_text("") == []
    assert tasks_from_text("   \n\n") == []


# --- builder prompt -------------------------------------------------------


def _engine(tmp_path: Path) -> Engine:
    return Engine(
        "grind",
        {"repo_path": str(tmp_path)},
        [],
        {"builder_md": "CONTRACT", "auditor_md": "", "invariants_md": ""},
        EngineCallbacks(),
        base_dir=tmp_path / "app",
    )


def test_prompt_order_is_contract_scope_task_plan_feedback(tmp_path: Path):
    engine = _engine(tmp_path)
    task = {"title": "T", "details": "DETAILS"}
    PlanStore(tmp_path / "app").attach(task, "STEP ONE")

    prompt = engine.build_builder_prompt(task, "CONTRACT", ["Packages"], "BROKEN GATE")

    order = [prompt.index(part) for part in ("CONTRACT", "ALLOWED WRITE SCOPE", "TASK:", "PLAN", "STEP ONE", "PREVIOUS ROUND")]
    assert order == sorted(order)


def test_task_without_plan_gets_no_plan_section(tmp_path: Path):
    engine = _engine(tmp_path)
    prompt = engine.build_builder_prompt({"title": "T", "details": "D"}, "CONTRACT", ["Packages"])
    assert "PLAN" not in prompt
    assert prompt.endswith("TASK:\nD\n")


def test_plan_only_reaches_its_own_task(tmp_path: Path):
    engine = _engine(tmp_path)
    store = PlanStore(tmp_path / "app")
    with_plan = {"title": "A", "details": "a"}
    store.attach(with_plan, "ONLY FOR A")
    plain = {"title": "B", "details": "b"}

    assert "ONLY FOR A" in engine.build_builder_prompt(with_plan, "C", ["P"])
    assert "ONLY FOR A" not in engine.build_builder_prompt(plain, "C", ["P"])


def test_broken_plan_path_is_ignored(tmp_path: Path):
    engine = _engine(tmp_path)
    task = {"title": "A", "details": "a", "plan_path": str(tmp_path / "gone.md")}
    prompt = engine.build_builder_prompt(task, "C", ["P"])
    assert "PLAN" not in prompt
