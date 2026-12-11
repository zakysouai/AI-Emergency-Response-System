"""What an idle responder does while it waits for its next task (A2-29, A2-30).

This is the one swappable part of the system that the learning component
influences. A policy only gets public information and the incidents released
so far, and returns a waiting node per idle responder. The evaluation ladder
(A2-30, A2-44) compares policies that differ in one thing at a time:

  1 Stay      stay where the last task ended (the Assignment 1 behaviour)
  2 Station   drive back to the own station
  3, 4, 5     the shared zone rule with a forecast (later build steps)
"""

from __future__ import annotations

from typing import Mapping, Protocol, Sequence

from emergency.data import City, Incident


class IdlePolicy(Protocol):
    def destinations(self, now: float, idle: Mapping[str, str],
                     released: Sequence[Incident]) -> dict[str, str]:
        """idle: responder id -> node it is at (or reaches next). Returns id -> waiting node."""


class Stay:
    """Step 1: never move."""

    def destinations(self, now, idle, released):
        return {}


class Station:
    """Step 2: wait at the own station."""

    def __init__(self, city: City):
        self._station = {r.id: r.start_location for r in city.responders}

    def destinations(self, now, idle, released):
        return {rid: self._station[rid] for rid in idle}
