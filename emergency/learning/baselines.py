"""Forecasts to compare the MLP with in the ladder (A2-44); same interface as Forecaster.

  HourTable (step 3b): the mean number per zone in the next 30 minutes at that
      hour of the day, over the training days. Uses no released incidents.
  Oracle (step 5): the true number of incidents in (now, now + 1800]. It sees
      the future, so it is a yardstick only: what a perfect forecast would give
      with the same rule. Never part of the system.
"""

from __future__ import annotations

from typing import Sequence

import numpy as np

from emergency.data import Incident
from emergency.positioning import Zones

from .dataset import DaySet
from .features import HOURS, target


class HourTable:
    def __init__(self, table: np.ndarray):
        self.table = table  # (12 hours, zones)

    @classmethod
    def fit(cls, train: DaySet) -> "HourTable":
        x, y = train.flat()
        hours = x[:, 18:18 + HOURS].argmax(axis=1)
        return cls(np.stack([y[hours == h].mean(axis=0) for h in range(HOURS)]))

    def __call__(self, now: float, released: Sequence[Incident]) -> list[float]:
        return [float(v) for v in self.table[min(int(now // 3600), HOURS - 1)]]


class Oracle:
    def __init__(self, incidents: Sequence[Incident], zones: Zones):
        self._incidents, self._zones = tuple(incidents), zones

    def __call__(self, now: float, released: Sequence[Incident]) -> list[float]:
        return target(now, self._incidents, self._zones)
