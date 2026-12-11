"""Tests for zones, D'Hondt, matching and step 3 (A2-38, A2-43)."""

import dataclasses
import itertools
import random

import pytest

from emergency.allocation import run_day
from emergency.data import ALWAYS_ON_DUTY, Replay, ResponderType, load_city
from emergency.plan import move_entries, plan_entries, validate_plan
from emergency.positioning import Persistence, ZoneRule, Zones, dhondt, make_zones, match
from emergency.search import travel_table
from emergency.world import build_world
from tests.helpers import toy_world
from tests.test_positioning import COSTS
from tests.test_simulation_a2 import ROOT, gen, incident, light_day, toy_city  # noqa: F401 (fixtures)


# --------------------------------------------------------------------------- #
# D'Hondt and matching
# --------------------------------------------------------------------------- #

def test_dhondt_textbook_example():
    # 100 000 / 80 000 / 30 000 / 20 000 votes, 8 seats -> 4 / 3 / 1 / 0.
    assert dhondt([100_000, 80_000, 30_000, 20_000], 8) == [4, 3, 1, 0]


@pytest.mark.parametrize("weights, seats, expected", [
    ([1, 3], 2, [0, 2]),     # 3/1 > 1/1, then 3/2 > 1/1
    ([1, 1], 1, [1, 0]),     # tie: lowest zone
    ([2, 1], 2, [2, 0]),     # 2/1 first, then the tie 2/2 = 1/1 goes to zone 0
    ([2, 1.5], 2, [1, 1]),   # 2/1 first, then 1.5/1 > 2/2
    ([5, 0], 3, [3, 0]),
    ([1, 2], 0, [0, 0]),
])
def test_dhondt_small_cases(weights, seats, expected):
    assert dhondt(weights, seats) == expected


def test_match_is_optimal_against_brute_force():
    rng = random.Random(1)
    for _ in range(300):
        n, k = rng.randint(1, 6), rng.randint(1, 4)
        costs = [[rng.choice([rng.randint(0, 9), float("inf")]) for _ in range(k)] for _ in range(n)]
        seats = [0] * k
        for _ in range(n):
            seats[rng.randrange(k)] += 1
        places = [z for z in range(k) for _ in range(seats[z])]
        brute = min(sum(costs[i][z] for i, z in enumerate(p)) for p in itertools.permutations(places))
        total, zones = match(costs, seats)
        assert total == brute
        assert sorted(zones) == sorted(places) and sum(costs[i][z] for i, z in enumerate(zones)) == total


def test_match_needs_one_seat_per_responder():
    with pytest.raises(ValueError):
        match([[1, 2]], [1, 1])


# --------------------------------------------------------------------------- #
# Zones on the supplied city
# --------------------------------------------------------------------------- #

@pytest.fixture(scope="module")
def city_table():
    city = load_city(ROOT / "generator" / "city")
    world = build_world(city)
    return city, travel_table(world, world.graph.nodes)


def symmetric(table, a, b):
    return (table[a].time_to(b) + table[b].time_to(a)) / 2


def test_zones_are_a_local_optimum_of_k_medoids(city_table):
    _, table = city_table
    zones = make_zones(table)
    assert len(zones.medoids) == 6 and set(zones.zone_of) == set(table)
    for z, medoid in enumerate(zones.medoids):
        members = [n for n in table if zones.zone_of[n] == z]
        assert zones.zone_of[medoid] == z
        best = min(sum(symmetric(table, c, x) for x in members) for c in members)
        assert sum(symmetric(table, medoid, x) for x in members) == pytest.approx(best)
    for n in table:  # every node is in the zone of its nearest medoid
        assert symmetric(table, n, zones.medoids[zones.zone_of[n]]) == \
            pytest.approx(min(symmetric(table, n, m) for m in zones.medoids))
    mean = sum(symmetric(table, n, zones.medoids[zones.zone_of[n]]) for n in table) / len(table)
    assert zones.mean_time == pytest.approx(mean)
    assert make_zones(table) == zones  # fixed seed: the same zones every time


def test_the_best_restart_is_kept(city_table):
    # Measured: the first restart gives 149.9 s, one of the 50 gives 147.2 s.
    _, table = city_table
    assert make_zones(table, restarts=50).mean_time < make_zones(table, restarts=1).mean_time


def test_zone_count_extremes(city_table):
    _, table = city_table
    assert make_zones(table, k=len(table), restarts=1).mean_time == 0
    with pytest.raises(ValueError):
        make_zones(table, k=0)


