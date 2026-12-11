"""Inputs and target of the forecaster, at a time t (A2-39, A2-40, A2-41).

One and the same function `features` is used to build the training data and
inside the simulation, and it ignores every incident with a timestamp after t
itself: it cannot look ahead, whatever it is given.

Inputs (31 numbers, with z the 6 zones):
  - per zone, the number of incidents in the windows 0-10, 10-30 and 30-60
    minutes before t: (t-600, t], (t-1800, t-600], (t-3600, t-1800]   (18)
  - the hour of the day as one-hot: hour h = floor(t / 3600), 0..11   (12)
  - the rate so far: incidents up to t per 30 minutes elapsed (0 at t = 0) (1)
Target (6 numbers): per zone, the number of incidents in (t, t + 1800].
An example is made every 300 s, t = 0, 300, ..., 42900: 144 per day, at the
same moments as the repositioning decisions.
"""

from __future__ import annotations

from typing import Sequence

from emergency.data import Incident
from emergency.positioning import Zones

HORIZON = 1800.0
SAMPLE_EVERY = 300
DAY_LENGTH = 43200
HOURS = DAY_LENGTH // 3600
WINDOWS = ((0, 600), (600, 1800), (1800, 3600))  # (from, to) seconds before t: (t - to, t - from]
N_FEATURES = 6 * len(WINDOWS) + HOURS + 1  # for 6 zones
FEATURE_NAMES = tuple([f"zone{z}_{a // 60}-{b // 60}min" for z in range(6) for a, b in WINDOWS]
                      + [f"hour{h}" for h in range(HOURS)] + ["rate_per_30min"])


def features(t: float, released: Sequence[Incident], zones: Zones) -> list[float]:
    k = len(zones.medoids)
    counts = [[0.0] * len(WINDOWS) for _ in range(k)]
    total = 0
    for inc in released:
        if inc.timestamp > t:
            continue  # not released at t: never used
        total += 1
        age = t - inc.timestamp
        for w, (start, end) in enumerate(WINDOWS):
            if start <= age < end:
                counts[zones.zone_of[inc.location]][w] += 1
                break
    hour = [0.0] * HOURS
    hour[min(int(t // 3600), HOURS - 1)] = 1.0
    rate = total / (t / HORIZON) if t > 0 else 0.0
    return [c for zone in counts for c in zone] + hour + [rate]


def target(t: float, incidents: Sequence[Incident], zones: Zones) -> list[float]:
    counts = [0.0] * len(zones.medoids)
    for inc in incidents:
        if t < inc.timestamp <= t + HORIZON:
            counts[zones.zone_of[inc.location]] += 1
    return counts


def day_examples(incidents: Sequence[Incident], zones: Zones) -> tuple[list[list[float]], list[list[float]]]:
    """All examples of one day: (inputs, targets), one row per t = 0, 300, ..., 42900."""
    times = range(0, DAY_LENGTH, SAMPLE_EVERY)
    return [features(t, incidents, zones) for t in times], [target(t, incidents, zones) for t in times]
