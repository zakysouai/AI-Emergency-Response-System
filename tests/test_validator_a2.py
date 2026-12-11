"""Tests for the validator with multi-skill incidents and shifts (A2-34, T0 part).

Every test writes a small plan by hand for the A1 Scenario1 with a roster set
by the test, and checks that exactly the intended code appears for that entry.
Travel times in Scenario1 (expected world): H1->N4 12.6 s, H1->N1 34.6 s,
N4->H1->N1 47.2 s, N2->H1->N4->N3 124.6 s.
"""

import dataclasses
from pathlib import Path

import pytest

from emergency.data import ALWAYS_ON_DUTY, load_scenario
from emergency.plan import validate_plan
from emergency.world import build_world

SCENARIOS = Path(__file__).resolve().parent.parent / "Scenarios"


@pytest.fixture(scope="module")
def s1():
    return load_scenario(SCENARIOS / "Scenario1")


@pytest.fixture(scope="module")
def world(s1):
    return build_world(s1)


def with_roster(s1, **shifts):
    roster = {r.id: ALWAYS_ON_DUTY for r in s1.responders} | shifts
    return dataclasses.replace(s1, city=dataclasses.replace(s1.city, shifts=roster))


def entry(rid, iid, path, time):
    return {"responder_id": rid, "incident_id": iid, "path": list(path), "time": time}


def codes(report, rid, iid):
    """Codes of the issues about entry rid -> iid."""
    return {i.code for i in report.errors + report.warnings if f"({rid} -> {iid})" in i.message}


def incident_codes(report, iid):
    return {i.code for i in report.errors + report.warnings if f"incident {iid} " in i.message}


# R2 (ambulance at H1) takes I1 (N4, Medical emergency) at 0: arrives 12.6, free at 22.6 at N4.
FIRST = entry("R2", "I1", ["H1", "N4"], 0)


# --------------------------------------------------------------------------- #
# R4: every skill (A2-3)
# --------------------------------------------------------------------------- #

def test_responder_missing_one_of_the_skills(s1, world):
    needs = {"I1": "Medical emergency;Rescue"}
    incidents = tuple(dataclasses.replace(i, required_capability=needs.get(i.id, i.required_capability))
                      for i in s1.incidents)
    report = validate_plan([FIRST], dataclasses.replace(s1, incidents=incidents), world)
    assert codes(report, "R2", "I1") == {"R4"}
    assert any("R2 lacks ['Rescue']" in i.message for i in report.errors)


def test_responder_with_both_skills(s1, world):
    incidents = tuple(dataclasses.replace(i, required_capability="Medical emergency;First aid")
                      if i.id == "I1" else i for i in s1.incidents)
    assert codes(validate_plan([FIRST], dataclasses.replace(s1, incidents=incidents), world), "R2", "I1") == set()


# --------------------------------------------------------------------------- #
# D1: depart only on duty (A2-10)
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("time, off_duty", [(0, False), (29.9, False), (30, True), (50, True), (100, False)])
def test_departure_must_be_on_duty(s1, world, time, off_duty):
    s = with_roster(s1, R2=((0.0, 30.0), (100.0, 1e6)))
    report = validate_plan([entry("R2", "I1", ["H1", "N4"], time)], s, world)
    assert ("D1" in codes(report, "R2", "I1")) is off_duty


def test_finishing_in_overtime_is_allowed(s1, world):
    # Leaves at 20 (on duty), arrives 32.6, works until 42.6: after the end at 30.
    # (Leaving at 20 instead of 0 is only a W4 warning: waiting without reason.)
    s = with_roster(s1, R2=((0.0, 30.0),))
    assert codes(validate_plan([entry("R2", "I1", ["H1", "N4"], 20)], s, world), "R2", "I1") == {"W4"}


# --------------------------------------------------------------------------- #
# P5: after a break the responder starts at its station (A2-11)
# --------------------------------------------------------------------------- #

BREAK = ((0.0, 100.0), (300.0, 1e6))


def second_task(path, time=300):
    return entry("R2", "I6", path, time)  # I6: N1, First aid, known at 50


@pytest.mark.parametrize("roster, start, ok", [
    (BREAK, "H1", True),                                     # went home during the break
    (BREAK, "N4", False),
    (ALWAYS_ON_DUTY, "N4", True),                            # no break: still at I1
    (ALWAYS_ON_DUTY, "H1", False),
    (((0.0, 100.0), (100.0, 1e6)), "N4", True),              # touching shifts: no break
    (((0.0, 100.0), (100.0, 1e6)), "H1", False),
])
def test_where_the_next_task_starts(s1, world, roster, start, ok):
    path = ["H1", "N1"] if start == "H1" else ["N4", "H1", "N1"]
    report = validate_plan([FIRST, second_task(path)], with_roster(s1, R2=roster), world)
    assert ("P5" not in codes(report, "R2", "I6")) is ok


def test_free_after_the_shift_counts_as_a_break(s1, world):
    # Free at 22.6, but the shift ends at 20: off duty, so the next task starts at H1.
    s = with_roster(s1, R2=((0.0, 20.0), (300.0, 1e6)))
    report = validate_plan([FIRST, second_task(["H1", "N1"])], s, world)
    assert codes(report, "R2", "I6") == {"W1"}  # valid, only late: I6's deadline is 140


# --------------------------------------------------------------------------- #
# W4: the start of a shift is a reason to leave
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("time, waits", [(250, False), (260, True)])
def test_leaving_at_the_start_of_a_shift_is_no_waiting(s1, world, time, waits):
    s = with_roster(s1, R2=((0.0, 100.0), (250.0, 1e6)))
    report = validate_plan([FIRST, second_task(["H1", "N1"], time)], s, world)
    assert ("W4" in codes(report, "R2", "I6")) is waits


# --------------------------------------------------------------------------- #
# C1 / W2: could anyone still have done the incident?
# --------------------------------------------------------------------------- #
# I7 (H1, Traffic control, known at 60) can only be done by R3 (police at N2).

def test_left_out_although_the_responder_still_has_time(s1, world):
    assert incident_codes(validate_plan([], with_roster(s1, R3=((0.0, 1000.0),)), world), "I7") == {"C1"}


def test_left_out_because_the_last_shift_is_over(s1, world):
    assert incident_codes(validate_plan([], with_roster(s1, R3=((0.0, 50.0),)), world), "I7") == {"W2"}


def test_left_out_because_the_responder_is_busy_until_its_shift_ends(s1, world):
    # R3 is on duty when I7 appears, but busy with I3 until 144.6, after its shift (end 100).
    plan = [entry("R3", "I3", ["N2", "H1", "N4", "N3"], 0)]
    report = validate_plan(plan, with_roster(s1, R3=((0.0, 100.0),)), world)
    assert incident_codes(report, "I7") == {"W2"}
    # With a longer shift the same plan leaves I7 out without reason.
    assert incident_codes(validate_plan(plan, with_roster(s1, R3=((0.0, 1000.0),)), world), "I7") == {"C1"}
