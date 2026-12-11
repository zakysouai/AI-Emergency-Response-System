"""The true world of the closed-loop Monte Carlo (A2-45): where responders really are.

The planner believes the world model's expected travel times. Here every
responder (a `Unit`) really drives in one sampled world (`sample_worlds`, as in
Assignment 1): a road takes its sampled time, and a blocked road is only found
out at its start.

What the planner learns (A2-45):
  - where a responder really is each time it reaches a node or finishes work (gps);
  - every blocked road a responder runs into, shared by all: `Truth.table` is
    then rebuilt without the known blocked roads and the planner plans again.
It never sees the true time of a road that has not been driven yet.

Starting a planned task or move follows the duty rules (A2-10, A2-11): leave at
max(planned departure, really free), only while on duty, and a new shift starts
at the station. A responder that cannot reach its incident any more gives it
back to the planner (`failed`).

Times at the nodes of a leg are `start + (sum of the road times so far)`, the
same sums as the search makes, so with `expected_sample` (truth = what the
planner believes) every arrival is exactly the planned one (tested).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from emergency.allocation import Assignment, earliest_departure
from emergency.allocation.moves import Move
from emergency.data import Edge, Responder, Shifts
from emergency.search import travel_table
from emergency.world import WorldModel

from .montecarlo import SampledWorld, _KnownWorld


def expected_sample(world: WorldModel) -> SampledWorld:
    """The world the planner believes in: expected times, unusable roads blocked."""
    time = {(a, b): cost for a in world.graph.nodes for b, cost in world.neighbors(a)}
    return SampledWorld(frozenset(set(world.graph.roads) - set(time)), time)


def _expected(truth: "Truth", a: str, b: str) -> float:
    return dict(truth.world.neighbors(a))[b]


class Truth:
    """One sampled world plus the blocked roads found so far (shared by every responder)."""

    def __init__(self, world: WorldModel, sample: SampledWorld):
        self.world, self.sample = world, sample
        self.known: set[Edge] = set()
        self.table = travel_table(world, world.graph.nodes)  # what the planner believes now
        self.changed = False  # a blocked road was found since the planner last looked
        self.found: list[tuple[float, Edge]] = []  # (when, road), in the order found

    def discover(self, edge: Edge, when: float) -> None:
        self.known.add(edge)
        self.found.append((when, edge))
        self.table = travel_table(_KnownWorld(self.world, self.known), self.world.graph.nodes)
        self.changed = True

    def route(self, origin: str, goal: str) -> list[str] | None:
        path = self.table[origin].path_to(goal)
        return None if path is None else list(path)


@dataclass
class Leg:
    """A task or move being driven."""
    item: Assignment | Move  # as planned
    goal: str
    route: list[str]  # route[0] = the node reached last
    start: float  # the real departure
    work: float | None  # time on scene; None for a move
    nodes: list[str] = field(default_factory=list)  # driven so far
    times: list[float] = field(default_factory=list)  # real time at each of them
    cum: float = 0.0  # real driving time so far
    expected: float = 0.0  # expected driving time of the same roads
    next_time: float = math.inf  # real arrival at route[1]
    stop: bool = False  # a move that was interrupted: stop at the next node
    detour: bool = False  # left the planned path


class Unit:
    """One responder in the true world."""

    def __init__(self, responder: Responder, shifts: Shifts):
        self.id, self.station, self.shifts = responder.id, responder.start_location, shifts
        self.node, self.free = responder.start_location, responder.available_from
        self.leg: Leg | None = None
        self.next_move: Move | None = None  # chosen by the idle policy, not started yet
        self.tasks: list[Assignment] = []  # as really driven
        self.moves: list[Move] = []
        self.failed: list[str] = []  # incidents it could not reach (the loop takes them)

    # -- what the planner knows ---------------------------------------------------- #

    def belief(self, now: float, truth: Truth) -> tuple[str, float]:
        """(location, free from) as the planner sees it: like `where` in run_day."""
        leg = self.leg
        if leg is None:
            if self.next_move is not None:
                return self.next_move.path[0], self.next_move.departure
            return self.node, self.free
        here, at = leg.route[0], leg.times[-1]
        if leg.work is None:  # a move: where it can be stopped (moves.position)
            if at >= now:
                return here, at
            if leg.detour:
                return leg.route[1], at + _expected(truth, here, leg.route[1])
            planned, k = leg.item.arrivals, leg.item.path.index(here)
            return leg.route[1], planned[k + 1] + (at - planned[k])
        if leg.detour:
            arrival = at + truth.table[here].time_to(leg.goal)
        else:  # the plan, shifted by the delay so far (exactly the plan when there is none)
            arrival = leg.item.arrival + (at - (leg.item.departure + leg.expected))
        return leg.goal, max(arrival, now) + leg.work

    def heading(self) -> str | None:
        """Where a move is taking it (under way or waiting to start); None without a move."""
        if self.next_move is not None:
            return self.next_move.path[-1]
        leg = self.leg
        if leg is not None and leg.work is None:
            return leg.route[1] if leg.stop else leg.goal
        return None

    # -- the loop drives the unit ---------------------------------------------------- #

    def step(self, now: float, truth: Truth, agenda: list[Assignment], work: dict[str, float]) -> None:
        """Everything that really happens up to `now`: drive, arrive, start the next task or move."""
        while True:
            self._advance(now, truth)
            if self.leg is not None:
                return
            if agenda:
                started = self._start(agenda[0], agenda[0].path, now, truth, work[agenda[0].incident_id])
                if started is None:
                    return  # not yet
                agenda.pop(0)
            elif self.next_move is not None:
                move = self.next_move
                if self._start(move, move.path, now, truth, None) is None:
                    return
                self.next_move = None
            else:
                return

    def interrupt(self, now: float) -> None:
        """A new task or waiting place: drop the next move, stop the current one at the next node."""
        self.next_move = None
        if self.leg is not None and self.leg.work is None:
            if self.leg.times[-1] >= now:
                self._finish()
            else:
                self.leg.stop = True

    # -- internals ------------------------------------------------------------------- #

    def _start(self, item, path, now, truth, work) -> bool | None:
        """True: started; False: can never start (no shift left); None: not yet."""
        # Free before a shift starts -> it starts at the station; never before the planned departure.
        start = earliest_departure(self.shifts, self.station, self.node, self.free, item.departure)
        if start is None:
            if work is not None:
                self.failed.append(item.incident_id)
            return False
        if start[0] > now:
            return None
        self.node = start[1]  # a new shift starts at the station (A2-11)
        route = list(path) if path[0] == self.node else truth.route(self.node, path[-1])
        if route is None:
            if work is not None:
                self.failed.append(item.incident_id)
            return False
        self.leg = Leg(item, path[-1], route, start[0], work, [self.node], [start[0]],
                       detour=route != list(path))
        self._next_road(truth)
        return True

    def _advance(self, now: float, truth: Truth) -> None:
        while self.leg is not None and self.leg.next_time <= now:
            leg = self.leg
            edge = (leg.route[0], leg.route[1])
            leg.cum += truth.sample.time[edge]
            leg.expected += _expected(truth, *edge)
            leg.route = leg.route[1:]
            leg.nodes.append(leg.route[0])
            leg.times.append(leg.start + leg.cum)
            self._next_road(truth)

    def _next_road(self, truth: Truth) -> None:
        """At route[0]: arrive, or look at the next road (detour if it is blocked)."""
        leg = self.leg
        while True:
            here = leg.route[0]
            if here == leg.goal or leg.stop:
                return self._finish()
            edge = (here, leg.route[1])
            if edge not in truth.sample.blocked:
                leg.next_time = leg.start + (leg.cum + truth.sample.time[edge])
                return
            truth.discover(edge, leg.times[-1])
            leg.detour = True
            route = truth.route(here, leg.goal)
            if route is None:
                return self._finish(failed=True)
            leg.route = route

    def _finish(self, failed: bool = False) -> None:
        leg, self.leg = self.leg, None
        self.node, at = leg.route[0], leg.times[-1]
        self.free = at
        if leg.work is None:
            if len(leg.nodes) > 1:
                self.moves.append(Move(self.id, tuple(leg.nodes), leg.start, tuple(leg.times)))
        elif failed:
            self.failed.append(leg.item.incident_id)
        else:
            self.free = at + leg.work
            self.tasks.append(Assignment(self.id, leg.item.incident_id, tuple(leg.nodes),
                                         leg.start, at, self.free))
