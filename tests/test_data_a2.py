"""Tests for the Assignment 2 data changes: City, multi-skill incidents, shifts.

Built on a copy of the A1 Scenario1 (4 responders R1..R4) with a shifts.csv
written by each test, so every case is small and checked by hand.
"""

import dataclasses
import math
import shutil
from pathlib import Path

import pytest

from emergency.data import ALWAYS_ON_DUTY, DataError, load_city, load_scenario

SCENARIOS = Path(__file__).resolve().parent.parent / "Scenarios"
HEADER = "responder_id,shift_start,shift_end\n"


@pytest.fixture
def folder(tmp_path):
    """A writable copy of Scenario1 (no shifts.csv yet)."""
    target = tmp_path / "Scenario1"
    shutil.copytree(SCENARIOS / "Scenario1", target)
    return target


def write_shifts(folder: Path, *rows: str) -> None:
    (folder / "shifts.csv").write_text(HEADER + "".join(row + "\n" for row in rows))


ALL_ON_DUTY = ("R1,0,100", "R2,0,100", "R3,0,100", "R4,0,100")


def replace_in(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text, f"{old!r} not found in {path.name}"
    path.write_text(text.replace(old, new, 1))


# --------------------------------------------------------------------------- #
# City and Scenario (A2-1)
# --------------------------------------------------------------------------- #

def test_scenario_is_city_plus_incidents(folder):
    s, city = load_scenario(folder), load_city(folder)
    # Graph has no __eq__: compare its contents, and every other field directly.
    assert (s.city.graph.nodes, s.city.graph.roads) == (city.graph.nodes, city.graph.roads)
    assert dataclasses.replace(s.city, graph=None) == dataclasses.replace(city, graph=None)
    # The A1 attribute names still reach the city's data.
    assert s.graph is s.city.graph
    assert s.responders is s.city.responders
    assert s.road_evidence is s.city.road_evidence
    assert s.hmm is s.city.hmm
    assert s.shifts is s.city.shifts


def test_city_does_not_need_the_incidents(folder):
    # The planner's public information can be loaded without the day's incidents.
    (folder / "incidents.csv").unlink()
    assert len(load_city(folder).responders) == 4
    with pytest.raises(DataError, match="missing input file incidents.csv"):
        load_scenario(folder)


def test_replacing_the_incidents_keeps_the_city(folder):
    s = load_scenario(folder)
    fewer = dataclasses.replace(s, incidents=s.incidents[:2])
    assert fewer.city is s.city and len(fewer.incidents) == 2


# --------------------------------------------------------------------------- #
# Multi-skill incidents (A2-3)
# --------------------------------------------------------------------------- #

def test_single_skill_is_a_set_of_one(folder):
    i1 = load_scenario(folder).incidents[0]
    assert i1.required_capability == "Medical emergency"
    assert i1.skills == frozenset({"Medical emergency"})


def test_several_skills_are_split_and_stripped(folder):
    replace_in(folder / "incidents.csv", "I1,N4,High,80,Medical emergency",
               "I1,N4,High,80,Medical emergency; Rescue ;")
    i1 = next(i for i in load_scenario(folder).incidents if i.id == "I1")
    assert i1.skills == frozenset({"Medical emergency", "Rescue"})
    # The text from the file is kept as it was (for messages and output).
    assert i1.required_capability == "Medical emergency; Rescue ;"


def test_only_separators_is_no_skill(folder):
    replace_in(folder / "incidents.csv", "I1,N4,High,80,Medical emergency", "I1,N4,High,80,;")
    with pytest.raises(DataError, match="I1 has no required capability"):
        load_scenario(folder)


def test_skills_of_different_responders_together_are_fine(folder):
    # No single responder has both, but R1 + R2 do: that is a team, not a warning.
    replace_in(folder / "incidents.csv", "I1,N4,High,80,Medical emergency",
               "I1,N4,High,80,Medical emergency;Fire suppression")
    assert load_scenario(folder).warnings == ()


def test_one_warning_per_skill_nobody_has(folder):
    replace_in(folder / "incidents.csv", "I1,N4,High,80,Medical emergency",
               "I1,N4,High,80,Medical emergency;Diving;Bomb disposal")
    warnings = [w for w in load_scenario(folder).warnings if w.startswith("I1:")]
    assert len(warnings) == 2
    assert "'Bomb disposal'" in warnings[0] and "'Diving'" in warnings[1]


# --------------------------------------------------------------------------- #
# Shifts (A2-4)
# --------------------------------------------------------------------------- #

def test_without_shift_file_everyone_is_always_on_duty(folder):
    s = load_scenario(folder)
    assert s.shifts == {rid: ALWAYS_ON_DUTY for rid in ("R1", "R2", "R3", "R4")}
    assert ALWAYS_ON_DUTY == ((0.0, math.inf),)
    assert s.warnings == ()


def test_shifts_are_sorted_per_responder(folder):
    write_shifts(folder, "R1,500,900", "R1,0,200", "R2,0,100", "R3,0,100", "R4,0,100")
    assert load_city(folder).shifts["R1"] == ((0.0, 200.0), (500.0, 900.0))


def test_touching_shifts_do_not_overlap(folder):
    # [0, 100) and [100, 200): at t=100 the second one has started, nothing overlaps.
    write_shifts(folder, "R1,100,200", *ALL_ON_DUTY)
    assert load_city(folder).shifts["R1"] == ((0.0, 100.0), (100.0, 200.0))


def test_overlapping_shifts_are_rejected(folder):
    write_shifts(folder, "R1,99,200", *ALL_ON_DUTY)
    with pytest.raises(DataError, match="R1 starts at 99.0, before its previous shift ends at 100.0"):
        load_city(folder)


@pytest.mark.parametrize("start, end", [("100", "100"), ("200", "100")])
def test_shift_must_end_after_it_starts(folder, start, end):
    write_shifts(folder, f"R1,{start},{end}")
    with pytest.raises(DataError, match="must be after shift_start"):
        load_city(folder)


def test_negative_shift_start_is_rejected(folder):
    write_shifts(folder, "R1,-10,100")
    with pytest.raises(DataError, match="shift_start=-10.0 must be >= 0"):
        load_city(folder)


def test_shift_of_unknown_responder_is_rejected(folder):
    write_shifts(folder, "R9,0,100")
    with pytest.raises(DataError, match="unknown responder 'R9'"):
        load_city(folder)


def test_missing_shift_column_is_rejected(folder):
    (folder / "shifts.csv").write_text("responder_id,shift_start\nR1,0\n")
    with pytest.raises(DataError, match="missing column"):
        load_city(folder)


def test_responder_without_shift_is_never_on_duty(folder):
    write_shifts(folder, "R1,0,100", "R2,0,100", "R3,0,100")
    city = load_city(folder)
    assert city.shifts["R4"] == ()
    assert city.warnings == ("shifts.csv: R4 has no shift; it is never on duty",)


def test_city_warnings_reach_the_scenario(folder):
    write_shifts(folder, "R1,0,100", "R2,0,100", "R3,0,100")
    assert "shifts.csv: R4 has no shift; it is never on duty" in load_scenario(folder).warnings
