"""Validation of a plan.json against a scenario (design choices 10 and 11).

The validator reads the plan as written to disk and replays every responder's
timeline on its own, from the paths and road costs; it does not reuse the
planner. It reports every problem it finds, each with a code:

  errors (plan is invalid)
    S1 not a JSON list            S2 not an object with exactly the 4 keys
    S3 wrong type (ids: non-empty strings, path: non-empty list of strings,
       time: finite number >= 0, not a bool)
    R1 unknown responder          R2 unknown incident
    R3 incident assigned twice    R4 responder lacks a required skill (A2-3)
    P1 unknown node               P2 road does not exist
    P3 road is blocked (P(Blocked) > tau)
    P4 path does not end at the incident
    P5 path does not start where the responder is at that time (after a
       break between shifts: at its station, A2-11)
    T1 leaves before the incident is known
    T2 leaves before the responder is available
    T3 leaves before its previous task is finished
    T4 two tasks with the same start time, the first of which takes time
    D1 leaves while off duty (A2-10; finishing in overtime is allowed)
    M1 moves.json: not a list, or an entry that is not {responder_id, path
       (at least 2 nodes), time}           M2 move of an unknown responder
    M3 move does not arrive before the responder's duty ends (A2-43)
    C1 incident left out although a responder with every skill could still have
       done it after its last task, while on duty, on a usable route
  warnings (plan is valid but suspicious)
    W1 deadline missed            W2 incident left out, nobody can handle it
    W3 route slower than the fastest one
    W4 waits for no reason: leaves neither when it becomes free, nor when
       new incidents appear, nor when a shift starts

Moves of idle responders (moves.json, A2-32) are replayed in the same timeline
as the tasks: P1-P3, P5, T3, D1 and W3 apply to them as well, and the next
task or move starts where the move ended.

Times are compared with a tolerance of 1e-6 s. The roster is read directly from
the scenario: the duty rules are checked here without the planner's code.
"""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Callable

from emergency.data import Incident, Scenario, Shifts
from emergency.search import uniform_cost_search
from emergency.world import WorldModel

KEYS = {"responder_id", "incident_id", "path", "time"}
MOVE_KEYS = {"responder_id", "path", "time"}
EPS = 1e-6


@dataclass(frozen=True)
class Issue:
    code: str
    message: str


@dataclass(frozen=True)
class ValidationReport:
    errors: tuple[Issue, ...]
    warnings: tuple[Issue, ...]

    @property
    def valid(self) -> bool:
        return not self.errors

    def codes(self) -> set[str]:
        return {issue.code for issue in self.errors + self.warnings}


def validate_plan_text(text: str, scenario: Scenario, world: WorldModel,
                       moves_text: str | None = None) -> ValidationReport:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return ValidationReport((Issue("S1", f"not valid JSON: {exc}"),), ())
    try:
        moves = [] if moves_text is None else json.loads(moves_text)
    except json.JSONDecodeError as exc:
        return ValidationReport((Issue("M1", f"moves.json is not valid JSON: {exc}"),), ())
    return validate_plan(data, scenario, world, moves)


def _well_typed(entry: dict, min_path: int = 1) -> bool:
    time, path = entry["time"], entry["path"]
    return (isinstance(entry["responder_id"], str) and entry["responder_id"] != ""
            and isinstance(entry.get("incident_id", "-"), str) and entry.get("incident_id", "-") != ""
            and isinstance(path, list) and len(path) >= min_path and all(isinstance(n, str) for n in path)
            and isinstance(time, (int, float)) and not isinstance(time, bool)
            and math.isfinite(time) and time >= 0)


def _duty_blocks(shifts: Shifts) -> list[tuple[float, float]]:
    """The roster with touching shifts ([a, b) and [b, c)) merged: periods without a break."""
    blocks: list[tuple[float, float]] = []
    for start, end in shifts:
        if blocks and blocks[-1][1] == start:
            blocks[-1] = (blocks[-1][0], end)
        else:
            blocks.append((start, end))
    return blocks


def _on_duty(shifts: Shifts, t: float) -> bool:
    return any(start <= t < end for start, end in shifts)


