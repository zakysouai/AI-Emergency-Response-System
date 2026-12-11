"""Tests for moves of idle responders (A2-29) and the policies of steps 1 and 2 (A2-30).

Toy world, checked by hand: B->M 20 s, M->A 30 s (so B->A 50 s via M), A->B 50 s,
M->C 10 s, A->C 40 s, C->A 40 s. Responder R has its station at A.
"""

import dataclasses

import pytest

from emergency.allocation import run_day
from emergency.allocation.moves import Move, cut, position, start_move
from emergency.data import Replay
from emergency.positioning import Station, Stay
from emergency.search import travel_table
from tests.helpers import toy_world
from tests.test_simulation_a2 import incident, toy_city

COSTS = {("B", "M"): 20, ("M", "A"): 30, ("A", "B"): 50, ("M", "C"): 10, ("A", "C"): 40, ("C", "A"): 40}


@pytest.fixture
def world():
    return toy_world(COSTS)


# --------------------------------------------------------------------------- #
# A single move
# --------------------------------------------------------------------------- #

def test_start_move_follows_the_fastest_route(world):
    move = start_move("R", "B", "A", 300, travel_table(world, world.graph.nodes))
    assert move == Move("R", ("B", "M", "A"), 300, (300, 320, 350))
    assert move.arrival == 350


def test_no_move_to_the_same_node_or_an_unreachable_one():
    world = toy_world({("A", "B"): 5}, extra_nodes=["Z"])
    table = travel_table(world, world.graph.nodes)
    assert start_move("R", "A", "A", 0, table) is None
    assert start_move("R", "A", "Z", 0, table) is None


MOVE = Move("R", ("B", "M", "A"), 300, (300, 320, 350))


@pytest.mark.parametrize("now, expected", [
    (250, ("B", 300)),   # not left yet
    (300, ("B", 300)),   # leaving now: can still be stopped at B
    (310, ("M", 320)),   # on the road B->M: finishes it first
    (320, ("M", 320)),
    (321, ("A", 350)),
    (400, ("A", 350)),   # arrived
])
def test_position_is_the_next_node_and_when_it_is_there(now, expected):
    assert position(MOVE, now) == expected


def test_cut_keeps_the_part_up_to_the_next_node():
    assert cut(MOVE, 310) == Move("R", ("B", "M"), 300, (300, 320))
    assert cut(MOVE, 400) == MOVE


# --------------------------------------------------------------------------- #
# Moves in the day loop
# --------------------------------------------------------------------------- #

def day(world, incidents, policy, shifts=((0.0, 1e9),), end=1000, decide_every=300):
    city = toy_city(world, shifts)
    return run_day(city, world, Replay(incidents), end=end, decide_every=decide_every,
                   policy=policy(city) if policy is Station else policy)


class ToC:
    """Sends every idle responder to node C."""

    def destinations(self, now, idle, released):
        return {rid: "C" for rid in idle}


def test_stay_is_the_same_as_no_policy(world):
    incidents = [incident("I1", 0), incident("I2", 400, location="C")]
    assert day(world, incidents, Stay()) == day(world, incidents, None)


def test_station_sends_an_idle_responder_home_at_the_next_decision(world):
    # I1 at B: A->B 50 s, done at 50. At t=300 R is idle at B and drives B->M->A.
    result = day(world, [incident("I1", 0)], Station)
    assert result.moves == (Move("R", ("B", "M", "A"), 300, (300, 320, 350)),)


def test_a_task_interrupts_the_move_at_the_next_node(world):
    # At 310 R is on B->M: it reaches M at 320 and leaves from there to C (10 s).
    result = day(world, [incident("I1", 0), incident("I2", 310, location="C")], Station)
    task = next(a for a in result.assignments if a.incident_id == "I2")
    assert (task.path, task.departure, task.arrival) == (("M", "C"), 320, 330)
    assert result.moves[0] == Move("R", ("B", "M"), 300, (300, 320))
    # After I2 (done at 330 at C) the next decision (600) sends it home from C.
    assert result.moves[1:] == (Move("R", ("C", "A"), 600, (600, 640)),)


def test_no_move_that_arrives_after_the_duty_ends(world):
    # Home would be reached at 350; the shift ends at 340.
    assert day(world, [incident("I1", 0)], Station, shifts=((0.0, 340.0), (8000.0, 9000.0))).moves == ()


def test_no_move_while_off_duty(world):
    # Off duty from 250 to 8000: no decision before 8000 may move R, even to C.
    result = day(world, [incident("I1", 0)], ToC(), shifts=((0.0, 250.0), (8000.0, 9000.0)), end=8100)
    assert [(m.path, m.departure) for m in result.moves] == [(("A", "C"), 8100)]


def test_no_move_while_it_still_has_work(world):
    # I1 takes 400 s on site (done at 450): at t=300 R is busy, at t=600 it goes home.
    result = day(world, [dataclasses.replace(incident("I1", 0), time_required=400.0)], Station)
    assert [m.departure for m in result.moves] == [600]


def test_a_responder_already_on_its_way_is_not_sent_again(world):
    # A decision every 10 s: R is done at 50 (a decision moment) and leaves; at 60, 70,
    # 80 and 90 it is still driving home (until 100) and must not be sent again.
    result = day(world, [incident("I1", 0)], Station, decide_every=10)
    assert result.moves == (Move("R", ("B", "M", "A"), 50, (50, 70, 100)),)
