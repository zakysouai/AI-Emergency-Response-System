"""Moves of idle responders to a waiting place (A2-29, A2-32).

A move follows the fastest route with the world's expected travel times. It
can be interrupted at any moment (a new task, or a new waiting place): the
responder then finishes the road it is on, so from the planner's point of view
it is simply at the next node of the route, at the time it gets there. That
is the same `(location, free from)` state as after a task.
"""

from __future__ import annotations

from dataclasses import dataclass

from emergency.search import ShortestPaths


@dataclass(frozen=True)
class Move:
    responder_id: str
    path: tuple[str, ...]
    departure: float
    arrivals: tuple[float, ...]  # expected time at each node of the path; arrivals[0] = departure

    @property
    def arrival(self) -> float:
        return self.arrivals[-1]


def start_move(responder_id: str, origin: str, destination: str, departure: float,
               table: dict[str, ShortestPaths]) -> Move | None:
    """The fastest route from origin to destination; None if it is unreachable or empty."""
    paths = table[origin]
    path = paths.path_to(destination)
    if path is None or len(path) < 2:
        return None
    return Move(responder_id, tuple(path), departure,
                tuple(departure + paths.time_to(node) for node in path))


def position(move: Move, now: float) -> tuple[str, float]:
    """Where the responder can next be stopped: (node, time it is there), at or after `now`."""
    for node, time in zip(move.path, move.arrivals):
        if time >= now:
            return node, time
    return move.path[-1], move.arrival


def cut(move: Move, now: float) -> Move:
    """The part of the move driven when it is interrupted at `now` (up to the next node)."""
    node, _ = position(move, now)
    end = move.path.index(node) + 1
    return Move(move.responder_id, move.path[:end], move.departure, move.arrivals[:end])
