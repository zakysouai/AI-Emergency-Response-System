"""Tests for montecarlo.py (A2-45): seeds, common random numbers, per-day averaging, output.

The closed loop itself is tested in test_closedloop.py; here run_closed is
replaced where only the bookkeeping around it matters.
"""

import csv

import pytest

import montecarlo
from emergency.allocation import SimulationResult
from emergency.evaluation import sample_worlds
from emergency.learning import Forecaster, Oracle
from emergency.positioning import Persistence, Stay, ZoneRule


@pytest.fixture(scope="module")
def ready():
    montecarlo.setup(montecarlo.ROOT / "models" / "forecaster", None)
    return montecarlo._SETUP


def test_world_seed_depends_on_day_and_world_only():
    seeds = {montecarlo.world_seed(day, k) for day in range(60) for k in range(100)}
    assert len(seeds) == 6000  # no two (day, k) share a world


@pytest.mark.parametrize("step, kind, forecast", [
    ("1", Stay, None), ("3", ZoneRule, Persistence), ("4", ZoneRule, Forecaster), ("5", ZoneRule, Oracle)])
def test_each_step_has_its_policy(ready, step, kind, forecast):
    p = montecarlo.policy(step, ())
    assert type(p) is kind and (forecast is None or type(p._forecast) is forecast)


def test_every_step_drives_in_the_same_sampled_world(ready, monkeypatch):
    seen = []

    def fake(city, world, sample, source, node_limit, policy):
        seen.append((sample, node_limit, type(policy)))
        return SimulationResult((), (), (), ())

    monkeypatch.setattr(montecarlo, "run_closed", fake)
    rows = montecarlo.run_world(("evaluation", 3, 7, ["1", "4", "5"], 50))
    expected = sample_worlds(ready["world"], 1, montecarlo.world_seed(3, 7))[0]
    assert [s for s, _, _ in seen] == [expected] * 3  # common random numbers
    assert [(r["day"], r["world"], r["step"]) for r in rows] == [(3, 7, "1"), (3, 7, "4"), (3, 7, "5")]
    assert {n for _, n, _ in seen} == {50}


def rows(values):
    """values: {(step, day): [critical on time per world]}"""
    return [{"step": s, "day": d, "world": k, "critical_on_time": v}
            for (s, d), vs in values.items() for k, v in enumerate(vs)]


def test_worlds_are_averaged_per_day_before_the_interval():
    data = rows({("4", 0): [10, 14], ("4", 1): [20, 20, 23], ("1", 0): [9, 9], ("1", 1): [18, 21, 21]})
    assert montecarlo.day_means(data, "4", "critical_on_time") == {0: 12, 1: 21}
    assert montecarlo.day_means(data, "1", "critical_on_time") == {0: 9, 1: 20}
    line = [x for x in montecarlo.summary(data, [], {}) if "4 vs 1" in x][0]
    assert line.startswith("   4 vs 1 : +2.00") and "2 better / 0 worse" in line  # differences 3 and 1


def test_main_writes_one_row_per_day_world_and_step(tmp_path, monkeypatch, capsys):
    def fake(city, world, sample, source, node_limit, policy):
        return SimulationResult((), (), ("t=5: blocked road A->B found; planned again",), ())

    monkeypatch.setattr(montecarlo, "run_closed", fake)
    out = tmp_path / "mc.csv"
    assert montecarlo.main(["--days", "2", "--worlds", "3", "--steps", "1,4", "--processes", "1",
                            "--out", str(out)]) == 0
    with out.open() as f:
        data = list(csv.DictReader(f))
    assert len(data) == 2 * 3 * 2 and {r["blocked_found"] for r in data} == {"1"}
    assert {(r["day"], r["world"]) for r in data} == {(str(d), str(k)) for d in range(2) for k in range(3)}
    assert "4 vs 1" in capsys.readouterr().out


def test_expected_world_is_read_from_the_ladder(tmp_path):
    path = tmp_path / "ladder.csv"
    path.write_text("split,day,step,critical_on_time\nevaluation,0,1,14\nevaluation,1,4,17\n")
    assert montecarlo.expected_world(path) == {"1": {0: 14.0}, "4": {1: 17.0}}
    assert montecarlo.expected_world(tmp_path / "none.csv") == {}


@pytest.mark.parametrize("args", [["--days", "0"], ["--worlds", "0"], ["--processes", "0"]])
def test_bad_sizes_are_usage_errors(args):
    with pytest.raises(SystemExit) as exc:
        montecarlo.main(args)
    assert exc.value.code == 2
