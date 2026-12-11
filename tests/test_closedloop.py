"""Tests for the closed-loop Monte Carlo (A2-45): truth.py and closedloop.py.

A small hand-made city (expected costs = what the planner believes; the true
time of each road is set per test, 1 s unless given):

         10        10
    A ------> B ------> G
    |         |         ^
    | 15      | 100     | 15
    +-------> C --------+
"""

import dataclasses
from pathlib import Path

import pytest

from emergency.allocation import Assignment, run_day
from emergency.allocation.moves import Move
from emergency.data import ALWAYS_ON_DUTY, Incident, Priority, Replay, Responder, ResponderType, load_scenario
from emergency.evaluation import SampledWorld
from emergency.evaluation import closedloop
from emergency.evaluation.closedloop import run_closed
from emergency.evaluation.truth import Truth, Unit, expected_sample
from emergency.positioning import Persistence, Station, ZoneRule, make_zones
from emergency.search import travel_table
from tests.helpers import toy_world
from tests.test_simulation_a2 import gen, light_day  # noqa: F401  (fixtures)

ROOT = Path(__file__).resolve().parent.parent
EXPECTED = {("A", "B"): 10, ("B", "G"): 10, ("A", "C"): 15, ("B", "C"): 100, ("C", "G"): 15}
R = Responder("R", ResponderType.AMBULANCE, "A", frozenset({"X"}), 0.0)


def sampled(blocked=(), **times):
    """True travel times; every road takes 1 s unless given, e.g. AB=7."""
    return SampledWorld(frozenset(blocked), {e: float(times.get("".join(e), 1.0)) for e in EXPECTED
                                             if e not in blocked})


def unit_in(sample, shifts=ALWAYS_ON_DUTY):
    return Unit(R, shifts), Truth(toy_world(EXPECTED), sample)


def task(path, departure=0.0, arrival=20.0, iid="I"):
    return Assignment("R", iid, tuple(path), departure, arrival, arrival + 3)


# --------------------------------------------------------------------------- #
# Truth and Unit
# --------------------------------------------------------------------------- #

def test_expected_sample_is_what_the_planner_believes():
    world = toy_world({**EXPECTED, ("G", "A"): None})
    sample = expected_sample(world)
    assert sample.blocked == {("G", "A")} and sample.time == {e: float(c) for e, c in EXPECTED.items()}


def test_drives_the_planned_path_in_the_true_times():
    unit, truth = unit_in(sampled(AB=7, BG=8))
    agenda = [task("ABG", departure=5, arrival=25)]
    unit.step(100, truth, agenda, {"I": 3})
    assert agenda == [] and unit.tasks == [Assignment("R", "I", ("A", "B", "G"), 5, 20, 23)]
    assert (unit.node, unit.free) == ("G", 23)


def test_waits_for_the_planned_departure_and_for_being_free():
    unit, truth = unit_in(sampled(AB=10, BG=10))
    agenda = [task("ABG", departure=5, arrival=25)]
    unit.step(4, truth, agenda, {"I": 3})
    assert unit.leg is None and len(agenda) == 1  # not before the planned departure
    unit.free = 30  # e.g. the previous task took longer
    unit.step(100, truth, agenda, {"I": 3})
    assert unit.tasks[0].departure == 30 and unit.tasks[0].arrival == 50


def test_planner_sees_the_plan_shifted_by_the_delay_at_the_last_node():
    unit, truth = unit_in(sampled(AB=12, BG=10))
    agenda = [task("ABG", departure=5, arrival=25)]
    unit.step(10, truth, agenda, {"I": 3})
    assert unit.belief(10, truth) == ("G", 25 + 3)  # nothing known yet between A and B
    unit.step(18, truth, agenda, {"I": 3})  # reached B at 17 instead of 15
    assert unit.belief(18, truth) == ("G", 27 + 3)


def test_blocked_road_is_found_at_its_start_shared_and_avoided():
    unit, truth = unit_in(sampled(blocked=[("B", "G")], AB=10, BC=90, CG=15))
    unit.step(500, truth, [task("ABG")], {"I": 3})
    assert unit.tasks[0].path == ("A", "B", "C", "G") and unit.tasks[0].arrival == 115
    assert truth.known == {("B", "G")} and truth.found == [(10, ("B", "G"))] and truth.changed
    assert truth.table["A"].time_to("G") == 30  # the planner now plans A-C-G


def test_during_a_detour_the_planner_uses_its_table_from_the_last_node():
    unit, truth = unit_in(sampled(blocked=[("B", "G")], AB=10, BC=90, CG=15))
    agenda = [task("ABG")]
    unit.step(50, truth, agenda, {"I": 3})  # at B at 10, now on B->C
    assert unit.belief(50, truth) == ("G", 10 + 115 + 3)  # B-C-G believed 100 + 15


def test_incident_that_cannot_be_reached_goes_back_to_the_planner():
    unit, truth = unit_in(sampled(blocked=[("B", "G"), ("C", "G")]))
    unit.step(500, truth, [task("ABG")], {"I": 3})
    assert unit.failed == ["I"] and unit.tasks == [] and unit.node == "C" and unit.leg is None


