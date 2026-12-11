"""Tests for the event loop on releases (A2-1, A2-2, A2-27, A2-28, A2-31)."""

import dataclasses
import importlib
import sys
from pathlib import Path

import pytest

import emergency.allocation.simulation as simulation
from emergency.allocation import EventSolution, check_assumptions, run_day
from emergency.data import ALWAYS_ON_DUTY, FromGenerator, Incident, Priority, Replay, load_city, load_scenario
from emergency.plan import plan_entries, validate_plan
from emergency.search import travel_table
from emergency.world import build_world
from tests.helpers import toy_world

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def gen():
    sys.path.insert(0, str(ROOT / "generator"))
    try:
        yield importlib.import_module("incident_generator")
    finally:
        sys.path.remove(str(ROOT / "generator"))


@pytest.fixture(scope="module")
def light_day(gen, tmp_path_factory):
    """A lighter generated day (70% demand) to keep the suite fast."""
    folder = tmp_path_factory.mktemp("days") / "light"
    gen.write_scenario(folder, seed=42, day=3, split="training", demand_scale=0.7)
    scenario = load_scenario(folder)
    return scenario, build_world(scenario)


def incident(iid, timestamp, location="B"):
    return Incident(iid, location, Priority.HIGH, timestamp + 1000, "X", float(timestamp), 0.0)


def toy_city(world, shifts=ALWAYS_ON_DUTY):
    """Scenario1's city with one responder R at A that holds skill X."""
    city = load_scenario(ROOT / "Scenarios" / "Scenario1").city
    r = dataclasses.replace(city.responders[0], id="R", start_location="A", capabilities=frozenset({"X"}),
                            available_from=0.0)
    return dataclasses.replace(city, graph=world.graph, responders=(r,), shifts={"R": shifts})


# --------------------------------------------------------------------------- #
# Releases drive the planner
# --------------------------------------------------------------------------- #

def test_generator_and_replay_give_the_same_day(gen, light_day):
    s, world = light_day
    official = FromGenerator(gen.IncidentGenerator(seed=42, day=3, split="training", demand_scale=0.7), s.graph)
    assert run_day(s.city, world, official) == run_day(s.city, world, Replay(s.incidents))


@pytest.mark.parametrize("cut", [7200, 21600])
def test_incidents_after_t_do_not_change_what_departed_before_t(light_day, cut):
    # A2-1: with revise, the full day and the day cut at T agree on every task that
    # departed at or before T, so nothing before T used an incident from after T.
    s, world = light_day
    full = run_day(s.city, world, Replay(s.incidents), revise=True, node_limit=200)
    cut_day = run_day(s.city, world, Replay([i for i in s.incidents if i.timestamp <= cut]),
                      revise=True, node_limit=200)
    assert {a for a in full.assignments if a.departure <= cut} == \
           {a for a in cut_day.assignments if a.departure <= cut}
    assert sum(a.departure <= cut for a in full.assignments) > 30


def test_generated_day_gives_a_valid_plan(light_day):
    s, world = light_day
    for revise in (False, True):
        result = run_day(s.city, world, Replay(s.incidents), revise=revise, node_limit=200)
        report = validate_plan(plan_entries(result.assignments), s, world)
        assert report.valid, [i.message for i in report.errors][:3]


def test_polling_step_delays_the_plan_to_the_next_poll():
    world = toy_world({("A", "B"): 5})
    city = toy_city(world)
    every_second = run_day(city, world, Replay([incident("I", 61)]), end=200)
    every_minute = run_day(city, world, Replay([incident("I", 61)]), end=200, step=60)
    assert every_second.assignments[0].departure == 61
    assert every_minute.assignments[0].departure == 120


def test_nothing_is_released_after_the_end_of_the_day():
    world = toy_world({("A", "B"): 5})
    result = run_day(toy_city(world), world, Replay([incident("I1", 100), incident("I2", 101)]), end=100)
    assert [a.incident_id for a in result.assignments] == ["I1"] and result.unhandled == ()


# --------------------------------------------------------------------------- #
# Unplanned incidents are tried again at every event (A2-28)
# --------------------------------------------------------------------------- #

def test_unplanned_incident_is_tried_again_at_the_next_event(monkeypatch):
    # A fake CSP that refuses I1 the first time it sees it: the loop must offer
    # I1 again at the next release (t=10), and keep the result.
    seen = []
    real_solve = simulation.solve_event

    def fake_solve(now, incidents, *args):
        seen.append((now, sorted(i.id for i in incidents)))
        if now == 0:
            return EventSolution({}, list(incidents), 1, True)
        return real_solve(now, incidents, *args)

    monkeypatch.setattr(simulation, "solve_event", fake_solve)
    world = toy_world({("A", "B"): 5})
    result = run_day(toy_city(world), world, Replay([incident("I1", 0), incident("I2", 10)]), end=50)
    assert seen == [(0, ["I1"]), (10, ["I1", "I2"])]
    assert sorted(a.incident_id for a in result.assignments) == ["I1", "I2"] and result.unhandled == ()


def test_still_unplanned_at_the_end_is_unhandled():
    # Only shift [0, 10): an incident at 20 can never be done.
    world = toy_world({("A", "B"): 5})
    result = run_day(toy_city(world, ((0.0, 10.0),)), world, Replay([incident("I1", 20)]), end=50)
    assert result.assignments == () and [i.id for i in result.unhandled] == ["I1"]


# --------------------------------------------------------------------------- #
# Assumptions of branch-and-bound (csp.py docstring)
# --------------------------------------------------------------------------- #

def test_supplied_city_meets_the_assumptions():
    city = load_city(ROOT / "generator" / "city")
    assert check_assumptions(city, travel_table(build_world(city), city.graph.nodes)) == []


def test_assumptions_only_matter_with_breaks():
    world = toy_world({("A", "B"): 5})  # B cannot reach A
    table = travel_table(world, "AB")
    assert check_assumptions(toy_city(world), table) == []
    assert check_assumptions(toy_city(world, ((0.0, 10.0), (10.0, 20.0))), table) == []  # touching: no break


def test_unreachable_pairs_and_short_breaks_are_reported():
    world = toy_world({("A", "B"): 5})  # B cannot reach A
    table = travel_table(world, "AB")
    unreachable, short = check_assumptions(toy_city(world, ((0.0, 10.0), (14.0, 20.0))), table)
    assert unreachable.startswith("1 ordered node pairs are unreachable")
    assert short.startswith("shortest break 4 s is not longer than the longest trip 5 s")
    # A break exactly as long as the longest trip is not enough: it must be longer.
    assert len(check_assumptions(toy_city(world, ((0.0, 10.0), (15.0, 20.0))), table)) == 2
    assert check_assumptions(toy_city(world, ((0.0, 10.0), (16.0, 20.0))), table) == [unreachable]
