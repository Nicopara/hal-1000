import json
import os
import subprocess
import sys
from pathlib import Path

from hal.capture import CaptureStore, in_engine_capture_task
from hal.acp import image_block, prompt_blocks, readonly_policy
from hal.chat import (
    ChatSession,
    ChatThread,
    blocking_verdict,
    build_prompt,
    collect_files,
    critic_specs,
    estimate_tokens,
    load_attachments,
    merge_critiques,
    promote_to_rubric,
    run_three_step,
    unified_diff,
)

ROOT = Path(__file__).resolve().parent.parent
ENV = {**os.environ, "PYTHONPATH": str(ROOT)}

# Echoes back what it received so the test can prove text and image blocks arrive intact.
CHAT_AGENT = r"""
import json, sys

for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get("method")
    mid = msg.get("id")
    if method == "initialize":
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": 1,
            "agentInfo": {"name": "fake-chat", "version": "0.1"},
            "agentCapabilities": {}, "authMethods": []}}), flush=True)
    elif method == "session/new":
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": {"sessionId": "s-chat"}}), flush=True)
    elif method == "session/prompt":
        blocks = (msg.get("params") or {}).get("prompt") or []
        kinds = [b.get("type") for b in blocks]
        text = next((b.get("text", "") for b in blocks if b.get("type") == "text"), "")
        reply = f"blocks={kinds} chars={len(text)}"
        print(json.dumps({"jsonrpc": "2.0", "method": "session/update", "params": {
            "sessionId": "s-chat", "update": {"sessionUpdate": "agent_message_chunk",
                                             "content": {"type": "text", "text": reply}}}}), flush=True)
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": {"stopReason": "end_turn"}}), flush=True)
    elif mid is not None:
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "nope"}}), flush=True)
"""


def _chat_agent(tmp_path: Path) -> list[str]:
    script = tmp_path / "chat_agent.py"
    script.write_text(CHAT_AGENT, encoding="utf-8")
    return [sys.executable, str(script)]


def _cfg(tmp_path: Path, **extra) -> dict:
    cfg = {
        "provider_chat": "acp",
        "agent_command_chat": "",
        "chat_max_turns": 6,
        "chat_stall_seconds": 20,
        "repo_path": str(tmp_path),
    }
    cfg.update(extra)
    return cfg


def _png(tmp_path: Path, name: str = "frame.png") -> Path:
    path = tmp_path / name
    # 1x1 PNG; content does not matter, only that the block is well formed base64.
    path.write_bytes(
        bytes.fromhex(
            "89504e470d0a1a0a0000000d494844520000000100000001080200000090"
            "7753380000000c4944415408d763f8cfc000000301010018dd8db00000000049454e44ae426082"
        )
    )
    return path


# --------------------------------------------------------------------- prompts
def test_build_prompt_orders_stable_material_before_the_question(tmp_path):
    attachments = load_attachments([Path(__file__).parent / "test_chat.py"])
    prompt = build_prompt("RUBRIC TEXT", attachments, "why is this slow?", tmp_path, "frame attached")
    assert prompt.index("ADVERSARIAL REVIEWER") < prompt.index("RUBRIC TEXT")
    assert prompt.index("RUBRIC TEXT") < prompt.index("=== FILE:")
    assert prompt.index("=== FILE:") < prompt.index("=== FRAME ===")
    assert prompt.rstrip().endswith("why is this slow?")


def test_collect_files_expands_folders_and_skips_backups_and_binaries(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "keep.gd").write_text("extends Node", encoding="utf-8")
    (tmp_path / "_backup_old").mkdir()
    (tmp_path / "_backup_old" / "stale.cs").write_text("class X {}", encoding="utf-8")
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "junk.cs").write_text("class Y {}", encoding="utf-8")
    (tmp_path / "image.png").write_bytes(b"\x89PNG")
    found = collect_files([tmp_path])
    names = [path.name for path in found]
    assert "keep.gd" in names
    assert "stale.cs" not in names
    assert "junk.cs" not in names
    assert "image.png" not in names


