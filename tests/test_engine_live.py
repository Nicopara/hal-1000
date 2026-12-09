from pathlib import Path

from hal.engine import Engine, EngineCallbacks
from hal.providers import ProviderResult


def make_engine(tmp_path: Path) -> tuple[Engine, list[dict]]:
    snapshots: list[dict] = []
    engine = Engine(
        "grind",
        {"repo_path": str(tmp_path)},
        [],
        {},
        EngineCallbacks(metrics=lambda snapshot: snapshots.append(snapshot)),
        base_dir=tmp_path,
    )
    return engine, snapshots


def test_live_span_counts_nested_roles_and_clears(tmp_path):
    engine, snapshots = make_engine(tmp_path)
    assert engine.live_snapshot() == {}
    with engine.live_span("refuter"):
        assert engine.live_snapshot() == {"refuter": 1}
        with engine.live_span("refuter"):
            assert engine.live_snapshot() == {"refuter": 2}
        assert engine.live_snapshot() == {"refuter": 1}
    assert engine.live_snapshot() == {}
    assert snapshots[-1]["live_agents"] == {}


def test_live_span_publishes_on_entry_and_exit(tmp_path):
    engine, snapshots = make_engine(tmp_path)
    with engine.live_span("builder"):
        pass
    seen = [snapshot["live_agents"] for snapshot in snapshots]
    assert {"builder": 1} in seen
    assert seen[-1] == {}


def test_run_agent_counts_the_call_and_accumulates_spend(tmp_path, monkeypatch):
    import hal.engine as engine_module

    engine, _snapshots = make_engine(tmp_path)

    def fake_agent(role, prompt, repo, cfg, **kwargs):
        # The span has to be visible to anything watching while the call is in flight.
        assert engine.live_snapshot() == {"builder": 1}
        return ProviderResult(text="ok", cost_usd=0.25)

    monkeypatch.setattr(engine_module, "run_provider_agent", fake_agent)
    result = engine.run_agent("builder", "do the thing")
    assert result.text == "ok"
    assert engine.live_snapshot() == {}
    assert engine.metrics["agent_calls"] == 1
    assert engine.metrics["spend_usd"] == 0.25

    engine.run_agent("builder", "again")
    assert engine.metrics["agent_calls"] == 2
    assert engine.metrics["spend_usd"] == 0.5


def test_run_agent_clears_the_span_even_when_the_provider_raises(tmp_path, monkeypatch):
    import hal.engine as engine_module

    engine, _snapshots = make_engine(tmp_path)

    def boom(*_args, **_kwargs):
        raise RuntimeError("provider died")

    monkeypatch.setattr(engine_module, "run_provider_agent", boom)
    try:
        engine.run_agent("auditor", "look")
    except RuntimeError:
        pass
    assert engine.live_snapshot() == {}
