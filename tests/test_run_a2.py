"""run.py on an Assignment 2 day (a folder written by incident_generator.py).

The day is validation day 0 (seed 42) cut to its first 40 incidents, so a run
stays short; the city, shifts and release rule are those of a real day.
run.py must do exactly what the ladder does for one (day, step): checked by
comparing its files with a direct run_day call.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

import run
from emergency.allocation import run_day
from emergency.data import Replay, load_scenario
from emergency.learning import Forecaster
from emergency.plan import move_entries, plan_entries, validate_plan
from emergency.positioning import Persistence, Station, Stay, ZoneRule
from emergency.world import build_world

ROOT = Path(__file__).resolve().parent.parent
INCIDENTS = 40


@pytest.fixture(scope="module")
def day(tmp_path_factory):
    out = tmp_path_factory.mktemp("days")
    subprocess.run([sys.executable, str(ROOT / "generator" / "incident_generator.py"), "--seed", "42",
                    "--validation", "1", "--output", str(out)], check=True, capture_output=True)
    folder = out / "Scenario1"
    lines = (folder / "incidents.csv").read_text(encoding="utf-8").splitlines()
    (folder / "incidents.csv").write_text("\n".join(lines[:1 + INCIDENTS]) + "\n", encoding="utf-8")
    return folder


def outputs(folder):
    return (json.loads((folder / "plan.json").read_text()), json.loads((folder / "moves.json").read_text()),
            (folder / "statistics.txt").read_text())


def test_day_is_recognised_by_its_shift_roster(day):
    assert run.is_assignment2(day)
    assert not run.is_assignment2(ROOT / "Scenarios" / "Scenario1")


def test_default_is_our_system_and_writes_a_valid_plan_with_moves(day, tmp_path):
    assert run.main([str(day), "--out", str(tmp_path)]) == 0
    plan, moves, text = outputs(tmp_path)
    scenario = load_scenario(day)
    assert len(scenario.incidents) == INCIDENTS
    assert validate_plan(plan, scenario, build_world(scenario), moves).valid
    assert moves, "the MLP rule moves idle responders on this day"
    assert "policy = mlp" in text and "node limit = 2000" in text
    assert "Assignment 2 day numbers" in text and f" * Moves of idle responders: {len(moves)} (" in text


def test_files_are_those_of_run_day_with_the_same_settings(day, tmp_path):
    # The ladder's step 2 for this day, called directly.
    assert run.main([str(day), "--out", str(tmp_path), "--policy", "station", "--node-limit", "50"]) == 0
    scenario = load_scenario(day)
    world = build_world(scenario)
    result = run_day(scenario.city, world, Replay(scenario.incidents), revise=True, node_limit=50,
                     policy=Station(scenario.city))
    plan, moves, _ = outputs(tmp_path)
    assert plan == json.loads(json.dumps(plan_entries(result.assignments)))
    assert moves == json.loads(json.dumps(move_entries(result.moves))) and moves


@pytest.mark.parametrize("name, kind, forecast", [
    ("stay", Stay, None), ("station", Station, None), ("last30", ZoneRule, Persistence),
    ("hours", ZoneRule, "stand-in"), ("mlp", ZoneRule, Forecaster)])
def test_each_policy_name_gives_its_ladder_step(day, tmp_path, monkeypatch, name, kind, forecast):
    seen = {}
    real = run.run_day

    def spy(*args, **kwargs):
        seen.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(run, "run_day", spy)
    # The hour table would generate 96 training days: replaced by a uniform stand-in.
    def stand_in(now, released):
        return [1.0] * 6

    monkeypatch.setattr(run.HourTable, "fit", staticmethod(lambda days: stand_in))
    monkeypatch.setattr(run, "load_days", lambda *args: None)
    assert run.main([str(day), "--out", str(tmp_path), "--policy", name, "--node-limit", "20"]) == 0
    assert type(seen["policy"]) is kind and seen["node_limit"] == 20 and seen["revise"] is True
    if forecast == "stand-in":
        assert seen["policy"]._forecast is stand_in
    elif forecast is not None:
        assert type(seen["policy"]._forecast) is forecast


def test_stay_moves_nobody_and_no_revise_is_passed_on(day, tmp_path, monkeypatch):
    seen = {}
    real = run.run_day
    monkeypatch.setattr(run, "run_day", lambda *a, **kw: seen.update(kw) or real(*a, **kw))
    assert run.main([str(day), "--out", str(tmp_path), "--policy", "stay", "--no-revise",
                     "--node-limit", "20"]) == 0
    plan, moves, text = outputs(tmp_path)
    assert seen["revise"] is False  # the planner itself, not only the text
    assert moves == [] and "revise = False" in text and "policy = stay" in text


def test_node_limit_warnings_become_one_count(day, tmp_path, capsys):
    assert run.main([str(day), "--out", str(tmp_path), "--policy", "stay", "--node-limit", "1"]) == 0
    scenario = load_scenario(day)
    result = run_day(scenario.city, build_world(scenario), Replay(scenario.incidents), revise=True,
                     node_limit=1, policy=Stay())
    hits = sum("node limit" in w for w in result.warnings)
    assert hits > 0
    assert "node limit" not in capsys.readouterr().out.split("System statistics:")[0]
    assert f"node limit was reached (best plan so far used): {hits}" in outputs(tmp_path)[2]


def test_monte_carlo_of_a_fixed_plan_is_refused_for_a_day(day, tmp_path, capsys):
    assert run.main([str(day), "--out", str(tmp_path), "--samples", "5"]) == 2
    assert "A2-45" in capsys.readouterr().err and not (tmp_path / "plan.json").exists()


def test_missing_model_gives_exit_code_2(day, tmp_path, capsys):
    assert run.main([str(day), "--out", str(tmp_path), "--model", str(tmp_path / "none")]) == 2
    assert capsys.readouterr().err.startswith("error:")


def test_assignment1_folder_writes_no_moves(tmp_path):
    assert run.main(["Scenario1", "--out", str(tmp_path), "--samples", "0", "--policy", "stay"]) == 0
    assert (tmp_path / "plan.json").exists() and not (tmp_path / "moves.json").exists()
    assert "policy" not in (tmp_path / "statistics.txt").read_text()


def test_node_limit_below_one_is_a_usage_error():
    with pytest.raises(SystemExit) as exc:
        run.main(["--node-limit", "0"])
    assert exc.value.code == 2
