"""plan.json: the responder-incident assignments in the format of assignment 5.1 (design choice 14).

Only the four required keys are written; arrival times and lateness go to
statistics.txt. `time` is the departure time in seconds and is not rounded.

moves.json (A2-32): the drives of idle responders to a waiting place, kept out
of plan.json so that file keeps its format: responder_id, path, time
(departure). An interrupted move ends at the node where it stopped.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from emergency.allocation import Assignment
from emergency.allocation.moves import Move


def plan_entries(assignments: Iterable[Assignment]) -> list[dict]:
    return [{"responder_id": a.responder_id, "incident_id": a.incident_id,
             "path": list(a.path), "time": a.departure}
            for a in assignments]


def write_plan(path: Path, assignments: Iterable[Assignment]) -> None:
    path.write_text(json.dumps(plan_entries(assignments), indent=2) + "\n", encoding="utf-8")


def move_entries(moves: Iterable[Move]) -> list[dict]:
    return [{"responder_id": m.responder_id, "path": list(m.path), "time": m.departure} for m in moves]


def write_moves(path: Path, moves: Iterable[Move]) -> None:
    path.write_text(json.dumps(move_entries(moves), indent=2) + "\n", encoding="utf-8")