# --------------------------------------------------------------------------- #
# Persistence and the rule (toy world of test_positioning: A, B, M, C)
# --------------------------------------------------------------------------- #

ZONES = Zones(("A", "C"), {"A": 0, "M": 0, "B": 1, "C": 1}, 0.0)


def test_persistence_counts_the_last_30_minutes_only():
    released = [incident("I1", 199, "A"), incident("I2", 200, "B"), incident("I3", 1000, "M"),
                incident("I4", 2000, "C"), incident("I5", 2001, "C")]
    # Window (200, 2000]: I2 is too old (exactly 30 min), I5 is not released yet at 2000.
    assert Persistence(ZONES)(2000, released) == [1, 1]


def rule_city(world):
    city = toy_city(world)
    r = city.responders[0]
    responders = (r, dataclasses.replace(r, id="R2"),
                  dataclasses.replace(r, id="R3", type=next(t for t in ResponderType if t != r.type)))
    return dataclasses.replace(city, responders=responders, shifts={x.id: ALWAYS_ON_DUTY for x in responders})


@pytest.mark.parametrize("forecast, idle, expected", [
    ([0, 0], {"R": "A", "R2": "B"}, {}),                # no information: nobody moves
    ([1, 3], {"R": "A", "R2": "B"}, {"R": "C"}),       # both seats in zone 1; R2 is already there
    ([3, 1], {"R": "A", "R2": "B"}, {"R2": "A"}),      # both seats in zone 0: B -> A
    ([1, 1], {"R": "A", "R2": "B"}, {}),               # one seat each: both already in place
    ([1, 1], {"R": "B", "R2": "A"}, {}),
    ([1, 1], {"R": "A", "R3": "C"}, {"R3": "A"}),      # services apart: R3 alone gets zone 0 (tie)
    ([1, 1], {"R": "M", "R2": "C"}, {}),               # in its zone, not at the medoid: stays
])
def test_zone_rule_by_hand(forecast, idle, expected):
    world = toy_world(COSTS)
    rule = ZoneRule(rule_city(world), ZONES, travel_table(world, world.graph.nodes), lambda now, inc: forecast)
    assert rule.destinations(300, idle, []) == expected


def test_responders_in_their_own_zone_are_not_swapped():
    # R at B (zone 0) is 1 s from zone 1's medoid C; R2 at D (zone 1) is 1 s from A.
    # By travel time to the medoids a swap (2 s) beats staying (200 s), but both are
    # already in a zone that gets a seat: they stay.
    world = toy_world({("B", "A"): 100, ("B", "C"): 1, ("D", "C"): 100, ("D", "A"): 1})
    zones = Zones(("A", "C"), {"A": 0, "B": 0, "C": 1, "D": 1}, 0.0)
    rule = ZoneRule(rule_city(world), zones, travel_table(world, world.graph.nodes), lambda now, inc: [1, 1])
    assert rule.destinations(300, {"R": "B", "R2": "D"}, []) == {}


# --------------------------------------------------------------------------- #
# Step 3 on a generated day
# --------------------------------------------------------------------------- #

def step3(scenario, world):
    table = travel_table(world, world.graph.nodes)
    zones = make_zones(table)
    return ZoneRule(scenario.city, zones, table, Persistence(zones))


def test_step3_gives_a_valid_plan(light_day):  # noqa: F811
    s, world = light_day
    result = run_day(s.city, world, Replay(s.incidents), policy=step3(s, world))
    assert len(result.moves) > 20
    report = validate_plan(plan_entries(result.assignments), s, world, move_entries(result.moves))
    assert report.valid, [i.message for i in report.errors][:3]


def test_step3_does_not_look_ahead(light_day):  # noqa: F811
    # The forecast only sees released incidents: cutting the day at T changes nothing
    # that was decided at or before T (tasks, and the part of moves driven by then).
    s, world = light_day
    cut = 14400

    def before(result):
        return ({a for a in result.assignments if a.departure <= cut},
                {(m.responder_id, m.departure, tuple(n for n, t in zip(m.path, m.arrivals) if t <= cut))
                 for m in result.moves if m.departure <= cut})

    full = run_day(s.city, world, Replay(s.incidents), policy=step3(s, world))
    short = run_day(s.city, world, Replay([i for i in s.incidents if i.timestamp <= cut]), policy=step3(s, world))
    assert before(full) == before(short) and len(before(full)[1]) > 10
