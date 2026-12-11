"""Run the evaluation ladder (A2-30, A2-44) on whole generated days.

    .venv/bin/python ladder.py                          # 24 validation days
    .venv/bin/python ladder.py --split evaluation --days N   # only once, everything frozen

Steps (only the waiting place of idle responders differs; planner and rule are the same):
  1  stay where the last task ended (the Assignment 1 behaviour, baseline)
  2  drive back to the own station
  3  zone rule + forecast "the last 30 minutes"
  3b zone rule + hour table of the training days
  4  zone rule + the frozen MLP (models/forecaster): our system
  5  zone rule + the true future (oracle): a yardstick, not a system

Every plan (with its moves) is checked by the validator. Writes one CSV row per
(day, step) and prints the paired comparison on the primary number.
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

from emergency.allocation import run_day
from emergency.data import Replay, Scenario, load_city
from emergency.evaluation.ladder import day_statistics, paired
from emergency.learning import Forecaster, HourTable, Oracle, generated_day, load_days
from emergency.plan import move_entries, plan_entries, validate_plan
from emergency.positioning import Persistence, Station, Stay, ZoneRule, make_zones
from emergency.search import travel_table
from emergency.world import build_world

ROOT = Path(__file__).resolve().parent
STEPS = ("1", "2", "3", "3b", "4", "5")
COMPARE = (("4", "1"), ("4", "2"), ("4", "3"), ("4", "3b"), ("5", "4"), ("3", "1"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--split", default="validation", choices=("validation", "evaluation"))
    parser.add_argument("--days", type=int, default=24)
    parser.add_argument("--steps", default=",".join(STEPS))
    parser.add_argument("--no-revise", action="store_true")
    parser.add_argument("--node-limit", type=int, default=2000, help="chosen on validation days (A2-49)")
    parser.add_argument("--model", type=Path, default=ROOT / "models" / "forecaster")
    parser.add_argument("--out", type=Path, default=None, help="CSV (default results/ladder_<split>.csv)")
    args = parser.parse_args(argv)
    steps = args.steps.split(",")
    out = args.out or ROOT / "results" / f"ladder_{args.split}.csv"

    city = load_city(ROOT / "generator" / "city")
    world = build_world(city)
    table = travel_table(world, world.graph.nodes)
    zones = make_zones(table)
    forecasts = {"3": lambda inc: Persistence(zones), "5": lambda inc: Oracle(inc, zones)}
    if "3b" in steps:
        hours = HourTable.fit(load_days("training", range(96), zones))
        forecasts["3b"] = lambda inc: hours
    if "4" in steps:
        mlp = Forecaster.load(args.model, zones)
        forecasts["4"] = lambda inc: mlp

    rows, start = [], time.perf_counter()
    for day in range(args.days):
        incidents = generated_day(args.split, day)
        scenario = Scenario(f"{args.split}{day}", city, incidents)
        for step in steps:
            if step == "1":
                policy = Stay()
            elif step == "2":
                policy = Station(city)
            else:
                policy = ZoneRule(city, zones, table, forecasts[step](incidents))
            result = run_day(city, world, Replay(incidents), revise=not args.no_revise,
                             node_limit=args.node_limit, policy=policy)
            report = validate_plan(plan_entries(result.assignments), scenario, world, move_entries(result.moves))
            rows.append({"split": args.split, "day": day, "step": step, "valid": report.valid,
                         **day_statistics(result, incidents, city)})
        print(f"day {day}: done ({time.perf_counter() - start:.0f} s)", file=sys.stderr)

    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    print(f"{args.days} {args.split} days, revise={not args.no_revise}, node limit {args.node_limit}; "
          f"invalid plans: {sum(not r['valid'] for r in rows)}")
    columns = ("critical_on_time", "high_on_time", "medium_on_time", "low_on_time", "unhandled",
               "mean_response", "moves", "move_hours", "overtime_hours")
    print("step " + " ".join(f"{c:>16}" for c in columns))
    for step in steps:
        mine = [r for r in rows if r["step"] == step]
        print(f"{step:4} " + " ".join(f"{sum(r[c] for r in mine) / len(mine):16.2f}" for c in columns))
    per_step = {s: [r["critical_on_time"] for r in rows if r["step"] == s] for s in steps}
    print("critical on time per day, paired (new - old): mean [95% CI], days better / worse")
    for new, old in COMPARE:
        if new in per_step and old in per_step and args.days >= 2:
            p = paired(per_step[new], per_step[old])
            print(f"  {new:>2} vs {old:<2}: {p['mean']:+.2f} [{p['low']:+.2f}, {p['high']:+.2f}], "
                  f"{p['wins']} better / {p['losses']} worse")
    return 0 if all(r["valid"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
