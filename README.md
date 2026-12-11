# Storm emergency response

AI decision support for emergency responders during a storm (AI practicum,
UAntwerpen). For one scenario the system decides which responder handles which
incident, along which route and when it leaves. It combines:

- **Bayesian reasoning**: the probability that a road is Open / Congested / Blocked,
  from the weather and the (unreliable) road reports;
- **an HMM**: the current traffic level per road, from the traffic observations;
- **search**: uniform-cost search over the expected travel times;
- **constraint-based allocation**: a branch-and-bound CSP that assigns incidents
  to responders, re-planned every time new incidents become known.

## Requirements and setup

- Python 3.10 or newer (developed on 3.14).
- Assignment 1 only uses the standard library. The learning component of
  Assignment 2 (an MLP) needs numpy, scipy, scikit-learn and joblib; their exact
  versions are pinned in `pyproject.toml` and `requirements.txt`.

Many Linux distributions do not let pip install into the system Python
("externally managed environment"). Use a virtual environment in the repository
root instead (it is ignored by git):

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

On Windows the interpreter is `.venv\Scripts\python`. Run every command below
with this interpreter (`.venv/bin/python run.py ...`, `.venv/bin/python -m pytest`),
or activate the environment first (`source .venv/bin/activate`) and use `python`.

## Running

From the repository root:

```bash
python3 run.py Scenario2
```

This writes `plan.json` and `statistics.txt` to the current folder and prints
the statistics. Without an argument it runs `Scenario1`.

| Argument | Meaning |
|---|---|
| `SCENARIO` | the name of a folder in `Scenarios/` (default `Scenario1`), or a path to any scenario folder |
| `--out DIR` | folder for the output files (default: current folder) |
| `--no-revise` | never re-plan tasks that have not departed yet |
| `--tau TAU` | a road counts as blocked when P(Blocked) > TAU (default 0.5) |
| `--samples N` | Monte Carlo: execute the plan in N sampled true worlds (default 1000, 0 = off; Assignment 1 scenarios only) |
| `--seed S` | seed of the Monte Carlo sampling (default 0) |

Exit code: `0` valid plan, `1` the written plan failed validation, `2` unusable
input (missing or malformed scenario files, bad arguments).

## Output

- **`plan.json`**: a list of assignments `{"responder_id", "incident_id", "path", "time"}`.
  `time` is the departure time in seconds; `path` is the route from where the
  responder is at that moment to the incident. Sorted by departure, then responder.
- **`statistics.txt`**: incidents handled, responders used, average response
  time and the percentage of deadlines met, followed by deadlines per priority,
  late and unhandled incidents, the validation result and the definitions used.
  All times are seconds of simulation time; these first numbers use the model's
  *expected* travel times.
  An unhandled incident counts as a missed deadline.
  A last section executes the plan in sampled true road states (Monte Carlo),
  where responders detour around roads they find blocked; it reports the
  deadlines really met with a 95% confidence interval and P(on time) per incident.

After writing `plan.json`, `run.py` reads it back and validates it
(`emergency/plan/validator.py`; the error and warning codes are listed at the top of that file).

## Sensitivity analysis

```bash
python3 evaluate.py --out results/evaluation.txt
```

For every scenario this prints a table with Monte Carlo results for plans made
with another `tau` or without revise (paired with the base plan, in the same
sampled worlds), and for the base plan in worlds sampled from another model
(stationary traffic, Storm on the roads without reports). Options:
`--samples N` (default 1000), `--seed S`, and scenario names to run only those.

## Assignment 2 (work in progress)

Assignment 2 adds incidents that need several skills, a shift roster, incidents
that are released during the day, and a learning component (an MLP that
forecasts incidents per zone, used to choose where idle responders wait).
The development log `LOGBOEK.md` (Dutch) records every choice (A2-1, A2-2, ...).

- **`generator/`**: the official assignment package, unchanged: a fixed city
  (`generator/city/`, including `shifts.csv`) and `incident_generator.py`.
- **Generating days** (folders in `data/`, ignored by git; the same seed, split,
  day and demand scale always give the same day):

  ```bash
  .venv/bin/python generator/incident_generator.py --seed 42 --training 96 --validation 24 --output data/days
  .venv/bin/python generator/incident_generator.py --seed 73 --evaluation 8 --output data/evaluation
  ```

  Never write generated days into `Scenarios/`: that folder holds the three
  Assignment 1 scenarios the tests use.
- **In code**, a day is simulated with `emergency.allocation.run_day`, which asks a
  release source for new incidents every second (`Replay` for a list or folder,
  `FromGenerator` for the official `IncidentGenerator`; both give the same plan).
  Idle responders follow a policy from `emergency/positioning/` (stay, station,
  or the zone rule with a forecast). Moves are written to `moves.json`, next to an
  unchanged `plan.json`; the validator checks both.
