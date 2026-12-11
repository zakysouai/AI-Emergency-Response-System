"""The forecaster: an MLP (or the linear model) on the 31 inputs (A2-42).

MLP: scikit-learn's MLPRegressor with one hidden ReLU layer, a linear output
per zone and the squared error, trained with minibatch gradient descent
(solver "sgd", batches of 64, constant learning rate, scikit-learn's default
momentum 0.9) and an L2 penalty `alpha`.

Early stopping is our own, on whole validation days: after every epoch (one
pass over the training examples) the validation error is measured, and the
weights of the best epoch are kept. scikit-learn's built-in early stopping is
not used: it holds back a random 10% of the examples, so examples of the same
day would end up on both sides (A2-41).

Inputs are standardized with the mean and standard deviation of the training
days only. Negative forecasts are set to 0 when they are used.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

import joblib
import numpy as np
from sklearn.linear_model import LinearRegression
from sklearn.neural_network import MLPRegressor
from sklearn.preprocessing import StandardScaler

from emergency.data import Incident
from emergency.positioning import Zones

from .dataset import DaySet
from .features import features


def mse(prediction: np.ndarray, target: np.ndarray) -> float:
    return float(((np.clip(prediction, 0, None) - target) ** 2).mean())


@dataclass
class Forecaster:
    """Inputs -> scaler -> model -> clip at 0. Callable as the forecast of the zone rule."""
    zones: Zones
    scaler: StandardScaler
    model: object
    config: dict = field(default_factory=dict)

    def predict(self, inputs: np.ndarray) -> np.ndarray:
        return np.clip(self.model.predict(self.scaler.transform(inputs)), 0, None)

    def __call__(self, now: float, released: Sequence[Incident]) -> list[float]:
        return [float(v) for v in self.predict(np.array([features(now, released, self.zones)]))[0]]

    def error(self, days: DaySet) -> float:
        x, y = days.flat()
        return mse(self.predict(x), y)

    def save(self, path: Path) -> None:
        """path.joblib: scaler + model; path.json: zones and settings (readable)."""
        joblib.dump({"scaler": self.scaler, "model": self.model}, path.with_suffix(".joblib"))
        info = {"medoids": list(self.zones.medoids), **self.config}
        path.with_suffix(".json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: Path, zones: Zones) -> "Forecaster":
        info = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
        if tuple(info.pop("medoids")) != zones.medoids:
            raise ValueError(f"{path}: the model was trained with other zones")
        parts = joblib.load(path.with_suffix(".joblib"))
        return cls(zones, parts["scaler"], parts["model"], info)


def fit_linear(train: DaySet, zones: Zones) -> Forecaster:
    x, y = train.flat()
    scaler = StandardScaler().fit(x)
    model = LinearRegression().fit(scaler.transform(x), y)
    return Forecaster(zones, scaler, model, {"model": "linear"})


def fit_mlp(train: DaySet, validation: DaySet, zones: Zones, hidden: int, learning_rate: float,
            alpha: float = 0.0, seed: int = 0, max_epochs: int = 300, patience: int = 20
            ) -> tuple[Forecaster, list[tuple[float, float]]]:
    """Returns the forecaster of the best epoch and (training, validation) error per epoch."""
    x, y = train.flat()
    xv, yv = validation.flat()
    scaler = StandardScaler().fit(x)
    xs, xvs = scaler.transform(x), scaler.transform(xv)
    model = MLPRegressor(hidden_layer_sizes=(hidden,), activation="relu", solver="sgd", batch_size=64,
                         learning_rate="constant", learning_rate_init=learning_rate, alpha=alpha,
                         shuffle=True, random_state=seed)
    history: list[tuple[float, float]] = []
    best, best_error, best_epoch = None, np.inf, 0
    for epoch in range(1, max_epochs + 1):
        try:
            model.partial_fit(xs, y)
        except ValueError:  # scikit-learn refuses weights that are no longer finite
            break  # diverged: keep the best epoch so far
        val_error = mse(model.predict(xvs), yv)
        history.append((mse(model.predict(xs), y), val_error))
        if not np.isfinite(val_error):
            break  # diverged: keep the best so far
        if val_error < best_error:
            best, best_error, best_epoch = copy.deepcopy(model), val_error, epoch
        elif epoch - best_epoch >= patience:
            break
    if best is None:
        raise ValueError(f"training diverged in the first epoch (learning rate {learning_rate})")
    config = {"model": "mlp", "hidden": hidden, "learning_rate": learning_rate, "alpha": alpha,
              "seed": seed, "best_epoch": best_epoch, "epochs_run": len(history),
              "validation_mse": best_error, "training_days": list(train.days),
              "validation_days": list(validation.days)}
    return Forecaster(zones, scaler, best, config), history
