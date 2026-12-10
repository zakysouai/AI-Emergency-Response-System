"""Tests for the duty rules (A2-10 .. A2-13), all checked by hand.

Roster used in most tests: on duty [0, 100) and [300, 400); station S;
the responder is somewhere else, at L, when it becomes free.
"""

import math

import pytest

from emergency.allocation.duty import earliest_departure, on_duty, overtime
from emergency.data import ALWAYS_ON_DUTY

ROSTER = ((0.0, 100.0), (300.0, 400.0))


def depart(free_at, now, shifts=ROSTER):
    return earliest_departure(shifts, "S", "L", free_at, now)


@pytest.mark.parametrize("t, expected", [
    (0, True), (99.9, True), (100, False),   # the end of a shift is exclusive
    (200, False), (300, True), (400, False), (-1, False),
])
def test_on_duty(t, expected):
    assert on_duty(ROSTER, t) is expected


@pytest.mark.parametrize("free_at, now, expected", [
    # On duty: leave from where it is, as soon as it is free and the call is known.
    (50, 60, (60, "L")),
    (60, 50, (60, "L")),
    (99, 99, (99, "L")),
    # Free exactly when the shift ends: already off duty, next shift from the station.
    (100, 100, (300, "S")),
    # Finished in overtime: the next shift starts at the station (A2-11).
    (150, 150, (300, "S")),
    # Free during the shift, but the call comes after it: it went home in between.
    (50, 200, (300, "S")),
    (50, 350, (350, "S")),
    # A task that ran into the next shift: it is still at L, on duty again.
    (350, 320, (350, "L")),
])
def test_earliest_departure(free_at, now, expected):
    assert depart(free_at, now) == expected


@pytest.mark.parametrize("free_at, now", [(400, 0), (450, 450), (50, 400)])
def test_no_shift_left(free_at, now):
    assert depart(free_at, now) is None


def test_before_the_first_shift():
    # Busy at the start of the day (A1 'Busy' responders) and a first shift at 300.
    assert depart(0, 0, shifts=((300.0, 400.0),)) == (300, "S")


def test_never_on_duty():
    assert depart(0, 0, shifts=()) is None


def test_always_on_duty_is_the_assignment_1_rule():
    # Without shifts.csv: leave at max(free, now) from where it is, also very late.
    assert ALWAYS_ON_DUTY == ((0.0, math.inf),)
    assert depart(70, 20, shifts=ALWAYS_ON_DUTY) == (70, "L")
    assert depart(70, 1e9, shifts=ALWAYS_ON_DUTY) == (1e9, "L")


def test_touching_shifts_are_one_long_duty():
    # [0, 100) and [100, 200): never off duty, so it never goes back to the station.
    assert depart(100, 100, shifts=((0.0, 100.0), (100.0, 200.0))) == (100, "L")
    assert depart(50, 150, shifts=((0.0, 100.0), (100.0, 200.0))) == (150, "L")
    # Working on past 100 is not overtime either; only past 200 it is.
    assert overtime(((0.0, 100.0), (100.0, 200.0)), 90, 130) == 0.0
    assert overtime(((0.0, 100.0), (100.0, 200.0), (300.0, 400.0)), 90, 230) == 30.0


@pytest.mark.parametrize("departure, finish, expected", [
    (50, 90, 0.0),     # done inside the shift
    (50, 100, 0.0),    # done exactly at the end
    (90, 130, 30.0),   # departed on duty, 30 s of overtime
    (350, 450, 50.0),  # the second shift ends at 400
])
def test_overtime(departure, finish, expected):
    assert overtime(ROSTER, departure, finish) == expected


@pytest.mark.parametrize("departure", [100, 200, 400])
def test_overtime_of_a_departure_off_duty_is_an_error(departure):
    with pytest.raises(ValueError, match="not during a shift"):
        overtime(ROSTER, departure, departure + 10)
