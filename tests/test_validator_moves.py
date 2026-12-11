"""Tests for moves.json in the validator (A2-32, A2-34).

Same toy world as test_positioning (checked by hand): B->M 20, M->A 30, A->B 50,
M->C 10, A->C 40, C->A 40. R has its station at A; I1 at B (t=0), I2 at C.
With Station: A->B at 0 (done at 50), move home B->M->A at 300 (arrives 350).
"""

import pytest

from emergency.allocation import run_day
from emergency.data import Replay, Scenario
from emergency.plan import move_entries, plan_entries, validate_plan, validate_plan_text
from emergency.positioning import Station
from tests.helpers import toy_world
from tests.test_positioning import COSTS
from tests.test_simulation_a2 import incident, toy_city

FIRST = {"responder_id": "R", "incident_id": "I1", "path": ["A", "B"], "time": 0}
HOME = {"responder_id": "R", "path": ["B", "M", "A"], "time": 300}


@pytest.fixture
def world():
    return toy_world(COSTS)


def scenario(world, shifts=((0.0, 1e9),), later=()):
    return Scenario("toy", toy_city(world, shifts), (incident("I1", 0),) + tuple(later))


def codes(report):
    return sorted(i.code for i in report.errors + report.warnings)


def test_the_simulated_plan_with_its_moves_is_valid(world):
    s = scenario(world, later=(incident("I2", 310, location="C"),))
    result = run_day(s.city, world, Replay(s.incidents), end=1000, policy=Station(s.city))
    plan, moves = plan_entries(result.assignments), move_entries(result.moves)
    assert moves == [{"responder_id": "R", "path": ["B", "M"], "time": 300},   # cut at M for I2
                     {"responder_id": "R", "path": ["C", "A"], "time": 600}]
    assert codes(validate_plan(plan, s, world, moves)) == []
    # Without moves.json the task to I2 seems to start at the wrong place (P5), and to
    # wait without reason (W4: free at 50, it only leaves at 320, the end of the move).
    assert codes(validate_plan(plan, s, world)) == ["P5", "W4"]


def test_a_move_must_start_where_the_responder_is(world):
    assert codes(validate_plan([FIRST], scenario(world), world, [{**HOME, "path": ["A", "C"]}])) == ["P5"]


def test_a_move_cannot_leave_before_the_task_is_done(world):
    assert codes(validate_plan([FIRST], scenario(world), world, [{**HOME, "time": 30}])) == ["T3"]


def test_a_task_cannot_leave_before_the_move_has_arrived(world):
    s = scenario(world, later=(incident("I2", 0, location="C"),))
    task = {"responder_id": "R", "incident_id": "I2", "path": ["A", "C"], "time": 340}
    assert codes(validate_plan([FIRST, task], s, world, [HOME])) == ["T3"]
    assert codes(validate_plan([FIRST, {**task, "time": 350}], s, world, [HOME])) == []


def test_the_next_task_starts_where_the_move_ended(world):
    s = scenario(world, later=(incident("I2", 400, location="C"),))
    task = {"responder_id": "R", "incident_id": "I2", "path": ["A", "C"], "time": 400}
    assert codes(validate_plan([FIRST, task], s, world, [HOME])) == []
    assert codes(validate_plan([FIRST, {**task, "path": ["B", "M", "C"]}], s, world, [HOME])) == ["P5"]


@pytest.mark.parametrize("shifts, expected", [
    (((0.0, 351.0), (8000.0, 9000.0)), []),
    (((0.0, 350.0), (8000.0, 9000.0)), ["M3"]),   # arrives exactly when the duty ends
    (((0.0, 340.0), (340.0, 345.0), (9000.0, 9999.0)), ["M3"]),  # touching shifts: one duty until 345
    (((0.0, 340.0), (340.0, 400.0), (9000.0, 9999.0)), []),      # ... and until 400: arrives in time
    (((0.0, 250.0), (8000.0, 9000.0)), ["D1", "P5"]),  # off duty at 300; a break: it is at its station
])
def test_moves_and_duty(world, shifts, expected):
    assert codes(validate_plan([FIRST], scenario(world, shifts), world, [HOME])) == expected


def test_after_a_break_a_move_starts_at_the_station(world):
    s = scenario(world, ((0.0, 100.0), (200.0, 1000.0)))
    assert codes(validate_plan([FIRST], s, world, [HOME])) == ["P5"]
    assert codes(validate_plan([FIRST], s, world, [{**HOME, "path": ["A", "C"]}])) == []


@pytest.mark.parametrize("path, expected", [
    (["B", "Z"], ["P1"]),
    (["B", "A"], ["P2"]),               # no direct road
    (["B", "M", "C", "A"], ["W3"]),     # 70 s, the fastest takes 50 s
])
def test_move_routes(world, path, expected):
    assert codes(validate_plan([FIRST], scenario(world), world, [{**HOME, "path": path}])) == expected


@pytest.mark.parametrize("moves, expected", [
    ({"responder_id": "R"}, ["M1"]),
    ([{**HOME, "path": ["B"]}], ["M1"]),
    ([{**HOME, "incident_id": "I1"}], ["M1"]),
    ([{**HOME, "time": True}], ["M1"]),
    ([{**HOME, "time": -1}], ["M1"]),
    ([{**HOME, "responder_id": "Q"}], ["M2"]),
])
def test_malformed_moves(world, moves, expected):
    assert codes(validate_plan([FIRST], scenario(world), world, moves)) == expected


def test_moves_as_text(world):
    s, plan = scenario(world), '[{"responder_id": "R", "incident_id": "I1", "path": ["A", "B"], "time": 0}]'
    assert codes(validate_plan_text(plan, s, world, "[{")) == ["M1"]
    assert codes(validate_plan_text(plan, s, world,
                                    '[{"responder_id": "R", "path": ["B", "M", "A"], "time": 300}]')) == []
    assert codes(validate_plan_text(plan, s, world)) == []