def test_load_attachments_truncates_to_budget(tmp_path):
    big = tmp_path / "big.cs"
    big.write_text("x" * 5000, encoding="utf-8")
    attachments = load_attachments([big], budget_chars=1000)
    assert attachments[0].text == "x" * 1000
    assert "truncated" in attachments[0].note


def test_estimate_tokens_is_predictable():
    assert estimate_tokens("a" * 400) == 100
    assert estimate_tokens("") == 1


# --------------------------------------------------------------------- blocks / policy
def test_prompt_blocks_put_images_last_in_the_flat_shape(tmp_path):
    frame = _png(tmp_path)
    blocks = prompt_blocks("question", [frame])
    assert [block["type"] for block in blocks] == ["text", "image"]
    # Antigravity rejects the nested spec shape with "image: data is required".
    assert blocks[1]["mimeType"] == "image/png"
    assert blocks[1]["data"]
    assert "source" not in blocks[1]


def test_prompt_blocks_can_emit_the_nested_spec_shape(tmp_path):
    frame = _png(tmp_path)
    block = prompt_blocks("q", [frame], dialect="source")[1]
    assert block["source"]["mediaType"] == "image/png"
    assert block["source"]["type"] == "base64"


def test_image_block_rejects_unknown_type(tmp_path):
    bogus = tmp_path / "frame.tiff"
    bogus.write_bytes(b"ayo")
    try:
        image_block(bogus)
    except Exception as exc:  # AcpError
        assert "unsupported image type" in str(exc)
    else:
        raise AssertionError("expected AcpError")


def test_readonly_policy_allows_inspection_and_denies_writes_and_shells():
    assert readonly_policy({"tool_call": {"kind": "read", "title": "Read Files.cs"}}) == "allow"
    assert readonly_policy({"tool_call": {"kind": "search", "title": "Search for StepPool"}}) == "allow"
    assert readonly_policy({"tool_call": {"kind": "edit", "title": "Write LodSqliteCache.cs"}}) is None
    assert readonly_policy({"tool_call": {"kind": "execute", "title": "Run dotnet build"}}) is None
    # A mutating verb hidden in the raw input still gets caught.
    assert readonly_policy(
        {"tool_call": {"kind": "read", "title": "Look", "rawInput": {"patch": "x"}}}
    ) is None


# --------------------------------------------------------------------- session
def test_chat_turn_streams_reply_and_counts_turns(tmp_path):
    cfg = _cfg(tmp_path, agent_command_chat=" ".join(_chat_agent(tmp_path)))
    thread = ChatThread(tmp_path, rubric_md="RUBRIC")
    session = ChatSession(cfg, tmp_path, thread)
    chunks = []
    try:
        plan = session.plan("hello", [])
        reply = session.send(plan, on_chunk=chunks.append)
    finally:
        session.close()
    assert reply.error == ""
    assert reply.text.startswith("blocks=")
    assert chunks and chunks[0].startswith("blocks=")
    assert reply.turns == 1


def test_chat_turn_carries_the_frame_as_an_image_block(tmp_path):
    cfg = _cfg(tmp_path, agent_command_chat=" ".join(_chat_agent(tmp_path)))
    thread = ChatThread(tmp_path)
    session = ChatSession(cfg, tmp_path, thread)
    frame = _png(tmp_path)
    try:
        plan = session.plan("critique this", [], frame=frame)
        reply = session.send(plan)
    finally:
        session.close()
    assert "image" in reply.text
    assert reply.error == ""


def test_tree_violation_aborts_the_thread_when_no_run_is_active(tmp_path):
    subprocess.run(["git", "init"], cwd=tmp_path, capture_output=True, check=True)
    (tmp_path / "a.txt").write_text("one", encoding="utf-8")
    thread = ChatThread(tmp_path)
    before = thread.tree_snapshot()
    (tmp_path / "a.txt").write_text("two", encoding="utf-8")
    verdict = thread.tree_verdict(before, active_run=False)
    assert "read-only violation" in verdict
    # The same change is attributed to an active run instead of killing the thread.
    assert thread.tree_verdict(before, active_run=True) == ""


