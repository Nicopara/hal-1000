"""Stacks are data: a manifest either describes a registered gate or it is refused."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hal.cli import main
from hal.gate_registry import gates
from hal.stacks import (
    first_problem,
    format_stacks,
    load_stacks,
    normalize,
    stack_defaults,
    stack_for_gate,
    stack_from_manifest,
)

ROOT = Path(__file__).resolve().parents[1]
GATE_KEYS = {spec.key for spec in gates()}


def _manifest(**over) -> dict:
    base = {
        "key": "demo",
        "label": "Demo stack",
        "gate": "generic_script",
        "preset": "generic",
        "scanner": {"include": ["**/*.py"], "exclude": ["**/.venv/**"]},
        "fields": [{"key": "bench_path", "label": "Bench script", "default": "bench.py"}],
    }
    base.update(over)
    return base


def test_the_shipped_stacks_all_load_and_point_at_real_gates():
    stacks, problems = load_stacks(ROOT, None, GATE_KEYS)
    assert problems == {}
    assert {"godot_csharp", "cargo_bench", "generic"} <= set(stacks)
    for stack in stacks.values():
        assert stack["gate"] in GATE_KEYS
        assert stack["scanner"]["include"]


def test_a_manifest_that_fits_normalizes_every_optional_part():
    stack, problems = stack_from_manifest(_manifest(), GATE_KEYS)
    assert problems == []
    assert stack["tools"] == []
    assert stack["summary"] == ""
    assert stack["scanner"] == {"include": ["**/*.py"], "exclude": ["**/.venv/**"]}
    assert stack["fields"][0]["kind"] == "text"


def test_a_manifest_without_a_scanner_reads_everything():
    stack, problems = stack_from_manifest(_manifest(scanner=None), GATE_KEYS)
    assert problems == []
    assert stack["scanner"]["include"] == ["**/*"]


@pytest.mark.parametrize(
    "over, expected",
    [
        ({"key": ""}, "'key' must be a non-empty string"),
        ({"key": "Demo Stack"}, "is not a stack key"),
        ({"gate": "nope"}, "gate 'nope' is not registered"),
        ({"surprise": 1}, "unknown field(s): surprise"),
        ({"tools": "git"}, "'tools' must be a list"),
        ({"scanner": {"include": []}}, "'scanner.include' needs at least one glob"),
        ({"scanner": {"include": ["../outside/*.py"]}}, "must stay inside the repo"),
        ({"scanner": {"include": ["**/*.py"], "junk": []}}, "unknown scanner field(s): junk"),
        ({"fields": [{"label": "no key"}]}, "each field needs a 'key'"),
        ({"fields": [{"key": "a", "label": "A", "kind": "wat"}]}, "kind must be one of"),
        (
            {"fields": [{"key": "a", "label": "A"}, {"key": "a", "label": "A again"}]},
            "declared twice",
        ),
    ],
)
def test_bad_manifests_are_refused_with_a_reason(over, expected):
    stack, problems = stack_from_manifest(_manifest(**over), GATE_KEYS)
    assert stack == {}
    assert problems and expected in problems[0]


def test_absolute_globs_are_refused():
    assert first_problem(_manifest(scanner={"include": ["C:/repo/**/*.cs"]}), GATE_KEYS)
    assert first_problem(_manifest(scanner={"include": ["/repo/**/*.cs"]}), GATE_KEYS)


def test_a_workspace_stack_overrides_the_shipped_one(tmp_path):
    folder = tmp_path / "stacks" / "generic"
    folder.mkdir(parents=True)
    (folder / "stack.json").write_text(
        json.dumps(_manifest(key="generic", label="Mine", gate="cargo_bench")), encoding="utf-8"
    )
    stacks, problems = load_stacks(ROOT, tmp_path, GATE_KEYS)
    assert problems == {}
    assert stacks["generic"]["label"] == "Mine"
    assert stacks["generic"]["gate"] == "cargo_bench"


def test_a_broken_workspace_stack_is_reported_and_ignored(tmp_path):
    folder = tmp_path / "stacks" / "bad"
    folder.mkdir(parents=True)
    (folder / "stack.json").write_text("{not json", encoding="utf-8")
    stacks, problems = load_stacks(ROOT, tmp_path, GATE_KEYS)
    assert "generic" in stacks  # the shipped ones still load
    assert "bad" in problems and "not JSON" in problems["bad"][0]


def test_stack_defaults_become_config_keys():
    stack = normalize(_manifest(fields=[
        {"key": "bench_path", "label": "Bench script", "default": "bench.py"},
        {"key": "seeds", "label": "Seeds", "default": "1,2,3"},
        {"key": "cargo_bench_bin", "label": "Bench binary"},
    ]))
    defaults = stack_defaults(stack)
    assert defaults == {
        "gate_mode": "generic_script",
        "prompt_preset": "generic",
        "bench_path": "bench.py",
        "seeds": "1,2,3",
    }


def test_stack_for_gate_finds_the_picker_entry():
    stacks, _ = load_stacks(ROOT, None, GATE_KEYS)
    assert stack_for_gate(stacks, "cargo_bench") == "cargo_bench"
    assert stack_for_gate(stacks, "nope") == ""


def test_format_stacks_names_both_the_good_and_the_refused():
    text = format_stacks(
        {"demo": normalize(_manifest())}, {"bad": ["the manifest must be a JSON object"]}
    )
    assert "demo" in text and "generic_script" in text
    assert "bad" in text and "REFUSED" in text


def test_cli_lists_the_stacks_without_a_config(capsys):
    assert main(["stacks"]) == 0
    out = capsys.readouterr().out
    assert "godot_csharp" in out and "generic" in out
