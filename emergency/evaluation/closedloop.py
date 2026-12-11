"""One day in closed loop with a true world (A2-45): the Monte Carlo of Assignment 2.

The same loop as `run_day` (allocation/simulation.py, revise on), but the
responders really drive in a sampled world (truth.py) while the planner keeps
planning with expected times. The planner replans when incidents are released
(as in run_day), and also when a responder finds a blocked road or cannot reach
its incident any more. Its picture of the responders comes from `Unit.belief`
(gps at nodes) instead of from its own plan.

With `expected_sample(world)` the truth is what the planner believes and the
result is exactly run_day's (tested): the two loops only differ where the world
differs. run_day itself, used for the frozen evaluation, is not changed.
The day runs on after `end` until every responder has finished (no releases
and no idle policy then), at most `overrun` seconds.
"""

from __future__ import annotations

from emergency.allocation import ResponderState, SimulationResult, check_assumptions, schedule_chain, solve_event
from emergency.allocation.moves import start_move
from emergency.allocation.simulation import DAY_END, _duty_end
from emergency.allocation.duty import earliest_departure
from emergency.data import City, Incident, ReleaseSource
from emergency.world import WorldModel

from .montecarlo import SampledWorld
from .truth import Truth, Unit


def run_closed(city: City, world: WorldModel, sample: SampledWorld, source: ReleaseSource,
               node_limit: int = 100_000, end: float = DAY_END, policy=None, decide_every: int = 300,
               overrun: float = 6 * 3600) -> SimulationResult:
    truth = Truth(world, sample)
    responders = city.responders
    units = {r.id: Unit(r, city.shifts[r.id]) for r in responders}
    agenda: dict[str, list] = {r.id: [] for r in responders}  # planned tasks not started yet
    known: dict[str, Incident] = {}
    work: dict[str, float] = {}
    waiting: list[Incident] = []
    warnings = check_assumptions(city, truth.table)

    def busy() -> bool:
        return any(agenda[u.id] or u.leg is not None or u.next_move is not None for u in units.values())

    now = 0
    while now <= end or busy():
        if now > end + overrun:
            warnings.append(f"stopped at t={now:g}: responders still busy after the overrun")
            break
        failed = []
        for unit in units.values():
            unit.step(now, truth, agenda[unit.id], work)
            failed += [known[iid] for iid in unit.failed]
            unit.failed.clear()
        released = source.release_until(now) if now <= end else []
        if released or failed or truth.changed:
            truth.changed = False
            known.update((inc.id, inc) for inc in released)
            work.update((inc.id, inc.time_required) for inc in released)
            to_plan = waiting + failed + list(released)
            states = {}
            for r in responders:
                to_plan += [known[a.incident_id] for a in agenda[r.id]]  # revise: not started yet
                agenda[r.id] = []
                location, free = units[r.id].belief(now, truth)
                states[r.id] = ResponderState(free, location, city.shifts[r.id], r.start_location)
            solution = solve_event(now, to_plan, responders, states, truth.table, node_limit)
            for rid, chain in solution.chains.items():
                agenda[rid] += schedule_chain(rid, states[rid], chain, now, truth.table)
                units[rid].interrupt(now)
            waiting = sorted(solution.unhandled, key=lambda inc: (inc.timestamp, inc.id))
            if not solution.complete:
                warnings.append(f"t={now:g}: node limit {node_limit} reached; "
                                f"using the best plan found so far")

        if policy is not None and now != 0 and now % decide_every == 0 and now <= end:
            _reposition(now, city, units, agenda, truth, policy, known)
        now += 1

    warnings += [f"t={t:g}: blocked road {a}->{b} found; planned again" for t, (a, b) in truth.found]
    assignments = sorted((a for u in units.values() for a in u.tasks), key=lambda a: (a.departure, a.responder_id))
    moves = sorted((m for u in units.values() for m in u.moves), key=lambda m: (m.departure, m.responder_id))
    return SimulationResult(tuple(assignments), tuple(waiting), tuple(warnings), tuple(moves))


def _reposition(now, city, units, agenda, truth, policy, known) -> None:
    """The idle policy, as in run_day: only responders on duty with no task left."""
    idle: dict[str, tuple[str, float]] = {}
    for r in city.responders:
        unit = units[r.id]
        working = unit.tasks and unit.tasks[-1].finish > now
        if agenda[r.id] or working or (unit.leg is not None and unit.leg.work is not None):
            continue
        start = earliest_departure(city.shifts[r.id], r.start_location, *unit.belief(now, truth), now)
        if start is not None and start[0] < _duty_end(city.shifts[r.id], now):
            idle[r.id] = (start[1], start[0])
    targets = policy.destinations(now, {rid: node for rid, (node, _) in idle.items()}, list(known.values()))
    for rid, target in targets.items():
        node, leave = idle[rid]
        unit = units[rid]
        if unit.heading() == target:
            continue  # already on its way there
        new = start_move(rid, node, target, leave, truth.table)
        if new is not None and new.arrival >= _duty_end(city.shifts[rid], leave):
            continue  # would only arrive after its duty ends: stay (A2-43)
        unit.interrupt(now)
        if new is not None:
            unit.next_move = new
