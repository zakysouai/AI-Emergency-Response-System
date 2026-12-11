"""Tests for the allocation with multi-skill incidents and shifts (T0: no teams yet).

Small hand-made worlds check one rule at a time; random small events are
compared with brute force, now with skill sets and rosters.
"""

import itertools
import random

import pytest

from emergency.allocation import ResponderState, on_duty, schedule_chain, solve_event
from emergency.allocation.csp import _add, _chain_score
from emergency.data import Incident, Priority, Responder, ResponderType
from emergency.search import travel_table
from tests.helpers import toy_world
from tests.test_allocation import brute_force_score

HIGH = Priority.HIGH


def incident(iid, location, skills="X", deadline=10_000.0, timestamp=0.0, time_required=0.0, priority=HIGH):
    return Incident(iid, location, priority, deadline, skills, timestamp, time_required)


def responder(rid, station, capabilities=("X",)):
    return Responder(rid, ResponderType.AMBULANCE, station, frozenset(capabilities), 0.0)


def state(r, shifts, free_at=0.0, location=None):
    return ResponderState(free_at, location or r.start_location, shifts, r.start_location)


def solve(world, incidents, responders, states, now=0.0):
    table = travel_table(world, world.graph.nodes)
    return solve_event(now, incidents, responders, states, table), table


def ids(solution):
    return {rid: [inc.id for inc in chain] for rid, chain in solution.chains.items()}


# --------------------------------------------------------------------------- #
# T0: one responder must hold every skill (A2-5)
# --------------------------------------------------------------------------- #

def test_only_a_responder_with_every_skill_is_a_candidate():
    world = toy_world({("A", "B"): 1, ("C", "B"): 50})
    near = responder("NEAR", "A", ("X",))  # much closer, but misses Y
    full = responder("FULL", "C", ("X", "Y", "Z"))
    states = {r.id: state(r, ((0.0, 1e9),)) for r in (near, full)}
    solution, _ = solve(world, [incident("I", "B", skills="X;Y")], [near, full], states)
    assert ids(solution) == {"FULL": ["I"]}


def test_no_single_responder_with_every_skill_is_unhandled_in_t0():
    world = toy_world({("A", "B"): 1, ("C", "B"): 1})
    x, y = responder("RX", "A", ("X",)), responder("RY", "C", ("Y",))
    states = {r.id: state(r, ((0.0, 1e9),)) for r in (x, y)}
    solution, _ = solve(world, [incident("I", "B", skills="X;Y")], [x, y], states)
    assert ids(solution) == {} and [i.id for i in solution.unhandled] == ["I"]


# --------------------------------------------------------------------------- #
# Shifts in a chain (A2-10 .. A2-13)
# --------------------------------------------------------------------------- #

def test_off_duty_responder_leaves_at_the_start_of_its_shift():
    world = toy_world({("S", "B"): 10})
    r = responder("R", "S")
    [task] = schedule_chain("R", state(r, ((300.0, 400.0),)), [incident("I", "B")], 0.0,
                            travel_table(world, "SB"))
    assert (task.departure, task.arrival, task.path) == (300, 310, ("S", "B"))


def test_task_after_overtime_starts_from_the_station_in_the_next_shift():
    # Leaves L at 90 (on duty), arrives at B at 100, works 50 s: free at 150, in overtime.
    # The next task can only leave at 8000, from the station S.
    world = toy_world({("L", "B"): 10, ("B", "C"): 1, ("S", "C"): 30})
    r = responder("R", "S")
    chain = [incident("I1", "B", time_required=50), incident("I2", "C")]
    first, second = schedule_chain("R", state(r, ((0.0, 100.0), (8000.0, 9000.0)), 90.0, "L"), chain, 0.0,
                                   travel_table(world, "LBCS"))
    assert (first.departure, first.arrival, first.finish) == (90, 100, 150)
    assert (second.departure, second.arrival, second.path) == (8000, 8030, ("S", "C"))


