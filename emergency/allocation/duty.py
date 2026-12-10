"""Duty rules: when may a responder leave for a task (A2-10 .. A2-13).

  A2-10  a responder may only *depart* while on duty; it may finish a task in
         overtime (after its shift ends)
  A2-11  every shift starts at the responder's station: what it does while off
         duty (driving home) is not modelled
  A2-12  being free and being on duty are separate: the A1 state
         (location, free from) plus the public roster decides the departure
  A2-13  the planner may count on shifts that start later (the roster is public)

A shift is [start, end): at `end` the responder is already off duty.
"""

from __future__ import annotations

from emergency.data import Shifts


def on_duty(shifts: Shifts, t: float) -> bool:
    return any(start <= t < end for start, end in shifts)


def earliest_departure(shifts: Shifts, station: str, location: str,
                       free_at: float, now: float) -> tuple[float, str] | None:
    """When and from where the responder can leave for a new task.

    It is at `location` and free from `free_at`; nothing can leave before `now`.
    None: no shift is left in which it could depart.
    """
    t, here = free_at, location
    for start, end in shifts:  # sorted, not overlapping
        if end <= t:
            continue  # this shift is over before the responder is free
        if t < start:
            t, here = start, station  # free while off duty: the next shift starts at the station
        if now < end:
            return max(t, now), here
        t = end  # idle until this shift ends; only a gap before the next one sends it home
    return None


def overtime(shifts: Shifts, departure: float, finish: float) -> float:
    """Time a task runs past the end of the duty in which it departed (A2-10).

    Touching shifts ([a, b) and [b, c)) count as one duty without a break.
    """
    for i, (start, end) in enumerate(shifts):
        if start <= departure < end:
            for next_start, next_end in shifts[i + 1:]:
                if next_start != end:
                    break
                end = next_end
            return max(0.0, finish - end)
    raise ValueError(f"departure at {departure} is not during a shift")
