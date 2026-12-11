"""Training, validation and evaluation days for the forecaster (A2-41).

The incident stream does not react to what our responders do, so the examples
come straight from the generated incidents, without running the simulator.
Days stay whole: a split is an array per day (days x 144 times x columns), so
that early stopping and the evaluation can work on whole days and never mix
examples of one day over two splits.

Seeds follow the assignment package: training and validation days from seed 42,
the frozen evaluation days from seed 73 (generator/README.md).
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from emergency.data import Incident, load_city, parse_incident
from emergency.positioning import Zones

from .features import day_examples

GENERATOR = Path(__file__).resolve().parents[2] / "generator"
SEEDS = {"training": 42, "validation": 42, "evaluation": 73}


def _generator():
    if str(GENERATOR) not in sys.path:
        sys.path.insert(0, str(GENERATOR))
    import incident_generator
    return incident_generator


def generated_day(split: str, day: int, demand_scale: float = 1.0) -> tuple[Incident, ...]:
    """The incidents of one generated day, parsed and checked like a scenario file."""
    graph = load_city(GENERATOR / "city").graph
    warnings: list[str] = []
    rows = _generator().generate_incidents(SEEDS[split], day, split, demand_scale)
    return tuple(parse_incident(row, graph, f"{split} day {day}", warnings) for row in rows)


@dataclass(frozen=True)
class DaySet:
    split: str
    days: tuple[int, ...]
    inputs: np.ndarray   # (days, 144, 31)
    targets: np.ndarray  # (days, 144, 6)

    def flat(self) -> tuple[np.ndarray, np.ndarray]:
        """All examples as rows, for fitting (the day structure is only needed to split)."""
        return self.inputs.reshape(-1, self.inputs.shape[-1]), self.targets.reshape(-1, self.targets.shape[-1])


def load_days(split: str, days: range | list[int], zones: Zones, demand_scale: float = 1.0) -> DaySet:
    inputs, targets = [], []
    for day in days:
        x, y = day_examples(generated_day(split, day, demand_scale), zones)
        inputs.append(x)
        targets.append(y)
    return DaySet(split, tuple(days), np.array(inputs, dtype=float), np.array(targets, dtype=float))