def test_turn_ceiling_stops_runaway_conversations(tmp_path):
    thread = ChatThread(tmp_path, max_turns=1)
    thread.record("you", "one")
    thread.record("reviewer", "two")
    assert "turn ceiling" in thread.check_turn_budget()


def test_transcript_round_trip(tmp_path):
    thread = ChatThread(tmp_path, transcript_dir=tmp_path / "chats")
    thread.record("you", "why?")
    thread.record("reviewer", "because.")
    path = thread.save_transcript()
    assert path is not None and path.is_file()
    assert "because." in path.read_text(encoding="utf-8")


# --------------------------------------------------------------------- promotion
def test_promote_appends_keeps_history_and_reports_a_diff(tmp_path):
    target = tmp_path / "rubric.md"
    target.write_text("# Rubric\n\nold rule\n", encoding="utf-8")
    history = tmp_path / "history"
    old, new = promote_to_rubric(target, "new rule", history, stamp="S1")
    assert "old rule" in old and "new rule" in new
    kept = list(history.glob("rubric-S1.md"))
    assert kept and "old rule" in kept[0].read_text(encoding="utf-8")
    diff = unified_diff(old, new, "rubric.md")
    assert "+new rule" in diff


def test_promote_creates_a_missing_file(tmp_path):
    target = tmp_path / "fresh.md"
    _old, new = promote_to_rubric(target, "first rule", tmp_path / "history")
    assert new.strip() == "first rule"
    assert target.read_text(encoding="utf-8").strip() == "first rule"


# --------------------------------------------------------------------- capture
def test_capture_store_writes_png_and_sidecar(tmp_path):
    store = CaptureStore(tmp_path / "captures", keep=10, days=30)
    capture = store.save(b"\x89PNG-fake", {"task": "particles", "commit": "abc123"})
    assert capture.path.suffix == ".png"
    assert capture.sidecar.is_file()
    meta = json.loads(capture.sidecar.read_text(encoding="utf-8"))
    assert meta["task"] == "particles" and meta["commit"] == "abc123"
    assert meta["captured_at"]


def test_capture_store_prunes_by_count_and_keeps_the_newest(tmp_path):
    store = CaptureStore(tmp_path / "captures", keep=2, days=30)
    for index in range(5):
        store.save(b"\x89PNG%d" % index, {"task": f"t{index}"})
    frames = store.list()
    assert len(frames) == 2
    assert store.prune() == []


def test_capture_store_prunes_by_age(tmp_path):
    store = CaptureStore(tmp_path / "captures", keep=100, days=1)
    first = store.save(b"\x89PNG", {"task": "old"})
    meta = json.loads(first.sidecar.read_text(encoding="utf-8"))
    meta["captured_at_unix"] = 0
    first.sidecar.write_text(json.dumps(meta), encoding="utf-8")
    # save() prunes on its own, so the stale frame is already gone by the time we look.
    store.save(b"\x89PNG", {"task": "new"})
    assert not first.path.exists()
    assert [frame.meta["task"] for frame in store.list()] == ["new"]


def test_capture_promote_copies_into_the_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    store = CaptureStore(tmp_path / "captures")
    capture = store.save(b"\x89PNG", {"task": "x"})
    target = store.promote(capture, repo)
    assert target.is_file() and repo in target.parents
    meta = json.loads(target.with_suffix(".json").read_text(encoding="utf-8"))
    assert meta["promoted_from"] == str(capture.path)


def test_in_engine_capture_task_matches_the_queue_schema():
    task = in_engine_capture_task()
    assert task["status"] == "pending"
    for key in ("severity", "title", "location", "details"):
        assert task[key]
    # The builder reads task['details'], so the brief has to live there.
    assert "SEVERITY:" in task["details"] and "FIX:" in task["details"]


def test_build_prompt_puts_hal_history_between_framing_and_rubric(tmp_path):
    prompt = build_prompt("RUBRIC BODY", [], "why?", tmp_path, history_md="GATE: 1 attempt")
    order = [
        "=== ADVERSARIAL REVIEWER ===",
        "=== HISTORY (HAL-side, trusted) ===",
        "=== TRUSTED REVIEWER RUBRIC ===",
        "=== QUESTION ===",
    ]
    positions = [prompt.index(marker) for marker in order]
    assert positions == sorted(positions)
    assert "GATE: 1 attempt" in prompt


