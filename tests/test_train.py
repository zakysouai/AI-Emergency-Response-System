"""Tests for the training command (A2-42): a small grid on a few days."""

import csv

import pytest

import train
from emergency.learning import Forecaster
from tests.test_learning_data import zones  # noqa: F401 (fixture)


def rows(path):
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    out = tmp_path_factory.mktemp("train")
    splits = []
    real_load = train.load_days

    def recording_load(split, days, zones):
        splits.append((split, list(days)))
        return real_load(split, days, zones)

    patch = pytest.MonkeyPatch()
    patch.setattr(train, "GRID", [{"hidden": 4, "learning_rate": 0.01, "alpha": 0.0},
                                  {"hidden": 8, "learning_rate": 0.01, "alpha": 0.0},
                                  {"hidden": 8, "learning_rate": 0.003, "alpha": 0.001}])
    patch.setattr(train, "SEEDS", range(5))
    patch.setattr(train, "load_days", recording_load)
    try:
        assert train.main(["--training", "4", "--validation", "2", "--max-epochs", "6", "--patience", "3",
                           "--models", str(out / "models"), "--results", str(out / "results")]) == 0
    finally:
        patch.undo()
    return out, splits


def test_the_lowest_validation_error_is_chosen_and_seed_0_is_kept(run, zones):  # noqa: F811
    out, _ = run
    grid = rows(out / "results" / "training_grid.csv")
    best = min(grid, key=lambda r: float(r["validation_mse"]))
    kept = Forecaster.load(out / "models" / "forecaster", zones)
    assert (kept.config["hidden"], kept.config["learning_rate"], kept.config["alpha"]) == \
           (int(best["hidden"]), float(best["learning_rate"]), float(best["alpha"]))
    seeds = rows(out / "results" / "training_seeds.csv")
    assert [int(s["seed"]) for s in seeds] == [0, 1, 2, 3, 4]
    # Another seed does better here (checked), and still seed 0 is the one kept.
    assert min(float(s["validation_mse"]) for s in seeds) < float(seeds[0]["validation_mse"])
    assert kept.config["seed"] == 0
    assert kept.config["validation_mse"] == float(seeds[0]["validation_mse"]) == float(best["validation_mse"])
    assert kept.config["seed_spread"] == [float(s["validation_mse"]) for s in seeds]


def test_curves_and_the_linear_model_are_written(run, zones):  # noqa: F811
    out, _ = run
    kept = Forecaster.load(out / "models" / "forecaster", zones)
    epochs = rows(out / "results" / "training_epochs.csv")
    assert len(epochs) == kept.config["epochs_run"]
    assert min(float(e["validation_mse"]) for e in epochs) == kept.config["validation_mse"]
    assert [int(d["training_days"]) for d in rows(out / "results" / "training_days.csv")] == [1, 2, 4]
    linear = Forecaster.load(out / "models" / "linear", zones)
    assert linear.config["model"] == "linear" and "scikit-learn" in linear.config["versions"]


def test_only_training_and_validation_days_are_used(run):
    _, splits = run
    assert {s for s, _ in splits} == {"training", "validation"}
    assert ("validation", [0, 1]) in splits and ("training", [0, 1, 2, 3]) in splits