def test_no_shift_left_means_unhandled():
    world = toy_world({("S", "B"): 10})
    r = responder("R", "S")
    solution, _ = solve(world, [incident("I", "B", timestamp=200)], [r], {"R": state(r, ((0.0, 100.0),))}, now=200)
    assert ids(solution) == {} and [i.id for i in solution.unhandled] == ["I"]


def test_planner_counts_on_a_shift_that_starts_later():
    # ON is on duty but far (arrives at 100); OFF starts at 50 next door (arrives at 60).
    world = toy_world({("A", "B"): 100, ("S", "B"): 10})
    on, off = responder("ON", "A"), responder("OFF", "S")
    states = {"ON": state(on, ((0.0, 1e9),)), "OFF": state(off, ((50.0, 1e9),))}
    solution, table = solve(world, [incident("I", "B")], [on, off], states)
    assert ids(solution) == {"OFF": ["I"]}
    assert schedule_chain("OFF", states["OFF"], solution.chains["OFF"], 0.0, table)[0].arrival == 60


def test_shifts_need_a_station():
    with pytest.raises(ValueError, match="needs a station"):
        ResponderState(0.0, "A", ((0.0, 100.0),))


# --------------------------------------------------------------------------- #
# Random small events against brute force
# --------------------------------------------------------------------------- #

NODES = "SABCD"
# The assumptions that keep branch-and-bound exact with shifts (csp.py docstring):
# the cycle S->A->B->C->D->S makes every node reach every node, and every break
# (80 s) is longer than any trip (at most 4 roads of 15 s).
CYCLE = list(zip(NODES, NODES[1:] + NODES[0]))
ROSTERS = [((0.0, 1e9),), ((0.0, 30.0), (110.0, 1e9)), ((20.0, 60.0), (140.0, 400.0)), ((0.0, 25.0),)]


def random_event(rng):
    costs = {(a, b): rng.randint(1, 15) for a in NODES for b in NODES
             if a != b and ((a, b) in CYCLE or rng.random() < 0.5)}
    world = toy_world(costs, extra_nodes=NODES)
    responders = [responder(f"R{k}", rng.choice(NODES), rng.choice([("X",), ("Y",), ("X", "Y")]))
                  for k in range(rng.randint(1, 3))]
    states = {r.id: state(r, rng.choice(ROSTERS), free_at=rng.choice([0.0, 10.0, 40.0]), location=rng.choice(NODES))
              for r in responders}
    incidents = [incident(f"I{k}", rng.choice(NODES), skills=rng.choice(["X", "Y", "X;Y"]),
                          deadline=rng.randint(10, 200), time_required=rng.randint(0, 30),
                          priority=rng.choice(list(Priority)))
                 for k in range(rng.randint(1, 4))]
    return world, incidents, responders, states


@pytest.mark.parametrize("seed", range(1000))
def test_random_event_matches_brute_force(seed):
    world, incidents, responders, states = random_event(random.Random(seed))
    solution, table = solve(world, incidents, responders, states)
    score = (0.0,) * (len(Priority) + 2)
    for rid, chain in solution.chains.items():
        score = _add(score, _chain_score(states[rid], chain, 0.0, table)[0])
        for task in schedule_chain(rid, states[rid], chain, 0.0, table):
            assert on_duty(states[rid].shifts, task.departure)  # never departs off duty
    assert score == pytest.approx(brute_force_score(0.0, incidents, responders, states, table))


def test_brute_force_cases_really_use_shifts_and_skills():
    # Guard against a test that passes because the random cases are too easy.
    off_duty_start = multi_skill = 0
    for seed in range(300):
        world, incidents, responders, states = random_event(random.Random(seed))
        solution, table = solve(world, incidents, responders, states)
        multi_skill += any(len(i.skills) > 1 for c in solution.chains.values() for i in c)
        off_duty_start += any(task.path[0] == states[rid].station and task.departure > 0 and
                              not on_duty(states[rid].shifts, states[rid].free_at)
                              for rid, c in solution.chains.items()
                              for task in schedule_chain(rid, states[rid], c, 0.0, table))
    assert multi_skill > 50 and off_duty_start > 20