def test_build_prompt_omits_a_blank_history_block(tmp_path):
    assert "HISTORY (HAL-side" not in build_prompt(
        "r", [], "q", tmp_path, history_md="   "
    )


def test_blocking_verdict_reads_negation_as_clear():
    assert blocking_verdict("Nothing blocking here, ship it")[0] == "clear"
    assert blocking_verdict("This is non-blocking")[0] == "clear"
    assert blocking_verdict("must fix the leak before merge")[0] == "blocking"
    assert blocking_verdict("looks fine to me")[0] == "unclear"


def test_merge_critiques_keeps_bodies_verbatim_and_names_the_veto():
    critics = [
        {
            "key": "rubric",
            "label": "AUDITOR RUBRIC",
            "source": "a.md",
            "text": "leak in Update() / must fix",
            "error": "",
            "seconds": 1.5,
            "verdict": "blocking",
            "markers": ["must fix"],
        },
        {
            "key": "contract",
            "label": "BUILDER CONTRACT",
            "source": "b.md",
            "text": "no blocking issue",
            "error": "",
            "seconds": 2.0,
            "verdict": "clear",
            "markers": [],
        },
        {
            "key": "invariants",
            "label": "INVARIANTS",
            "source": "c.md",
            "text": "",
            "error": "boom",
            "seconds": 0.2,
            "verdict": "unclear",
            "markers": [],
        },
    ]
    merged = merge_critiques("is this a leak?", critics)
    assert "Verdict: BLOCKED" in merged and "AUDITOR RUBRIC" in merged
    assert "leak in Update() / must fix" in merged
    assert "## 2. BUILDER CONTRACT" in merged and "`b.md`" in merged
    assert "_Failed:_ `boom`" in merged
    assert "is this a leak?" in merged


def test_critic_specs_skips_files_that_do_not_exist(tmp_path):
    present = tmp_path / "auditor.md"
    present.write_text("SPEC", encoding="utf-8")
    specs = critic_specs(
        {
            "auditor_md_path": str(present),
            "builder_md_path": str(tmp_path / "missing.md"),
            "invariants_md_path": "",
        }
    )
    assert [(key, label) for key, label, _path in specs] == [("rubric", "AUDITOR RUBRIC")]


def test_run_three_step_isolates_a_failing_critic(tmp_path, monkeypatch):
    import hal.chat as chat_module

    cfg = {}
    for key, name in (
        ("auditor_md_path", "auditor"),
        ("builder_md_path", "builder"),
        ("invariants_md_path", "invariants"),
    ):
        path = tmp_path / f"{name}.md"
        path.write_text(f"{name.upper()} SPEC", encoding="utf-8")
        cfg[key] = str(path)

    seen_history: list[str] = []

    class FakeSession:
        def __init__(self, cfg, repo, thread, log=None, should_stop=None):
            self.rubric = thread.rubric_md

        def plan(self, question, paths, frame=None, history_md=""):
            seen_history.append(history_md)
            return {"rubric": self.rubric, "question": question}

        def send(self, plan, on_chunk=None):
            if "INVARIANTS SPEC" in plan["rubric"]:
                raise RuntimeError("critic exploded")

            class Reply:
                text = f"critique of {plan['rubric']}"
                error = ""

            return Reply()

    monkeypatch.setattr(chat_module, "ChatSession", FakeSession)
    merged, critics = run_three_step(cfg, tmp_path, "why?", history_md="GATE: 1 attempt")
    assert [critic["label"] for critic in critics] == [
        "AUDITOR RUBRIC",
        "BUILDER CONTRACT",
        "INVARIANTS",
    ]
    assert "critique of AUDITOR SPEC" in merged
    assert "critic exploded" in merged
    assert seen_history == ["GATE: 1 attempt"] * 3
    assert merged.index("AUDITOR RUBRIC") < merged.index("BUILDER CONTRACT")
