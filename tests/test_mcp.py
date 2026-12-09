"""The control surface: MCP JSON-RPC, codemode, and the confirm gate on hal_run."""

from __future__ import annotations

import io
import json

from hal.mcp import PROTOCOL_VERSION, TOOLS, call_tool, handle, run_code, serve_stdio


def _workspace(tmp_path) -> None:
    (tmp_path / "hal_config.json").write_text(
        json.dumps({"gate_mode": "cargo_bench", "prompt_preset": "generic"}), encoding="utf-8"
    )
    (tmp_path / "HAL_QUEUE.json").write_text(
        json.dumps(
            [
                {"id": "core-1", "tranche": "core", "enabled": True, "title": "one"},
                {"id": "optional-1", "tranche": "optional", "enabled": False, "title": "two"},
            ]
        ),
        encoding="utf-8",
    )


def test_initialize_announces_the_protocol_and_tools():
    reply = handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert reply["result"]["protocolVersion"] == PROTOCOL_VERSION
    assert reply["result"]["serverInfo"]["name"] == "hal-1000"
    assert reply["result"]["capabilities"]["tools"] == {"listChanged": False}


def test_tools_list_has_the_five_surface_tools():
    reply = handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = [tool["name"] for tool in reply["result"]["tools"]]
    assert names == [tool["name"] for tool in TOOLS]
    assert set(names) == {"hal_status", "hal_queue", "hal_findings", "hal_stacks", "hal_run"}


def test_notifications_get_no_reply_and_unknown_methods_get_an_error():
    assert handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    reply = handle({"jsonrpc": "2.0", "id": 3, "method": "tools/nope"})
    assert reply["error"]["code"] == -32601


def test_status_reads_the_workspace_it_is_given(tmp_path):
    _workspace(tmp_path)
    content = call_tool("hal_status", {"workspace": str(tmp_path)})["content"]
    assert content["gate"] == "cargo_bench"
    assert content["queue"] == {"total": 2, "enabled": 1}
    assert content["run"] == ""


def test_queue_reports_tranche_and_enabled(tmp_path):
    _workspace(tmp_path)
    content = call_tool("hal_queue", {"workspace": str(tmp_path)})["content"]
    assert [row["id"] for row in content["tasks"]] == ["core-1", "optional-1"]
    assert content["tasks"][1]["enabled"] is False


def test_findings_are_empty_without_a_run_and_read_a_real_one(tmp_path):
    assert call_tool("hal_findings", {"workspace": str(tmp_path)})["content"]["count"] == 0
    from hal.pipeline import new_run, write_findings, write_intent

    run = new_run(tmp_path)
    write_intent(run, "find the churn")
    write_findings(run, [{"severity": "HIGH", "title": "alloc", "location": "a.py:L1"}], {})
    content = call_tool("hal_findings", {"workspace": str(tmp_path)})["content"]
    assert content["intent"] == "find the churn"
    assert content["count"] == 1
    assert content["findings"][0]["title"] == "alloc"


def test_stacks_tool_lists_the_catalog(tmp_path):
    content = call_tool("hal_stacks", {})["content"]
    keys = [row["key"] for row in content["stacks"]]
    assert "generic" in keys
    assert content["problems"] == {}


def test_run_needs_confirmation_and_refuses_unknown_commands(tmp_path):
    refused = call_tool("hal_run", {"command": "audit", "workspace": str(tmp_path)})["content"]
    assert refused["started"] is False and "confirm" in refused["reason"]
    unknown = call_tool("hal_run", {"command": "rm -rf", "confirm": True})["content"]
    assert unknown["started"] is False and "not one of" in unknown["reason"]
    dry = call_tool("hal_run", {"command": "audit", "confirm": True, "dry_run": True})["content"]
    assert dry["dry_run"] is True and dry["argv"][-1] == "audit"


def test_unknown_tool_is_an_error_result_not_an_exception():
    outcome = call_tool("hal_nope", {})
    assert outcome["isError"] is True and "unknown tool" in outcome["content"]


def test_codemode_runs_a_snippet_against_the_api(tmp_path):
    _workspace(tmp_path)
    outcome = run_code("result = {'enabled': queue()['count'], 'gate': status()['gate']}", tmp_path)
    assert outcome["ok"] is True
    assert outcome["result"] == {"enabled": 2, "gate": "cargo_bench"}
    assert outcome["api"] == ["status", "queue", "findings", "stacks"]


def test_codemode_reports_a_broken_snippet_without_dying(tmp_path):
    outcome = run_code("import os", tmp_path)
    assert outcome["ok"] is False
    assert "ImportError" in outcome["error"] or "ModuleNotFoundError" in outcome["error"]


def test_serve_stdio_answers_every_line_and_survives_bad_json(tmp_path):
    _workspace(tmp_path)
    lines = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize"}),
            "{not json",
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "hal_status", "arguments": {"workspace": str(tmp_path)}},
                }
            ),
        ]
    )
    out = io.StringIO()
    assert serve_stdio("." , io.StringIO(lines + "\n"), out) == 0
    replies = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
    assert [reply.get("id") for reply in replies] == [1, None, 2]
    assert replies[1]["error"]["code"] == -32700
    assert json.loads(replies[2]["result"]["content"][0]["text"])["gate"] == "cargo_bench"
