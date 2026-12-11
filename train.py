"""Train the forecaster of the learning component (A2-42), in one reproducible command.

    .venv/bin/python train.py

Uses training days 0..95 and validation days 0..23 (seed 42, generator/). The
evaluation days are never touched here. Rules fixed before running:
  - every setting of GRID is trained with seed 0; the one with the lowest
    validation MSE is chosen (ties: the first in GRID order);
  - the saved model is that setting with seed 0, not the best of several seeds
    (no choosing by luck); the spread over SEEDS is reported separately.

Writes (default folders models/ and results/):
  models/forecaster.{joblib,json}  the chosen MLP, frozen: the simulation only loads it
  models/linear.{joblib,json}      linear regression on the same inputs (comparison)
  results/training_grid.csv        validation MSE per setting
  results/training_seeds.csv       the chosen setting with every seed
  results/training_days.csv        validation MSE with 1/4, 1/2 and all training days
  results/training_epochs.csv      training and validation MSE per epoch (chosen setting, seed 0)
"""

from __future__ import annotations

import argparse
import csv
import itertools
import sys
from pathlib import Path

import numpy as np
import sklearn

from emergency.data import load_city
from emergency.learning import fit_linear, fit_mlp, load_days
from emergency.positioning import make_zones
from emergency.search import travel_table
from emergency.world import build_world

ROOT = Path(__file__).resolve().parent
GRID = [{"hidden": h, "learning_rate": lr, "alpha": a}
        for h, lr, a in itertools.product((8, 16, 32, 64), (0.003, 0.01, 0.03), (0.0, 0.001))]
SEEDS = range(5)


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--training", type=int, default=96, help="number of training days (default 96)")
    parser.add_argument("--validation", type=int, default=24, help="number of validation days (default 24)")
    parser.add_argument("--max-epochs", type=int, default=300)
    parser.add_argument("--patience", type=int, default=20)
    parser.add_argument("--models", type=Path, default=ROOT / "models")
    parser.add_argument("--results", type=Path, default=ROOT / "results")
    args = parser.parse_args(argv)
    fit = {"max_epochs": args.max_epochs, "patience": args.patience}

    city = load_city(ROOT / "generator" / "city")
    world = build_world(city)
    zones = make_zones(travel_table(world, world.graph.nodes))
    train = load_days("training", range(args.training), zones)
    val = load_days("validation", range(args.validation), zones)
    print(f"{args.training} training and {args.validation} validation days, zones {zones.medoids}")

    grid = []
    for setting in GRID:
        forecaster, history = fit_mlp(train, val, zones, seed=0, **setting, **fit)
        grid.append({**setting, "validation_mse": forecaster.config["validation_mse"],
                     "best_epoch": forecaster.config["best_epoch"], "epochs_run": len(history)})
        print(f"  {setting}: {grid[-1]['validation_mse']:.4f} (epoch {grid[-1]['best_epoch']})")
    write_csv(args.results / "training_grid.csv", grid)
    chosen = GRID[min(range(len(grid)), key=lambda i: grid[i]["validation_mse"])]

    seeds, kept = [], None
    for seed in SEEDS:
        forecaster, history = fit_mlp(train, val, zones, seed=seed, **chosen, **fit)
        seeds.append({"seed": seed, "validation_mse": forecaster.config["validation_mse"],
                      "best_epoch": forecaster.config["best_epoch"]})
        if seed == 0:
            kept, epochs = forecaster, history
    write_csv(args.results / "training_seeds.csv", seeds)
    write_csv(args.results / "training_epochs.csv",
              [{"epoch": e, "training_mse": t, "validation_mse": v} for e, (t, v) in enumerate(epochs, 1)])

    linear = fit_linear(train, zones)
    days = []
    for n in sorted({max(1, args.training // 4), max(1, args.training // 2), args.training}):
        part = load_days("training", range(n), zones)
        mlp, _ = fit_mlp(part, val, zones, seed=0, **chosen, **fit)
        days.append({"training_days": n, "mlp_mse": mlp.config["validation_mse"],
                     "linear_mse": fit_linear(part, zones).error(val)})
    write_csv(args.results / "training_days.csv", days)

    versions = {"numpy": np.__version__, "scikit-learn": sklearn.__version__, "python": sys.version.split()[0]}
    kept.config.update({"command": "train.py " + " ".join(argv if argv is not None else sys.argv[1:]),
                        "patience": args.patience, "max_epochs": args.max_epochs, "versions": versions,
                        "seed_spread": [s["validation_mse"] for s in seeds]})
    linear.config.update({"validation_mse": linear.error(val), "versions": versions})
    args.models.mkdir(parents=True, exist_ok=True)
    kept.save(args.models / "forecaster")
    linear.save(args.models / "linear")

    mses = [s["validation_mse"] for s in seeds]
    print(f"chosen {chosen}: validation MSE {kept.config['validation_mse']:.4f} "
          f"(seeds: mean {np.mean(mses):.4f}, sd {np.std(mses, ddof=1):.4f}); linear {linear.error(val):.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
