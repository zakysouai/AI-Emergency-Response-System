"""The evaluation ladder of Assignment 2 (A2-30, A2-44): numbers per day and paired differences.

Primary number, fixed before any run: critical incidents on time per day, then
high, medium and low (the order of the allocation objective). Side numbers:
unhandled incidents, mean response time, moves and their driving time, overtime.
"Response time" is arrival minus release; "on time" is arrival <= deadline,
with the expected travel times of the world the plan was made in.
"""

from __future__ import annotations

import math
import statistics
from typing import Sequence

from scipy import stats

from emergency.allocation import SimulationResult, overtime
from emergency.data import City, Incident, Priority

PRIORITIES = (Priority.CRITICAL, Priority.HIGH, Priority.MEDIUM, Priority.LOW)


def day_statistics(result: SimulationResult, incidents: Sequence[Incident], city: City) -> dict:
    by_id = {inc.id: inc for inc in incidents}
    row: dict = {"incidents": len(incidents)}
    for p in PRIORITIES:
        name = p.value.lower()
        row[f"{name}_total"] = sum(inc.priority is p for inc in incidents)
        row[f"{name}_on_time"] = sum(by_id[a.incident_id].priority is p and a.arrival <= by_id[a.incident_id].deadline
                                     for a in result.assignments)
    row["unhandled"] = len(result.unhandled)
    responses = [a.arrival - by_id[a.incident_id].timestamp for a in result.assignments]
    row["mean_response"] = statistics.fmean(responses) if responses else math.nan
    row["moves"] = len(result.moves)
    row["move_hours"] = sum(m.arrival - m.departure for m in result.moves) / 3600
    row["overtime_hours"] = sum(overtime(city.shifts[a.responder_id], a.departure, a.finish)
                                for a in result.assignments) / 3600
    return row


def paired(new: Sequence[float], old: Sequence[float], confidence: float = 0.95) -> dict:
    """Mean of the per-day differences new - old, its confidence interval (t), and wins/losses."""
    if len(new) != len(old) or len(new) < 2:
        raise ValueError("paired needs two equally long series of at least 2 days")
    diffs = [a - b for a, b in zip(new, old)]
    mean = statistics.fmean(diffs)
    half = float(stats.t.ppf((1 + confidence) / 2, len(diffs) - 1) * statistics.stdev(diffs) / math.sqrt(len(diffs)))
    return {"mean": mean, "low": mean - half, "high": mean + half,
            "wins": sum(d > 0 for d in diffs), "losses": sum(d < 0 for d in diffs), "days": len(diffs)}
