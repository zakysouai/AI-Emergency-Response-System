"""Event loop: plan again every time new incidents are released (A2-27, A2-28).

The planner sees only the public city and the incidents a release source has
returned so far (A2-1): every `step` seconds it calls `release_until(t)`, and
whenever something new comes out the CSP is solved at `now = t` for

  - the incidents that were just released,
  - the incidents that could not be planned before (they are tried again at
    every event, A2-28), and
  - with `revise=True`, the tasks that have not departed yet (departure > now).

With `revise=False` earlier tasks stay as they are and new incidents can only
come after a responder's existing tasks.

Every `decide_every` seconds an idle-responder policy (A2-29, A2-30) may send
the responders that are on duty and have no task left to a waiting node. A
move is interrupted by a new task or a new waiting place; the responder then
finishes the road it is on (moves.py). A move only starts on duty and only if
it arrives before that duty ends. Travel times are the world model's
expected times; nothing is random. The travel table covers every node of the
city (A2-7), so it holds nothing about the day's incidents.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from emergency.data import City, Incident, ReleaseSource, Replay, Scenario
from emergency.search import ShortestPaths, travel_table
from emergency.world import WorldModel

from .csp import Assignment, ResponderState, schedule_chain, solve_event
from .duty import earliest_departure
from .moves import Move, cut, position, start_move

DAY_END = 43200  # a generated day lasts 12 h; no incidents are released after it (A2-31)


@dataclass(frozen=True)
class SimulationResult:
    assignments: tuple[Assignment, ...]  # sorted on departure, then responder
    unhandled: tuple[Incident, ...]  # still not planned at the end of the day
    warnings: tuple[str, ...]
    moves: tuple[Move, ...] = ()  # as driven (interrupted moves end at the node where they stopped)


def check_assumptions(city: City, table: dict[str, ShortestPaths]) -> list[str]:
    """Warnings when the city or roster breaks what branch-and-bound relies on (csp.py).

    Only relevant when some responder has a break between two shifts: then an
    inserted task can move its next departure to the station.
    """
    breaks = [nxt[0] - end for shifts in city.shifts.values()
              for (_, end), nxt in zip(shifts, shifts[1:]) if nxt[0] > end]
    if not breaks:
        return []
    warnings = []
    trips = [time for paths in table.values() for time in paths.cost.values()]
    pairs = len(table) ** 2
    if len(trips) < pairs:
        warnings.append(f"{pairs - len(trips)} ordered node pairs are unreachable: "
                        f"branch-and-bound may miss plans around breaks")
    if min(breaks) <= max(trips):
        warnings.append(f"shortest break {min(breaks):g} s is not longer than the longest trip "
                        f"{max(trips):.0f} s: branch-and-bound may miss plans around breaks")
    return warnings


def _duty_end(shifts, t: float) -> float:
    return next((end for start, end in shifts if start <= t < end), t)


def run_day(city: City, world: WorldModel, source: ReleaseSource, revise: bool = False,
            node_limit: int = 100_000, end: float = DAY_END, step: int = 1,
            policy=None, decide_every: int = 300) -> SimulationResult:
    """One day in closed loop with the release source; polls at 0, step, 2·step, ... ≤ end."""
    responders = city.responders
    table = travel_table(world, world.graph.nodes)  # every node: nothing about today's incidents
    warnings = check_assumptions(city, table)
    plans: dict[str, list[Assignment]] = {r.id: [] for r in responders}
    known: dict[str, Incident] = {}
    waiting: list[Incident] = []  # released but not planned yet (A2-28)
    moves: dict[str, Move] = {}  # latest move per responder (possibly finished)
    driven: list[Move] = []  # earlier moves, as far as they were driven

    def where(r, now: float) -> tuple[str, float]:
        """(location, free from) after the kept tasks, or after a move that started later."""
        last = plans[r.id][-1] if plans[r.id] else None
        location, free = (last.path[-1], last.finish) if last else (r.start_location, r.available_from)
        move = moves.get(r.id)
        if move is not None and move.departure >= free:
            location, free = position(move, now)
        return location, free

    def interrupt(rid: str, now: float) -> None:
        move = moves.get(rid)
        if move is not None and move.arrival > now:
            moves[rid] = cut(move, now)

    for now in range(0, math.floor(end) + 1, step):
        released = source.release_until(now)
        if released:
            known.update((inc.id, inc) for inc in released)
            to_plan = waiting + list(released)
            states = {}
            for r in responders:
                if revise:
                    to_plan += [known[a.incident_id] for a in plans[r.id] if a.departure > now]
                    plans[r.id] = [a for a in plans[r.id] if a.departure <= now]
                location, free = where(r, now)
                states[r.id] = ResponderState(free, location, city.shifts[r.id], r.start_location)

            solution = solve_event(now, to_plan, responders, states, table, node_limit)
            for rid, chain in solution.chains.items():
                plans[rid] += schedule_chain(rid, states[rid], chain, now, table)
                interrupt(rid, now)  # it drives to its task from the next node
            waiting = sorted(solution.unhandled, key=lambda inc: (inc.timestamp, inc.id))
            if not solution.complete:
                warnings.append(f"t={now:g}: node limit {node_limit} reached; "
                                f"using the best plan found so far")

        if policy is None or now == 0 or now % decide_every:
            continue
        idle: dict[str, tuple[str, float]] = {}  # id -> (node, when it can leave from there)
        for r in responders:
            if plans[r.id] and plans[r.id][-1].finish > now:
                continue  # still has work
            start = earliest_departure(city.shifts[r.id], r.start_location, *where(r, now), now)
            if start is not None and start[0] < _duty_end(city.shifts[r.id], now):
                idle[r.id] = (start[1], start[0])
        targets = policy.destinations(now, {rid: node for rid, (node, _) in idle.items()}, list(known.values()))
        for rid, target in targets.items():
            node, leave = idle[rid]
            current = moves.get(rid)
            if current is not None and current.arrival > now and current.path[-1] == target:
                continue  # already on its way there
            new = start_move(rid, node, target, leave, table)
            if new is not None and new.arrival >= _duty_end(city.shifts[rid], leave):
                continue  # would only arrive after its duty ends: stay (A2-43)
            interrupt(rid, now)
            if new is not None:
                if rid in moves:
                    driven.append(moves[rid])
                moves[rid] = new

    assignments = sorted((a for plan in plans.values() for a in plan),
                         key=lambda a: (a.departure, a.responder_id))
    all_moves = sorted(driven + list(moves.values()), key=lambda m: (m.departure, m.responder_id))
    return SimulationResult(tuple(assignments), tuple(waiting), tuple(warnings),
                            tuple(m for m in all_moves if len(m.path) > 1))


def simulate(scenario: Scenario, world: WorldModel, revise: bool = False,
             node_limit: int = 100_000) -> SimulationResult:
    """A scenario folder replayed through the same loop, up to its last incident."""
    end = math.ceil(max((inc.timestamp for inc in scenario.incidents), default=0))
    return run_day(scenario.city, world, Replay(scenario.incidents), revise, node_limit, end)