- **Training the forecaster** (about one minute; generates its own days, so no
  files in `data/` are needed):

  ```bash
  .venv/bin/python train.py
  ```

  It tries every setting of a small grid (hidden neurons, learning rate, L2) on
  96 training days, chooses the lowest error on 24 validation days, and writes
  the frozen model to `models/forecaster.{joblib,json}` (plus `models/linear.*`)
  and the learning curves to `results/training_*.csv`. The `.json` file lists the
  settings, the seed, the days used and the library versions. The evaluation
  days (seed 73) are never used for training or choosing.
- **The evaluation ladder** (about 20 minutes for 24 days; node limit 2000, chosen on validation days):

  ```bash
  .venv/bin/python ladder.py
  ```

  Runs every step on the same 24 validation days: 1 stay (baseline), 2 back to
  the station, 3 zone rule + last 30 minutes, 3b zone rule + hour table, 4 zone
  rule + the frozen MLP (our system), 5 zone rule + the true future (a
  yardstick only). Every plan and its moves are validated. It writes one row per
  (day, step) to `results/ladder_validation.csv` and prints the paired
  differences in critical incidents on time per day, with a 95% confidence
  interval. `--split evaluation --days 60` is the final, frozen evaluation (60 days,
  fixed beforehand): run it once, after every choice has been made on
  validation days.
- **Closed-loop Monte Carlo** (A2-45; about 10 minutes on 20 cores):

  ```bash
  .venv/bin/python montecarlo.py
  ```

  Runs steps 1, 3, 4 and 5 on evaluation days 0-9, each in 20 sampled true
  worlds (roads blocked or congested, traffic, as in the Assignment 1 Monte
  Carlo; seed `1000 * day + k`, so every step drives in exactly the same
  worlds). Responders really drive in the sampled world; the planner keeps
  planning with expected times and learns positions at nodes and blocked roads
  as they are found (`emergency/evaluation/truth.py`, `closedloop.py`). With the
  expected world as truth this loop gives exactly `run_day`'s result (tested).
  Writes `results/montecarlo_evaluation.csv` (one row per day, world and step)
  and prints the paired differences: first the mean over the worlds of a day,
  then the interval over the days. `--days`, `--worlds`, `--steps` and
  `--processes` change the size.
- **One day with `run.py`**: a folder with `shifts.csv` (every folder the
  generator writes) is run as an Assignment 2 day; the Assignment 1 scenarios
  (no `shifts.csv`) run as before.

  ```bash
  .venv/bin/python run.py data/evaluation/Scenario1 --out out
  ```

  The day is simulated with releases (an incident is only known from its
  timestamp on), with node limit 2000 and the frozen MLP choosing where idle
  responders wait: our system, step 4 of the ladder, and the same numbers as the
  ladder gives for that day (tested). It writes `plan.json`, `moves.json` and
  `statistics.txt` (the usual statistics plus unhandled incidents, moves,
  overtime and how often the node limit was reached). About 10 seconds per day.

  | Argument (Assignment 2 day) | Meaning |
  |---|---|
  | `--policy P` | where idle responders wait: `stay` (step 1), `station` (2), `last30` (3), `hours` (3b, generates 96 training days first), `mlp` (4, default) |
  | `--node-limit L` | search nodes per event (default 2000, A2-49) |
  | `--model PATH` | the forecaster (default `models/forecaster`) |
  | `--no-revise`, `--tau` | as for Assignment 1 |

  `--samples` (the Monte Carlo of a fixed plan) is for Assignment 1 scenarios
  only: in Assignment 2 the plan reacts to what happens during the day, so a
  fixed plan cannot be replayed in a sampled world.

## Project structure

```
run.py                  entry point: one scenario or one generated day
evaluate.py             Monte Carlo sensitivity analysis
train.py                trains the forecaster (Assignment 2)
ladder.py               evaluation ladder: steps 1-5 on whole days, paired (Assignment 2)
montecarlo.py           closed-loop Monte Carlo in sampled true worlds (Assignment 2)
models/                 the trained forecaster (frozen) and the linear model
emergency/data/         loading and checking the scenario files
emergency/world/        Bayesian network + HMM -> expected cost per road
emergency/search/       uniform-cost search (one source to all nodes)
emergency/allocation/   CSP per event, duty rules, moves, event loop over released incidents
emergency/positioning/  where idle responders wait: zones, D'Hondt rule, forecasts
emergency/learning/     the forecaster: inputs/targets per 5 min, days, MLP training
emergency/plan/         plan.json, moves.json, validator, statistics.txt
emergency/evaluation/   Monte Carlo: a fixed plan (A1), closed loop in a sampled true world (A2), ladder numbers
tests/                  pytest test suite
generator/              Assignment 2 package (city, shifts, incident generator), unchanged
Scenarios/              the three given Assignment 1 scenarios
LOGBOEK.md              development log (Dutch): choices, alternatives, LLM use
report/report.tex       the Assignment 1 report (LaTeX, compiled on Overleaf)
report/report_a2.tex    the Assignment 2 report (LaTeX, compiled on Overleaf)
```

## Tests

```bash
.venv/bin/python -m pytest
```

The tests generate their own (small) days with the official generator; they
need no files in `data/`.
