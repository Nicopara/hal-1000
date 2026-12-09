"""Transport noise must never be mistaken for findings."""

from hal.findings import parse_findings_report, strip_transport_noise

NOISE = (
    "Reading API keys from the system keyring (set them as environment variables to skip this)\n"
    "MCP server 'godot-editor' failed to connect: mcp_transport_failed. "
    "MCP server 'godot-runtime' failed to connect: mcp_transport_failed.\n"
)


def test_clean_survives_cli_chatter():
    findings, meta = parse_findings_report(NOISE + "CLEAN")
    assert findings == []
    assert meta["format"] == "clean"
    assert meta["dropped"] == 0


def test_clean_with_noise_is_not_parsed_as_markdown():
    findings, meta = parse_findings_report(NOISE + "CLEAN\n")
    assert meta["format"] == "clean", "noise must not push a CLEAN answer into the markdown path"
    assert findings == []


def test_findings_survive_cli_chatter():
    body = (
        '[\n  {"file": "Game/A.cs", "line": 3, "severity": "HIGH",'
        ' "title": "lock in hot loop", "evidence": "lock (_x) {}"}\n]'
    )
    findings, meta = parse_findings_report(NOISE + body)
    assert meta["format"] == "json"
    assert len(findings) == 1
    assert findings[0]["title"] == "lock in hot loop"


def test_denied_tool_lines_are_stripped():
    text = "Tool call denied: file_system.bash (Tool execution denied by approval policy)\nCLEAN"
    assert strip_transport_noise(text) == "CLEAN"


def test_model_prose_is_kept():
    text = "### Lock contention\n- file: Game/A.cs\n- line: 12\n"
    assert "Lock contention" in strip_transport_noise(text)
