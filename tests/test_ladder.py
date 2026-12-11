"""Tests for the ladder: hour table, oracle, statistics per day, paired comparison (A2-44)."""

import dataclasses
import math

import numpy as np
import pytest

import ladder
from emergency.allocation import SimulationResult
from emergency.allocation.csp import Assignment
from emergency.allocation.moves import Move
from emergency.data import Priority
from emergency.evaluation.ladder import day_statistics, paired
from emergency.learning import DaySet, HourTable, Oracle
from tests.test_rule import ZONES
from tests.test_simulation_a2 import incident, toy_city
from tests.helpers import toy_world


# --------------------------------------------------------------------------- #
# Forecasts of steps 3b and 5
# --------------------------------------------------------------------------- #

def test_hour_table_is_the_mean_per_hour_of_the_training_days():
    x = np.zeros((2, 144, 31))
    y = np.zeros((2, 144, 6))
    for t in range(144):
        x[:, t, 18 + t // 12] = 1  # 12 examples per hour
    y[0, :12] = 1.0   # hour 0: 1 on day 0, 3 on day 1 -> mean 2
    y[1, :12] = 3.0
    y[:, 12:24, 5] = 7.0
    table = HourTable.fit(DaySet("t", (0, 1), x, y))
    assert table(0, []) == [2.0] * 6
    assert table(3599, []) == [2.0] * 6
    assert table(3600, []) == [0, 0, 0, 0, 0, 7.0]
    assert table(43200, []) == table(42000, [])  # the last hour


def test_oracle_sees_the_true_next_half_hour_even_unreleased():
    day = [incident("a", 1000, "A"), incident("b", 2800, "B"), incident("c", 2801, "C")]
    assert Oracle(day, ZONES)(1000, released=[]) == [0, 1]


# --------------------------------------------------------------------------- #
# Statistics of one day
# --------------------------------------------------------------------------- #

def test_day_statistics_by_hand():
    incidents = [incident("I1", 0), incident("I2", 100), incident("I3", 200)]
    incidents[0] = dataclasses.replace(incidents[0], priority=Priority.CRITICAL)
    result = SimulationResult(
        assignments=(Assignment("R", "I1", ("A", "B"), 0, 50, 60),          # on time, response 50
                     Assignment("R", "I2", ("B", "A"), 60, 1150, 1160)),    # deadline 1100: late
        unhandled=(incidents[2],), warnings=(),
        moves=(Move("R", ("A", "B"), 1200, (1200, 1290)),))
    world = toy_world({("A", "B"): 50})
    row = day_statistics(result, incidents, toy_city(world, ((0.0, 1000.0), (5000.0, 6000.0))))
    assert (row["critical_total"], row["critical_on_time"], row["high_total"], row["high_on_time"]) == (1, 1, 2, 0)
    assert row["unhandled"] == 1 and row["incidents"] == 3
    assert row["mean_response"] == (50 + 1050) / 2
    assert row["moves"] == 1 and row["move_hours"] == 90 / 3600
    assert row["overtime_hours"] == 160 / 3600  # I2 finishes at 1160, duty ended at 1000


def test_day_without_assignments():
    row = day_statistics(SimulationResult((), (), ()), [], toy_city(toy_world({("A", "B"): 5})))
    assert math.isnan(row["mean_response"]) and row["moves"] == 0


# --------------------------------------------------------------------------- #
# Paired comparison
# --------------------------------------------------------------------------- #

def test_paired_by_hand():
    # Differences 2, 3, 2, 3: mean 2.5, sd 0.577, t(3) = 3.182 -> half width 0.918.
    p = paired([3, 5, 4, 6], [1, 2, 2, 3])
    assert p["mean"] == 2.5 and p["low"] == pytest.approx(1.5813, abs=1e-4)
    assert p["high"] == pytest.approx(3.4187, abs=1e-4)
    assert (p["wins"], p["losses"], p["days"]) == (4, 0, 4)


def test_paired_counts_ties_as_neither():
    p = paired([1, 2, 3], [1, 3, 1])
    assert (p["wins"], p["losses"]) == (1, 1)


@pytest.mark.parametrize("new, old", [([1], [2]), ([1, 2], [1])])
def test_paired_needs_two_equal_series(new, old):
    with pytest.raises(ValueError):
        paired(new, old)


# --------------------------------------------------------------------------- #
# The command
# --------------------------------------------------------------------------- #

def test_ladder_command_on_two_days(tmp_path, capsys):
    out = tmp_path / "ladder.csv"
    assert ladder.main(["--days", "2", "--steps", "1,3,5", "--node-limit", "50", "--out", str(out)]) == 0
    lines = out.read_text().splitlines()
    assert len(lines) == 1 + 2 * 3 and lines[0].startswith("split,day,step,valid,incidents")
    import csv
    rows = list(csv.DictReader(out.open()))
    assert [r["moves"] for r in rows if r["step"] == "1"] == ["0", "0"]  # step 1 = stay
    assert all(int(r["moves"]) > 0 for r in rows if r["step"] != "1")
    printed = capsys.readouterr().out
    assert "invalid plans: 0" in printed
    comparisons = printed.split("paired")[1]
    assert "3 vs 1" in comparisons and "4 vs" not in comparisons  # only steps that were run
