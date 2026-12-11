"""Tests for the forecaster's inputs, target and days (A2-39, A2-40, A2-41)."""

import numpy as np
import pytest

from emergency.data import Replay, load_city
from emergency.learning import (FEATURE_NAMES, N_FEATURES, day_examples, features, generated_day,
                                load_days, target)
from emergency.learning.dataset import _generator
from emergency.positioning import make_zones
from emergency.search import travel_table
from emergency.world import build_world
from tests.test_rule import ZONES  # toy zones: A, M -> 0; B, C -> 1
from tests.test_simulation_a2 import ROOT, incident

TIMES = range(0, 43200, 300)


@pytest.fixture(scope="module")
def zones():
    city = load_city(ROOT / "generator" / "city")
    world = build_world(city)
    return make_zones(travel_table(world, world.graph.nodes))


@pytest.fixture(scope="module")
def day():
    return generated_day("training", 0)


# --------------------------------------------------------------------------- #
# Inputs and target by hand (toy zones)
# --------------------------------------------------------------------------- #

def test_windows_by_hand():
    t = 7200
    released = [incident("a", t, "A"), incident("b", t - 599, "M"),      # zone 0, 0-10 min
                incident("c", t - 600, "B"), incident("d", t - 1799, "C"),  # zone 1, 10-30 min
                incident("e", t - 1800, "A"), incident("f", t - 3599, "B"),  # 30-60 min, zones 0 and 1
                incident("g", t - 3600, "A"),                                # too old: only in the rate
                incident("h", t + 1, "A")]                                   # not released yet: ignored
    x = features(t, released, ZONES)
    assert x[:6] == [2, 0, 1, 0, 2, 1]
    assert x[6:18] == [0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0]  # 7200 s = hour 2
    assert x[18] == 7 / 4  # 7 incidents in 4 half hours


@pytest.mark.parametrize("t, hour", [(0, 0), (3599, 0), (3600, 1), (42900, 11), (43200, 11)])
def test_hour_one_hot(t, hour):
    x = features(t, [], ZONES)
    assert x[6:18] == [1.0 if h == hour else 0.0 for h in range(12)]


def test_rate_is_zero_at_the_start():
    assert features(0, [incident("a", 0, "A")], ZONES)[-1] == 0


def test_target_window_by_hand():
    incidents = [incident("a", 1000, "A"), incident("b", 1001, "B"), incident("c", 2800, "C"),
                 incident("d", 2801, "A")]
    assert target(1000, incidents, ZONES) == [0, 2]  # (1000, 2800]: b and c


def test_names_match_the_inputs(zones, day):
    assert len(FEATURE_NAMES) == N_FEATURES == len(features(600, day, zones)) == 31


# --------------------------------------------------------------------------- #
# No lookahead, online = offline (A2-41)
# --------------------------------------------------------------------------- #

def test_inputs_never_use_incidents_after_t(zones, day):
    for t in TIMES:
        assert features(t, day, zones) == features(t, [i for i in day if i.timestamp <= t], zones)


def test_simulation_inputs_equal_training_inputs(zones, day):
    # Online, the policy only has what release_until(t) gave so far.
    inputs, _ = day_examples(day, zones)
    source, released = Replay(day), []
    for t, row in zip(TIMES, inputs):
        released += source.release_until(t)
        assert features(t, released, zones) == row


def test_target_is_the_last_30_minutes_seen_30_minutes_later(zones, day):
    inputs, targets = day_examples(day, zones)
    for i in range(len(TIMES) - 6):
        later = inputs[i + 6]  # t + 1800
        assert targets[i] == [later[3 * z] + later[3 * z + 1] for z in range(6)]


# --------------------------------------------------------------------------- #
# Days
# --------------------------------------------------------------------------- #

def test_day_set_shapes(zones):
    days = load_days("validation", [0, 2], zones)
    assert days.days == (0, 2)
    assert days.inputs.shape == (2, 144, 31) and days.targets.shape == (2, 144, 6)
    x, y = days.flat()
    assert x.shape == (288, 31) and np.array_equal(x[144], days.inputs[1, 0])


def test_days_are_reproducible_and_splits_differ(day):
    assert generated_day("training", 0) == day
    assert generated_day("validation", 0) != day


def test_evaluation_days_use_seed_73():
    official = _generator().generate_incidents(73, 1, "evaluation")
    assert [(i.id, i.timestamp) for i in generated_day("evaluation", 1)] == \
           [(row["incident_id"], float(row["timestamp"])) for row in official]
