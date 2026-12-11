"""Event loop: plan again every time new incidents are released (A2-27, A2-28).

The planner sees only the public city and the incidents a release source has
returned so far (A2-1): every `step` seconds it calls `release_until(t)`, and
whenever something new comes out the CSP is solved at `now = t` for

  - the incidents that were just released,
  - the incidents that could not be planned before (they are tried again at
    every event, A2-28), and
  - with `revise=True`, the tasks that have not departed yet (departure > now).

With `revise=False` earlier tasks stay as they are and new incidents can only
come after a responder's existing tasks. Travel times are the world model's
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

DAY_END = 43200  # a generated day lasts 12 h; no incidents are released after it (A2-31)


@dataclass(frozen=True)
class SimulationResult:
    assignments: tuple[Assignment, ...]  # sorted on departure, then responder
    unhandled: tuple[Incident, ...]  # still not planned at the end of the day
    warnings: tuple[str, ...]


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


def run_day(city: City, world: WorldModel, source: ReleaseSource, revise: bool = False,
            node_limit: int = 100_000, end: float = DAY_END, step: int = 1) -> SimulationResult:
    """One day in closed loop with the release source; polls at 0, step, 2·step, ... ≤ end."""
    responders = city.responders
    table = travel_table(world, world.graph.nodes)  # every node: nothing about today's incidents
    warnings = check_assumptions(city, table)
    plans: dict[str, list[Assignment]] = {r.id: [] for r in responders}
    known: dict[str, Incident] = {}
    waiting: list[Incident] = []  # released but not planned yet (A2-28)

    for now in range(0, math.floor(end) + 1, step):
        released = source.release_until(now)
        if not released:
            continue  # nothing new: the plan stays as it is (A2-28)
        known.update((inc.id, inc) for inc in released)
        to_plan = waiting + list(released)
        states = {}
        for r in responders:
            if revise:
                to_plan += [known[a.incident_id] for a in plans[r.id] if a.departure > now]
                plans[r.id] = [a for a in plans[r.id] if a.departure <= now]
            last = plans[r.id][-1] if plans[r.id] else None
            free, location = (last.finish, last.path[-1]) if last else (r.available_from, r.start_location)
            states[r.id] = ResponderState(free, location, city.shifts[r.id], r.start_location)

        solution = solve_event(now, to_plan, responders, states, table, node_limit)
        for rid, chain in solution.chains.items():
            plans[rid] += schedule_chain(rid, states[rid], chain, now, table)
        waiting = sorted(solution.unhandled, key=lambda inc: (inc.timestamp, inc.id))
        if not solution.complete:
            warnings.append(f"t={now:g}: node limit {node_limit} reached; "
                            f"using the best plan found so far")

    assignments = sorted((a for plan in plans.values() for a in plan),
                         key=lambda a: (a.departure, a.responder_id))
    return SimulationResult(tuple(assignments), tuple(waiting), tuple(warnings))


def simulate(scenario: Scenario, world: WorldModel, revise: bool = False,
             node_limit: int = 100_000) -> SimulationResult:
    """A scenario folder replayed through the same loop, up to its last incident."""
    end = math.ceil(max((inc.timestamp for inc in scenario.incidents), default=0))
    return run_day(scenario.city, world, Replay(scenario.incidents), revise, node_limit, end)