def _break_between(shifts: Shifts, a: float, b: float) -> bool:
    """True if the responder is off duty at some moment in [a, b]."""
    return not any(start <= a and b < end for start, end in _duty_blocks(shifts))


def _route_time(path: list[str], incident: Incident | None, location: str, world: WorldModel,
                where: str, error: Callable, warn: Callable) -> float | None:
    """Checks P1-P5 (P4 only for a task) and W3; returns the expected travel time, or None."""
    if path[0] != location:
        error("P5", f"{where}: path starts at {path[0]}, but the responder is at {location}")
    if incident is not None and path[-1] != incident.location:
        error("P4", f"{where}: path ends at {path[-1]}, but the incident is at {incident.location}")
    unknown = [n for n in path if n not in world.graph.nodes]
    if unknown:
        error("P1", f"{where}: unknown node(s) {unknown}")
        return None
    travel = 0.0
    for a, b in zip(path, path[1:]):
        if not world.graph.has_road(a, b):
            error("P2", f"{where}: there is no road {a}->{b}")
            return None
        if world.cost(a, b) is None:
            error("P3", f"{where}: road {a}->{b} is considered blocked")
            return None
        travel += world.cost(a, b)
    fastest = uniform_cost_search(world, path[0]).time_to(path[-1])
    if travel > fastest + EPS:
        warn("W3", f"{where}: route takes {travel:.1f} s, the fastest takes {fastest:.1f} s")
    return travel


def _move_entries(moves: object, responders: dict, error: Callable) -> list[tuple[int, dict]]:
    """The moves that passed the structure and reference checks (M1, M2)."""
    if not isinstance(moves, list):
        error("M1", "moves.json must contain a JSON list")
        return []
    kept = []
    for index, move in enumerate(moves):
        if not isinstance(move, dict) or set(move) != MOVE_KEYS or not _well_typed(move, min_path=2):
            error("M1", f"move {index}: must be {{responder_id, path (at least 2 nodes), time}}, got {move}")
        elif move["responder_id"] not in responders:
            error("M2", f"move {index}: unknown responder {move['responder_id']!r}")
        else:
            kept.append((index, move))
    return kept


