"""Closed-loop Monte Carlo (A2-45): does the gain of our system survive an uncertain world?

    .venv/bin/python montecarlo.py                       # 10 evaluation days x 20 worlds, steps 1,3,4,5
    .venv/bin/python montecarlo.py --days 2 --worlds 3   # a quick look

Every (day, world k) is one sampled true world (roads blocked / congested /
traffic as in Assignment 1), seed = 1000 * day + k: it depends on (day, k)
only, so every step drives in exactly the same worlds (common random numbers).
In it the planner plans with expected times and learns from what really
happens (evaluation/closedloop.py). Everything is frozen: the MLP from
models/, node limit 2000, revise on; the evaluation days are only run, nothing
is chosen on them.

Numbers: the ladder's day numbers (evaluation/ladder.py), but "on time" is the
real arrival in the sampled world. Worlds of the same day are not independent,
so the paired comparison first averages over the worlds of a day and then
takes the interval over the days.
"""

from __future__ import annotations

import argparse
import csv
import os
import statistics
import sys
import time
from multiprocessing import Pool
from pathlib import Path

from emergency.data import Replay, load_city
from emergency.evaluation import sample_worlds
from emergency.evaluation.closedloop import run_closed
from emergency.evaluation.ladder import day_statistics, paired
from emergency.learning import Forecaster, HourTable, Oracle, generated_day, load_days
from emergency.positioning import Persistence, Station, Stay, ZoneRule, make_zones
from emergency.search import travel_table
from emergency.world import build_world

ROOT = Path(__file__).resolve().parent
COMPARE = (("4", "1"), ("4", "3"), ("5", "4"), ("3", "1"))
_SETUP: dict = {}  # per process: city, world, zones, forecasts


def world_seed(day: int, k: int) -> int:
    return 1000 * day + k


def setup(model: Path, hours: HourTable | None) -> None:
    city = load_city(ROOT / "generator" / "city")
    world = build_world(city)
    table = travel_table(world, world.graph.nodes)
    zones = make_zones(table)
    _SETUP.update(city=city, world=world, table=table, zones=zones, hours=hours,
                  mlp=Forecaster.load(model, zones))


def policy(step: str, incidents):
    s = _SETUP
    if step == "1":
        return Stay()
    if step == "2":
        return Station(s["city"])
    forecast = {"3": lambda: Persistence(s["zones"]), "3b": lambda: s["hours"], "4": lambda: s["mlp"],
                "5": lambda: Oracle(incidents, s["zones"])}[step]()
    return ZoneRule(s["city"], s["zones"], s["table"], forecast)


def run_world(job: tuple) -> list[dict]:
    """Every step in the sampled world k of one day."""
    split, day, k, steps, node_limit = job
    city, world = _SETUP["city"], _SETUP["world"]
    incidents = generated_day(split, day)
    sample = sample_worlds(world, 1, world_seed(day, k))[0]
    rows = []
    for step in steps:
        result = run_closed(city, world, sample, Replay(incidents), node_limit=node_limit,
                            policy=policy(step, incidents))
        rows.append({"split": split, "day": day, "world": k, "step": step,
                     "blocked_found": sum("blocked road" in w for w in result.warnings),
                     **day_statistics(result, incidents, city)})
    return rows


def day_means(rows: list[dict], step: str, column: str) -> dict[int, float]:
    """Per day: the mean over its worlds."""
    per_day: dict[int, list[float]] = {}
    for r in rows:
        if r["step"] == step:
            per_day.setdefault(int(r["day"]), []).append(float(r[column]))
    return {day: statistics.fmean(v) for day, v in sorted(per_day.items())}


def summary(rows: list[dict], steps: list[str], expected: dict[str, dict[int, float]]) -> list[str]:
    columns = ("critical_on_time", "high_on_time", "unhandled", "mean_response", "moves", "blocked_found")
    lines = ["step " + " ".join(f"{c:>16}" for c in columns) + "   expected world (ladder)"]
    for step in steps:
        means = [statistics.fmean(day_means(rows, step, c).values()) for c in columns]
        exp = expected.get(step, {})
        days = day_means(rows, step, "critical_on_time")
        ref = f"{statistics.fmean(exp[d] for d in days):16.2f}" if exp and all(d in exp for d in days) else ""
        lines.append(f"{step:4} " + " ".join(f"{m:16.2f}" for m in means) + ref)
    lines.append("critical on time per day (mean over the worlds of a day), paired over days (new - old): "
                 "mean [95% CI], days better / worse")
    for new, old in COMPARE:
        a, b = day_means(rows, new, "critical_on_time"), day_means(rows, old, "critical_on_time")
        if a and b and len(a) >= 2:
            p = paired(list(a.values()), list(b.values()))
            lines.append(f"  {new:>2} vs {old:<2}: {p['mean']:+.2f} [{p['low']:+.2f}, {p['high']:+.2f}], "
                         f"{p['wins']} better / {p['losses']} worse")
    return lines


def expected_world(path: Path) -> dict[str, dict[int, float]]:
    """Critical on time per (step, day) in the expected world, from the ladder CSV (if present)."""
    if not path.is_file():
        return {}
    out: dict[str, dict[int, float]] = {}
    with path.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out.setdefault(r["step"], {})[int(r["day"])] = float(r["critical_on_time"])
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--split", default="evaluation", choices=("validation", "evaluation"))
    parser.add_argument("--days", type=int, default=10)
    parser.add_argument("--worlds", type=int, default=20)
    parser.add_argument("--steps", default="1,3,4,5")
    parser.add_argument("--node-limit", type=int, default=2000)
    parser.add_argument("--model", type=Path, default=ROOT / "models" / "forecaster")
    parser.add_argument("--processes", type=int, default=os.cpu_count() or 1)
    parser.add_argument("--out", type=Path, default=None, help="CSV (default results/montecarlo_<split>.csv)")
    args = parser.parse_args(argv)
    if args.days < 1 or args.worlds < 1 or args.processes < 1:
        parser.error("--days, --worlds and --processes must be >= 1")
    steps = args.steps.split(",")
    out = args.out or ROOT / "results" / f"montecarlo_{args.split}.csv"

    hours = None
    if "3b" in steps:
        setup(args.model, None)
        hours = HourTable.fit(load_days("training", range(96), _SETUP["zones"]))
    jobs = [(args.split, day, k, steps, args.node_limit) for day in range(args.days) for k in range(args.worlds)]
    start, rows = time.perf_counter(), []
    if args.processes == 1:
        setup(args.model, hours)
        results = map(run_world, jobs)
    else:
        pool = Pool(args.processes, initializer=setup, initargs=(args.model, hours))
        results = pool.imap(run_world, jobs)
    for n, part in enumerate(results, 1):
        rows += part
        print(f"{n}/{len(jobs)} worlds done ({time.perf_counter() - start:.0f} s)", file=sys.stderr)
    if args.processes > 1:
        pool.close()

    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{args.days} {args.split} days x {args.worlds} sampled worlds, closed loop, node limit "
          f"{args.node_limit}; seeds 1000*day+k")
    print("\n".join(summary(rows, steps, expected_world(ROOT / "results" / f"ladder_{args.split}.csv"))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
