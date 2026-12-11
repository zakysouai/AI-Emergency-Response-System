"""Zones of the city and their waiting nodes (A2-38).

The generator's districts are not public, so we make our own zones from public
data only: k-medoids on the expected travel time, made symmetric (there and
back, halved). The medoid of a zone is the node with the smallest total travel
time to the other nodes of its zone; it is the zone's waiting node.

k-medoids (alternating): assign every node to its nearest medoid, then replace
each medoid by the best node of its zone, until nothing changes. It only finds
a local optimum, so it is restarted from several random starts (fixed seed) and
the best result (smallest mean time to the own medoid) is kept.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Mapping

from emergency.search import ShortestPaths


@dataclass(frozen=True)
class Zones:
    medoids: tuple[str, ...]  # waiting node of zone z = medoids[z]
    zone_of: Mapping[str, int]
    mean_time: float  # mean symmetric travel time from a node to its own medoid


def make_zones(table: Mapping[str, ShortestPaths], k: int = 6, restarts: int = 50,
               seed: int = 0, max_rounds: int = 100) -> Zones:
    nodes = sorted(table)
    if not 1 <= k <= len(nodes):
        raise ValueError(f"k must be between 1 and the number of nodes ({len(nodes)}), got {k}")

    def time(a: str, b: str) -> float:
        there, back = table[a].time_to(b), table[b].time_to(a)
        return math.inf if there is None or back is None else (there + back) / 2

    dist = {a: {b: time(a, b) for b in nodes} for a in nodes}
    rng = random.Random(seed)
    best: Zones | None = None
    for _ in range(restarts):
        medoids = sorted(rng.sample(nodes, k))
        for _ in range(max_rounds):
            zone_of = {n: min(range(k), key=lambda z: (dist[n][medoids[z]], z)) for n in nodes}
            members = [[n for n in nodes if zone_of[n] == z] for z in range(k)]
            new = [min(m, key=lambda c: (sum(dist[c][x] for x in m), c)) for m in members]
            if new == medoids:
                break
            medoids = new
        mean = sum(dist[n][medoids[zone_of[n]]] for n in nodes) / len(nodes)
        if best is None or mean < best.mean_time:
            best = Zones(tuple(medoids), zone_of, mean)
    return best
