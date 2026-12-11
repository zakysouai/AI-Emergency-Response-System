"""Tests for training and using the forecaster (A2-42). Synthetic data: never the trained MLP (A2-37)."""

import numpy as np
import pytest

from emergency.learning import DaySet, Forecaster, features, fit_linear, fit_mlp, mse
from tests.test_learning_data import zones  # noqa: F401 (fixture)
from tests.test_simulation_a2 import gen, incident, light_day  # noqa: F401 (fixtures)


def synthetic(days, seed):
    """Targets are a nonlinear function of the inputs, plus noise."""
    rng = np.random.default_rng(seed)
    x = rng.normal(size=(days, 144, 31))
    y = np.maximum(x[..., :6] * 2 + x[..., 6:12] ** 2, 0) + rng.normal(scale=0.3, size=(days, 144, 6))
    return DaySet("synthetic", tuple(range(days)), x, y)


TRAIN, VAL = synthetic(6, 1), synthetic(3, 2)


def test_mse_sets_negative_forecasts_to_zero():
    assert mse(np.array([[-2.0, 3.0]]), np.array([[0.0, 1.0]])) == 2.0


def test_negative_forecasts_become_zero(zones):  # noqa: F811
    from sklearn.preprocessing import StandardScaler

    class Negative:
        def predict(self, x):
            return np.tile([-1.0, 2.0, 0.0, -0.5, 3.0, 1.0], (len(x), 1))

    forecaster = Forecaster(zones, StandardScaler().fit(TRAIN.flat()[0]), Negative())
    assert forecaster(3000, []) == [0.0, 2.0, 0.0, 0.0, 3.0, 1.0]


def test_the_best_epoch_is_returned(zones):  # noqa: F811
    forecaster, history = fit_mlp(TRAIN, VAL, zones, hidden=16, learning_rate=0.01, max_epochs=60, patience=5)
    val = [v for _, v in history]
    best = forecaster.config["best_epoch"]
    assert val[best - 1] == min(val) == forecaster.config["validation_mse"]
    assert forecaster.error(VAL) == pytest.approx(min(val))
    assert len(history) == min(60, best + 5)  # stops 5 epochs after the best one
    assert val[best - 1] < val[0]  # it learned something


def test_the_scaler_only_sees_training_days(zones):  # noqa: F811
    forecaster, _ = fit_mlp(TRAIN, VAL, zones, hidden=4, learning_rate=0.01, max_epochs=2)
    assert np.allclose(forecaster.scaler.mean_, TRAIN.flat()[0].mean(axis=0))


def test_training_is_reproducible_per_seed(zones):  # noqa: F811
    x = VAL.flat()[0]
    a, _ = fit_mlp(TRAIN, VAL, zones, hidden=8, learning_rate=0.01, max_epochs=5, seed=3)
    b, _ = fit_mlp(TRAIN, VAL, zones, hidden=8, learning_rate=0.01, max_epochs=5, seed=3)
    c, _ = fit_mlp(TRAIN, VAL, zones, hidden=8, learning_rate=0.01, max_epochs=5, seed=4)
    assert np.array_equal(a.predict(x), b.predict(x)) and not np.array_equal(a.predict(x), c.predict(x))


@pytest.mark.filterwarnings("ignore::RuntimeWarning")
def test_divergence_in_the_first_epoch_is_an_error(zones):  # noqa: F811
    with pytest.raises(ValueError, match="diverged in the first epoch"):
        fit_mlp(TRAIN, VAL, zones, hidden=8, learning_rate=1e6, max_epochs=3)


@pytest.mark.filterwarnings("ignore::RuntimeWarning")
def test_divergence_later_keeps_the_best_epoch(zones, monkeypatch):  # noqa: F811
    # The third epoch blows up (as scikit-learn reports it): the result is epoch 1 or 2.
    from sklearn.neural_network import MLPRegressor
    real, calls = MLPRegressor.partial_fit, []

    def failing(self, x, y):
        calls.append(1)
        if len(calls) == 3:
            raise ValueError("Solver produced non-finite parameter weights.")
        return real(self, x, y)

    monkeypatch.setattr(MLPRegressor, "partial_fit", failing)
    forecaster, history = fit_mlp(TRAIN, VAL, zones, hidden=8, learning_rate=0.01, max_epochs=10)
    assert len(history) == 2 and forecaster.config["best_epoch"] in (1, 2)


def test_the_mlp_beats_the_linear_model_on_a_nonlinear_target(zones):  # noqa: F811
    mlp, _ = fit_mlp(TRAIN, VAL, zones, hidden=32, learning_rate=0.01, max_epochs=100, patience=10)
    assert mlp.error(VAL) < fit_linear(TRAIN, zones).error(VAL)


def test_forecaster_as_forecast_of_the_rule(zones, tmp_path):  # noqa: F811
    forecaster, _ = fit_mlp(TRAIN, VAL, zones, hidden=8, learning_rate=0.01, max_epochs=3)
    released = [incident(f"I{k}", 100 * k, zones.medoids[k % 6]) for k in range(30)]
    out = forecaster(3000, released)
    assert len(out) == 6 and min(out) >= 0
    assert out == pytest.approx(forecaster.predict(np.array([features(3000, released, zones)]))[0])
    # Saved and loaded: the same forecasts; with other zones: refused.
    forecaster.save(tmp_path / "f")
    loaded = Forecaster.load(tmp_path / "f", zones)
    assert loaded(3000, released) == out and loaded.config == forecaster.config
    other = type(zones)(tuple(reversed(zones.medoids)), zones.zone_of, zones.mean_time)
    with pytest.raises(ValueError, match="other zones"):
        Forecaster.load(tmp_path / "f", other)


def test_step4_with_a_forecaster_gives_a_valid_plan(zones, light_day):  # noqa: F811
    # Any forecaster (here one trained on synthetic data) plugs into the same rule.
    from emergency.allocation import run_day
    from emergency.data import Replay
    from emergency.plan import move_entries, plan_entries, validate_plan
    from emergency.positioning import ZoneRule
    from emergency.search import travel_table
    s, world = light_day
    forecaster, _ = fit_mlp(TRAIN, VAL, zones, hidden=8, learning_rate=0.01, max_epochs=3)
    rule = ZoneRule(s.city, zones, travel_table(world, world.graph.nodes), forecaster)
    result = run_day(s.city, world, Replay(s.incidents), policy=rule)
    assert result.moves
    assert validate_plan(plan_entries(result.assignments), s, world, move_entries(result.moves)).valid
