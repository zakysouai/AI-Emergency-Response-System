"""Entry point: plan one scenario and write plan.json + statistics.txt.

    python run.py [SCENARIO] [--out DIR] [--no-revise] [--tau TAU] [--samples N] [--seed S]
                  [--policy P] [--node-limit L] [--model PATH]

SCENARIO is the name of a folder in Scenarios/ (default: Scenario1) or a path
to any scenario folder. The written plan.json is read back and validated. Exit code 0 means
a valid plan, 1 an invalid plan, 2 unusable input.

Assignment 1 folder (no shifts.csv): the whole incident list is planned as in
Assignment 1 (design choice 13). With --samples N > 0 the plan is also executed in
N sampled true worlds (Monte Carlo, design choice 19).

Assignment 2 day (a folder from incident_generator.py, it has shifts.csv): the day
is simulated with releases (an incident is only known from its timestamp on), and
idle responders are repositioned by --policy (default mlp = our system, A2-30).
Also writes moves.json; statistics.txt gets the day numbers of the ladder (A2-35).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from emergency.allocation import run_day, simulate
from emergency.data import DataError, Replay, Scenario, load_scenario
from emergency.evaluation import evaluate, format_monte_carlo, sample_worlds
from emergency.evaluation.ladder import day_statistics
from emergency.learning import Forecaster, HourTable, load_days
from emergency.plan import (compute_statistics, format_statistics, validate_plan_text, write_moves,
                            write_plan)
from emergency.positioning import Persistence, Station, Stay, ZoneRule, make_zones
from emergency.search import travel_table
from emergency.world import WorldParams, build_world

ROOT = Path(__file__).resolve().parent
SCENARIOS = ROOT / "Scenarios"
POLICIES = ("stay", "station", "last30", "hours", "mlp")  # ladder steps 1, 2, 3, 3b, 4


def is_assignment2(folder: Path) -> bool:
    """A generated day carries the shift roster; the Assignment 1 scenarios do not."""
    return (folder / "shifts.csv").is_file()


def make_policy(name: str, scenario: Scenario, world, model: Path):
    """The idle policy of one ladder step (the oracle, step 5, is a yardstick and not offered)."""
    city = scenario.city
    if name == "stay":
        return Stay()
    if name == "station":
        return Station(city)
    table = travel_table(world, world.graph.nodes)
    zones = make_zones(table)
    if name == "last30":
        forecast = Persistence(zones)
    elif name == "hours":
        forecast = HourTable.fit(load_days("training", range(96), zones))
    else:
        forecast = Forecaster.load(model, zones)  # ValueError if the zones differ from training
    return ZoneRule(city, zones, table, forecast)


def plan_assignment2(scenario: Scenario, world, args, out: Path) -> tuple[str, bool]:
    policy = make_policy(args.policy, scenario, world, args.model)
    result = run_day(scenario.city, world, Replay(scenario.incidents), revise=not args.no_revise,
                     node_limit=args.node_limit, policy=policy)
    # At limit 2000 many busy events stop early (A2-49): one summary line instead of hundreds.
    limit_hits = sum(" node limit " in w for w in result.warnings)
    for warning in result.warnings:
        if " node limit " not in warning:
            print(f"planner warning: {warning}")
    plan_path, moves_path = out / "plan.json", out / "moves.json"
    write_plan(plan_path, result.assignments)
    write_moves(moves_path, result.moves)
    report = validate_plan_text(plan_path.read_text(encoding="utf-8"), scenario, world,
                                moves_path.read_text(encoding="utf-8"))
    settings = {"tau": args.tau, "revise": not args.no_revise, "node limit": args.node_limit,
                "policy": args.policy}
    text = format_statistics(compute_statistics(scenario, result.assignments), scenario.name, settings, report)
    day = day_statistics(result, scenario.incidents, scenario.city)
    text += "\n".join([
        "",
        "Assignment 2 day numbers (as in the evaluation ladder):",
        f" * Unhandled incidents: {day['unhandled']}",
        f" * Moves of idle responders: {day['moves']} ({day['move_hours']:.2f} h driving), see moves.json",
        f" * Overtime: {day['overtime_hours']:.2f} h",
        f" * Events where the node limit was reached (best plan so far used): {limit_hits}",
        " * Released incidents only: the planner sees an incident from its timestamp on.",
    ]) + "\n"
    return text, report.valid


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Storm emergency response: plan one scenario.")
    parser.add_argument("scenario", nargs="?", default="Scenario1",
                        help="scenario folder, or a name in Scenarios/ (default: Scenario1)")
    parser.add_argument("--out", type=Path, default=Path("."),
                        help="folder for plan.json and statistics.txt (default: current folder)")
    parser.add_argument("--no-revise", action="store_true",
                        help="never re-plan tasks that have not departed yet (option A)")
    parser.add_argument("--tau", type=float, default=WorldParams().blocked_threshold,
                        help="a road is unusable when P(Blocked) > TAU (default: %(default)s)")
    parser.add_argument("--samples", type=int, default=None,
                        help="Assignment 1 only: Monte Carlo worlds to execute the plan in; 0 = none "
                             "(default: 1000)")
    parser.add_argument("--seed", type=int, default=0, help="seed of the Monte Carlo sampling (default: 0)")
    parser.add_argument("--policy", default="mlp", choices=POLICIES,
                        help="Assignment 2 only: where idle responders wait (default: %(default)s)")
    parser.add_argument("--node-limit", type=int, default=2000,
                        help="Assignment 2 only: search nodes per event (A2-49, default: %(default)s)")
    parser.add_argument("--model", type=Path, default=ROOT / "models" / "forecaster",
                        help="Assignment 2 only: the frozen forecaster (default: models/forecaster)")
    args = parser.parse_args(argv)
    if not 0 <= args.tau <= 1:
        parser.error("--tau must lie between 0 and 1")
    if args.samples is not None and args.samples < 0:
        parser.error("--samples must be >= 0")
    if args.node_limit < 1:
        parser.error("--node-limit must be >= 1")

    # A bare name such as "Scenario2" means Scenarios/Scenario2, even when the
    # current folder happens to contain a folder with that name (e.g. old output).
    folder = Path(args.scenario)
    if len(folder.parts) == 1 and (SCENARIOS / args.scenario).is_dir():
        folder = SCENARIOS / args.scenario
    try:
        scenario = load_scenario(folder)
    except DataError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    for warning in scenario.warnings:
        print(f"data warning: {warning}")
    assignment2 = is_assignment2(folder)
    if assignment2 and args.samples:
        print("error: --samples is the Assignment 1 Monte Carlo of a fixed plan; "
              "it is not offered for an Assignment 2 day (A2-45)", file=sys.stderr)
        return 2

    revise = not args.no_revise
    world = build_world(scenario, WorldParams(blocked_threshold=args.tau))
    args.out.mkdir(parents=True, exist_ok=True)
    plan_path, stats_path = args.out / "plan.json", args.out / "statistics.txt"
    if assignment2:
        try:
            text, valid = plan_assignment2(scenario, world, args, args.out)
        except (OSError, ValueError) as exc:  # missing model, or zones that differ from training
            print(f"error: {exc}", file=sys.stderr)
            return 2
    else:
        result = simulate(scenario, world, revise=revise)
        for warning in result.warnings:
            print(f"planner warning: {warning}")
        write_plan(plan_path, result.assignments)
        report = validate_plan_text(plan_path.read_text(encoding="utf-8"), scenario, world)
        settings = {"tau": args.tau, "revise": revise}
        text = format_statistics(compute_statistics(scenario, result.assignments),
                                 scenario.name, settings, report)
        samples = 1000 if args.samples is None else args.samples
        if samples > 0:
            worlds = sample_worlds(world, samples, args.seed)
            text += "\n" + format_monte_carlo(evaluate(scenario, result.assignments, world, worlds), args.seed)
        valid = report.valid
    stats_path.write_text(text, encoding="utf-8")

    print(text, end="")
    written = f"{plan_path}, {args.out / 'moves.json'} and" if assignment2 else f"{plan_path} and"
    print(f"\nWrote {written} {stats_path}")
    return 0 if valid else 1


if __name__ == "__main__":
    sys.exit(main())