def test_a_new_shift_starts_at_the_station():
    unit, truth = unit_in(sampled(), shifts=((0.0, 100.0), (200.0, 300.0)))
    unit.node, unit.free = "G", 50.0  # free while still on duty, then off duty until 200
    unit.step(500, truth, [task("ACG", departure=200, arrival=202)], {"I": 3})
    assert unit.tasks[0].path == ("A", "C", "G") and unit.tasks[0].departure == 200


def test_no_shift_left_gives_the_incident_back():
    unit, truth = unit_in(sampled(), shifts=((0.0, 100.0),))
    unit.free = 150.0
    unit.step(500, truth, [task("ABG", departure=150)], {"I": 3})
    assert unit.failed == ["I"] and unit.tasks == []


def move(path="ABG", departure=0.0):
    return Move("R", tuple(path), departure, (departure, departure + 10, departure + 20)[:len(path)])


@pytest.mark.parametrize("now, stop, driven", [(5, "B", ("A", "B")), (10, "B", ("A", "B")), (0, "A", None)])
def test_interrupted_move_stops_at_the_next_node(now, stop, driven):
    unit, truth = unit_in(sampled(AB=10, BG=10))
    unit.next_move = move()
    unit.step(now, truth, [], {})
    assert unit.heading() == "G"
    unit.interrupt(now)  # at 10 it is exactly at B, at 0 still at A: it stops there
    assert unit.heading() == ("B" if now == 5 else None)  # on its way to B only when between A and B
    unit.step(100, truth, [], {})
    assert unit.node == stop and unit.heading() is None
    assert unit.moves == ([] if driven is None else [Move("R", driven, 0.0, (0.0, 10.0))])


def test_planner_sees_a_move_shifted_by_its_delay():
    unit, truth = unit_in(sampled(AB=12, BG=10))
    unit.next_move = move()
    unit.step(13, truth, [], {})  # at B at 12 instead of 10
    assert unit.belief(13, truth) == ("G", 20 + 2)  # next node G, planned 20, 2 s late


def test_interrupt_drops_a_move_that_has_not_started():
    unit, truth = unit_in(sampled())
    unit.next_move = move(departure=50)
    assert unit.belief(10, truth) == ("A", 50)  # as run_day: the move's first node and departure
    unit.interrupt(10)
    unit.step(100, truth, [], {})
    assert unit.next_move is None and unit.moves == [] and unit.node == "A"


# --------------------------------------------------------------------------- #
# The closed loop
# --------------------------------------------------------------------------- #

def toy_city():
    city = load_scenario(ROOT / "Scenarios" / "Scenario1").city
    return dataclasses.replace(city, graph=toy_world(EXPECTED).graph, responders=(R,), shifts={"R": ALWAYS_ON_DUTY})


def incident(iid="I", location="G", timestamp=0.0):
    return Incident(iid, location, Priority.HIGH, timestamp + 1000, "X", timestamp, 5.0)


def test_expected_truth_gives_exactly_run_day(light_day):
    # A2-45: one simulator, the truth is pluggable. Truth = belief -> the same day as run_day.
    s, world = light_day
    table = travel_table(world, world.graph.nodes)
    zones = make_zones(table, restarts=5)
    for policy in (lambda: Station(s.city), lambda: ZoneRule(s.city, zones, table, Persistence(zones))):
        expected = run_day(s.city, world, Replay(s.incidents), revise=True, node_limit=100, policy=policy())
        closed = run_closed(s.city, world, expected_sample(world), Replay(s.incidents), node_limit=100,
                            policy=policy())
        assert closed == expected and len(expected.moves) > 20


def test_found_blocked_road_is_reported_and_the_detour_driven(monkeypatch):
    calls = []
    real = closedloop.solve_event
    monkeypatch.setattr(closedloop, "solve_event", lambda now, *a, **kw: calls.append(now) or real(now, *a, **kw))
    world = toy_world(EXPECTED)
    result = run_closed(toy_city(), world, sampled(blocked=[("B", "G")], AB=10, BC=90, CG=15),
                        Replay([incident()]), end=10)
    assert [(a.path, a.arrival) for a in result.assignments] == [(("A", "B", "C", "G"), 115)]
    assert result.warnings == ("t=10: blocked road B->G found; planned again",)
    assert calls == [0, 10]  # released at 0; the blocked road alone makes it plan again


def test_replans_without_a_release_when_a_road_turns_out_blocked():
    # Plan at t=0: I1 at B (via A->B), then I2 at G. A->B is blocked: I1 fails at once,
    # and the planner (no new release) gives I2 a new route A-C-G from the new table.
    world = toy_world(EXPECTED)
    sample = sampled(blocked=[("A", "B")], AC=15, CG=15)
    result = run_closed(toy_city(), world, sample, Replay([incident("I1", "B"), incident("I2", "G")]), end=5)
    assert [(a.incident_id, a.path, a.departure) for a in result.assignments] == [("I2", ("A", "C", "G"), 1)]
    assert [i.id for i in result.unhandled] == ["I1"]  # nobody can reach B any more


def test_unreachable_incident_ends_unhandled():
    world = toy_world(EXPECTED)
    result = run_closed(toy_city(), world, sampled(blocked=[("B", "G"), ("C", "G")]),
                        Replay([incident()]), end=10)
    assert result.assignments == () and [i.id for i in result.unhandled] == ["I"]
