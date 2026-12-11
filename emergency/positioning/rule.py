"""The shared repositioning rule of steps 3, 4 and 5 (A2-43).

Only the forecast differs between those steps; this rule is the same, so a
difference in the evaluation comes from the forecast alone.

Per service (ambulance, police, fire) separately:
  1 seats: the service's idle responders are divided over the zones in
    proportion to the forecast number of incidents, with D'Hondt (the seat
    method of Belgian elections: every next seat goes to the zone with the
    largest forecast / (seats it already has + 1)).
  2 matching: responders are matched to the seats with the smallest total
    travel time to the zones' waiting nodes, exactly (dynamic programming over
    how many seats of each zone are taken). A responder that is already in the
    zone it gets costs 0 and stays where it is: that keeps moves short.

With a forecast of zero everywhere there is no information: nobody moves.
"""

from __future__ import annotations

import math
from collections import defaultdict
from functools import lru_cache
from typing import Callable, Mapping, Sequence

from emergency.data import City, Incident
from emergency.search import ShortestPaths

from .zones import Zones

Forecast = Callable[[float, Sequence[Incident]], Sequence[float]]  # (now, released) -> per zone


def dhondt(weights: Sequence[float], seats: int) -> list[int]:
    """Seats per party; a tie goes to the party with the lowest index."""
    given = [0] * len(weights)
    for _ in range(seats):
        best = max(range(len(weights)), key=lambda z: (weights[z] / (given[z] + 1), -z))
        given[best] += 1
    return given


def match(costs: Sequence[Sequence[float]], seats: Sequence[int]) -> tuple[float, list[int]]:
    """Minimum total cost to give responder i a zone z, with seats[z] places per zone.

    costs[i][z]; sum(seats) must equal len(costs). Returns (cost, zone per responder).
    """
    if sum(seats) != len(costs):
        raise ValueError(f"{len(costs)} responders but {sum(seats)} seats")

    @lru_cache(maxsize=None)
    def best(i: int, taken: tuple[int, ...]) -> tuple[float, tuple[int, ...]]:
        if i == len(costs):
            return 0.0, ()
        options = []
        for z, free in enumerate(seats):
            if taken[z] < free:
                rest, zones = best(i + 1, taken[:z] + (taken[z] + 1,) + taken[z + 1:])
                options.append((costs[i][z] + rest, (z,) + zones))
        return min(options)

    total, zones = best(0, (0,) * len(seats))
    return total, list(zones)


class ZoneRule:
    """An idle policy (positioning/__init__.py): the shared rule with a given forecast."""

    def __init__(self, city: City, zones: Zones, table: Mapping[str, ShortestPaths], forecast: Forecast):
        self._service = {r.id: r.type for r in city.responders}
        self._zones, self._table, self._forecast = zones, table, forecast

    def _cost(self, node: str, zone: int) -> float:
        if self._zones.zone_of[node] == zone:
            return 0.0
        time = self._table[node].time_to(self._zones.medoids[zone])
        return math.inf if time is None else time

    def destinations(self, now, idle, released):
        forecast = list(self._forecast(now, released))
        if not idle or sum(forecast) <= 0:
            return {}
        by_service = defaultdict(list)
        for rid in sorted(idle):
            by_service[self._service[rid]].append(rid)
        targets = {}
        for rids in by_service.values():
            seats = dhondt(forecast, len(rids))
            _, zones = match([[self._cost(idle[rid], z) for z in range(len(seats))] for rid in rids], seats)
            for rid, zone in zip(rids, zones):
                if self._zones.zone_of[idle[rid]] != zone:
                    targets[rid] = self._zones.medoids[zone]
        return targets


class Persistence:
    """Step 3: the forecast for the next 30 minutes is what happened in the last 30 minutes."""

    def __init__(self, zones: Zones, window: float = 1800.0):
        self._zones, self._window = zones, window

    def __call__(self, now: float, released: Sequence[Incident]) -> list[float]:
        counts = [0.0] * len(self._zones.medoids)
        for inc in released:
            if now - self._window < inc.timestamp <= now:
                counts[self._zones.zone_of[inc.location]] += 1
        return counts
