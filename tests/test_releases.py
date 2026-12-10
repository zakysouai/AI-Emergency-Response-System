"""Tests for incident releases (A2-1, A2-2): Replay and FromGenerator.

The official generator in generator/ is only imported here, by the tests, to
check that our replay of a generated incidents.csv releases exactly what the
generator itself releases.
"""

import importlib
import math
import sys
from pathlib import Path

import pytest

from emergency.data import (
    DataError,
    FromGenerator,
    Incident,
    Priority,
    Replay,
    load_city,
    load_scenario,
)

ROOT = Path(__file__).resolve().parent.parent
GENERATOR_DIR = ROOT / "generator"
END_OF_DAY = 43200


@pytest.fixture(scope="module")
def gen():
    """The official incident_generator module (unchanged package in generator/)."""
    sys.path.insert(0, str(GENERATOR_DIR))
    try:
        yield importlib.import_module("incident_generator")
    finally:
        sys.path.remove(str(GENERATOR_DIR))


@pytest.fixture(scope="module")
def day0(gen, tmp_path_factory):
    folder = tmp_path_factory.mktemp("days") / "training0"
    gen.write_scenario(folder, seed=42, day=0, split="training")
    return load_scenario(folder)


def inc(iid, timestamp):
    return Incident(iid, "N1", Priority.HIGH, timestamp + 100, "X", float(timestamp), 10.0)


def ids(incidents):
    return [i.id for i in incidents]


# --------------------------------------------------------------------------- #
# Replay of a generated day == the official generator
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("split, day, step", [("training", 0, 1), ("training", 1, 60), ("validation", 0, 7)])
def test_replay_releases_exactly_what_the_generator_releases(gen, tmp_path, split, day, step):
    folder = tmp_path / f"{split}{day}"
    gen.write_scenario(folder, seed=42, day=day, split=split)
    scenario = load_scenario(folder)
    replay = Replay(scenario.incidents)
    official = FromGenerator(gen.IncidentGenerator(seed=42, day=day, split=split), scenario.graph)
    released = 0
    for t in [*range(0, END_OF_DAY + 1, step), END_OF_DAY + 10**6]:
        ours, theirs = replay.release_until(t), official.release_until(t)
        # Same incidents in the same call (order within one call may differ on equal timestamps).
        assert sorted(ids(ours)) == sorted(ids(theirs)), f"t={t}"
        assert sorted(ours, key=lambda i: i.id) == sorted(theirs, key=lambda i: i.id)
        released += len(ours)
    assert released == len(scenario.incidents) > 300
    assert official.warnings == []


def test_city_files_of_a_generated_day_are_the_supplied_city(gen, day0):
    # A2-1: the city is the same on every day, so it can be loaded once.
    city = load_city(GENERATOR_DIR / "city")
    assert city.shifts == day0.shifts
    assert city.responders == day0.responders
    assert (city.graph.nodes, city.graph.roads) == (day0.graph.nodes, day0.graph.roads)
    assert city.road_evidence == day0.road_evidence
    assert city.warnings == ()
    assert len(city.responders) == 30 and sum(len(s) for s in city.shifts.values()) == 70


def test_generated_day_loads_cleanly(day0):
    assert day0.warnings == ()
    assert any(len(i.skills) > 1 for i in day0.incidents)


# --------------------------------------------------------------------------- #
# The release rule
# --------------------------------------------------------------------------- #

def test_each_incident_once_at_or_after_its_timestamp():
    replay = Replay([inc("B", 10), inc("A", 5), inc("C", 10)])
    assert replay.release_until(0) == []
    assert ids(replay.release_until(4.99)) == []
    assert ids(replay.release_until(5)) == ["A"]          # exactly at the timestamp
    assert ids(replay.release_until(5)) == []             # same time again: nothing new
    assert ids(replay.release_until(30)) == ["B", "C"]    # sorted by (timestamp, id)
    assert replay.release_until(10**9) == []


@pytest.mark.parametrize("bad", [-1, math.nan, math.inf])
def test_time_must_be_finite_and_nonnegative(bad):
    with pytest.raises(ValueError, match="finite, nonnegative and nondecreasing"):
        Replay([inc("A", 5)]).release_until(bad)


def test_time_must_not_go_back():
    replay = Replay([inc("A", 5)])
    replay.release_until(10)
    with pytest.raises(ValueError, match="got 9 after 10.0"):
        replay.release_until(9)


def test_a_cut_day_releases_the_same_up_to_the_cut(day0):
    # What is released before T cannot depend on incidents after T (no lookahead).
    cut = 20000
    full = Replay(day0.incidents)
    known = Replay([i for i in day0.incidents if i.timestamp <= cut])
    for t in range(0, cut + 1, 30):
        assert full.release_until(t) == known.release_until(t)


# --------------------------------------------------------------------------- #
# FromGenerator checks what a generator gives it
# --------------------------------------------------------------------------- #

class FakeGenerator:
    """Returns the given rows per call, without any checks of its own."""

    def __init__(self, *calls):
        self.calls = list(calls)

    def release_until(self, simulation_time):
        return self.calls.pop(0) if self.calls else []


def row(iid="I1", timestamp=0, location="N1", skills="Rescue;First aid"):
    return {"incident_id": iid, "location": location, "priority": "High", "deadline": 500,
            "required_capability": skills, "timestamp": timestamp, "time_required": 60}


def test_generator_rows_become_incidents(day0):
    [incident] = FromGenerator(FakeGenerator([row()]), day0.graph).release_until(0)
    assert incident == Incident("I1", "N1", Priority.HIGH, 500.0, "Rescue;First aid", 0.0, 60.0)
    assert incident.skills == {"Rescue", "First aid"}


def test_generator_releasing_twice_is_an_error(day0):
    source = FromGenerator(FakeGenerator([row()], [row()]), day0.graph)
    source.release_until(0)
    with pytest.raises(DataError, match="'I1' released twice"):
        source.release_until(1)


def test_generator_releasing_the_future_is_an_error(day0):
    with pytest.raises(DataError, match="timestamp 50.0 in the future"):
        FromGenerator(FakeGenerator([row(timestamp=50)]), day0.graph).release_until(10)


def test_generator_row_with_unknown_node_is_an_error(day0):
    with pytest.raises(DataError, match="unknown node 'N999'"):
        FromGenerator(FakeGenerator([row(location="N999")]), day0.graph).release_until(0)


def test_generator_source_also_checks_the_time(day0):
    source = FromGenerator(FakeGenerator(), day0.graph)
    source.release_until(10)
    with pytest.raises(ValueError, match="nondecreasing"):
        source.release_until(5)