def validate_plan(data: object, scenario: Scenario, world: WorldModel,
                  moves: object = ()) -> ValidationReport:
    errors: list[Issue] = []
    warnings: list[Issue] = []

    def error(code: str, message: str) -> None:
        errors.append(Issue(code, message))

    def warn(code: str, message: str) -> None:
        warnings.append(Issue(code, message))

    if not isinstance(data, list):
        error("S1", "plan.json must contain a JSON list")
        return ValidationReport(tuple(errors), ())

    responders = {r.id: r for r in scenario.responders}
    incidents = {i.id: i for i in scenario.incidents}
    entries = []  # (index, entry) that passed the structure and reference checks
    for index, entry in enumerate(data):
        if not isinstance(entry, dict) or set(entry) != KEYS:
            error("S2", f"entry {index}: must be an object with exactly the keys {sorted(KEYS)}")
        elif not _well_typed(entry):
            error("S3", f"entry {index}: wrong type or value in {entry}")
        else:
            if entry["responder_id"] not in responders:
                error("R1", f"entry {index}: unknown responder {entry['responder_id']!r}")
            if entry["incident_id"] not in incidents:
                error("R2", f"entry {index}: unknown incident {entry['incident_id']!r}")
            if entry["responder_id"] in responders and entry["incident_id"] in incidents:
                entries.append((index, entry))
    for iid, count in Counter(e["incident_id"] for _, e in entries).items():
        if count > 1:
            error("R3", f"incident {iid} is assigned {count} times")

    # Replay each responder's tasks in order of start time.
    event_times = sorted({i.timestamp for i in scenario.incidents})
    shift_starts = {start for shifts in scenario.shifts.values() for start, _ in shifts}
    by_responder = defaultdict(list)
    # When each responder is free after its last task (None: unknown, its route was broken).
    last_free: dict[str, float | None] = {r.id: r.available_from for r in scenario.responders}
    for index, entry in entries:
        by_responder[entry["responder_id"]].append((entry["time"], 0, index, entry))
    for index, move in _move_entries(list(moves) if isinstance(moves, tuple) else moves, responders, error):
        by_responder[move["responder_id"]].append((move["time"], 1, index, move))
    for rid, items in by_responder.items():
        r, shifts = responders[rid], scenario.shifts[rid]
        free, location, previous_start = r.available_from, r.start_location, None
        for time, is_move, index, entry in sorted(items, key=lambda t: t[:3]):
            if is_move:
                where = f"move {index} ({rid})"
                if not _on_duty(shifts, time):
                    error("D1", f"{where}: leaves at {time:g}, but {rid} is off duty then")
                if free is not None and _break_between(shifts, free, time):
                    location = r.start_location
                if free is not None and time < free - EPS:
                    error("T3", f"{where}: leaves at {time:g}, but {rid} is busy until {free:g}")
                travel = _route_time(entry["path"], None, location, world, where, error, warn)
                if travel is not None:
                    free = time + travel
                    duty_end = next((end for start, end in _duty_blocks(shifts) if start <= time < end), None)
                    if duty_end is not None and free > duty_end - EPS:
                        error("M3", f"{where}: arrives at {free:.1f}, not before its duty ends at {duty_end:g}")
                else:
                    free = None
                location, previous_start = entry["path"][-1], -math.inf  # T3 applies to what follows
                continue
            inc = incidents[entry["incident_id"]]
            where = f"entry {index} ({rid} -> {inc.id})"
            missing = sorted(inc.skills - r.capabilities)
            if missing:
                error("R4", f"{where}: {rid} lacks {missing}")
            if not _on_duty(shifts, time):
                error("D1", f"{where}: leaves at {time:g}, but {rid} is off duty then")
            if free is not None and _break_between(shifts, free, time):
                location = r.start_location  # every shift starts at the station (A2-11)
            travel = _route_time(entry["path"], inc, location, world, where, error, warn)
            if time < inc.timestamp - EPS:
                error("T1", f"{where}: leaves at {time:g}, but the incident is only known at {inc.timestamp:g}")
            if time < r.available_from - EPS:
                error("T2", f"{where}: leaves at {time:g}, but {rid} is only available at {r.available_from:g}")
            if previous_start is not None and free is not None and time < free - EPS:
                if abs(time - previous_start) <= EPS:
                    error("T4", f"{where}: starts at the same time as {rid}'s previous task")
                else:
                    error("T3", f"{where}: leaves at {time:g}, but {rid} is busy until {free:g}")
            if free is not None and time > free + EPS and not any(
                    abs(time - t) <= EPS for t in event_times if t >= inc.timestamp - EPS) and not any(
                    abs(time - t) <= EPS for t in shift_starts):
                warn("W4", f"{where}: free at {free:g} but only leaves at {time:g}")
            if travel is None:
                free = None  # arrival unknown: later timing checks of this responder are skipped
            else:
                arrival = time + travel
                if arrival > inc.deadline + EPS:
                    warn("W1", f"{where}: arrives at {arrival:.1f}, deadline {inc.deadline:g}")
                free = arrival + inc.time_required
            location, previous_start = inc.location, time
        last_free[rid] = free

    # Every incident must be handled, unless nobody is able to.
    planned = {e["incident_id"] for _, e in entries}
    for inc in scenario.incidents:
        if inc.id in planned:
            continue
        able = [r.id for r in scenario.responders if inc.skills <= r.capabilities
                and last_free[r.id] is not None
                and any(end > max(last_free[r.id], inc.timestamp) for _, end in scenario.shifts[r.id])
                and uniform_cost_search(world, r.start_location).time_to(inc.location) is not None]
        if able:
            error("C1", f"incident {inc.id} is not handled, although {able} could still do it "
                        f"after their last task")
        else:
            warn("W2", f"incident {inc.id} is not handled: no responder with every skill can still "
                       f"depart on duty and reach it")
    return ValidationReport(tuple(errors), tuple(warnings))
