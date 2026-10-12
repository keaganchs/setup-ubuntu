"""CARBS hyperparameter sweep driver. Copy into the target repo and edit the
three marked sections: SEARCH SPACE, CONFIG, run_trial.

Every trial is appended to results.jsonl; rerunning the script replays that
file into CARBS and continues, so a killed sweep resumes where it left off.

    python sweep.py --trials 50 --out sweeps/my_sweep
"""

import argparse
import json
import re
import subprocess
import time
from pathlib import Path

from carbs import (
    CARBS,
    CARBSParams,
    LinearSpace,
    LogitSpace,
    LogSpace,
    ObservationInParam,
    Param,
)

# --- SEARCH SPACE: search_center should be the repo's current default. ---
# Put the cost knob (epochs/steps) in the space so CARBS can trade it off.
SPACE = [
    Param("learning_rate", LogSpace(scale=0.5), search_center=3e-4),
    Param("weight_decay", LogSpace(min=1e-6, max=1.0), search_center=1e-2),
    Param("dropout", LogitSpace(), search_center=0.1),
    Param("batch_size", LogSpace(is_integer=True, min=8, max=512, rounding_factor=8), search_center=64),
    Param("epochs", LogSpace(is_integer=True, min=1, max=100), search_center=5),
]

# --- CONFIG ---
BETTER_DIRECTION_SIGN = -1  # -1 minimize (loss), 1 maximize (accuracy/reward)
MAX_SUGGESTION_COST = None  # seconds; soft cap on predicted trial runtime
TRIAL_TIMEOUT = 2 * 3600  # seconds; a hung trial counts as a failure
METRIC_RE = re.compile(r"CARBS_METRIC=([-+0-9.eE]+|nan|inf)")


def run_trial(params: dict, trial_dir: Path) -> float | None:
    """Run one training job; return the metric, or None if it failed.

    Default: run a command with params as CLI flags and parse the last
    `CARBS_METRIC=<float>` line from its output. Adapt flags to the repo.
    """
    cmd = ["python", "train.py", f"--output-dir={trial_dir}"]
    cmd += [f"--{k.replace('_', '-')}={v}" for k, v in params.items()]
    log = trial_dir / "log.txt"
    try:
        with open(log, "w") as f:
            proc = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, timeout=TRIAL_TIMEOUT)
    except subprocess.TimeoutExpired:
        return None
    matches = METRIC_RE.findall(log.read_text(errors="replace"))
    if proc.returncode != 0 or not matches:
        return None
    value = float(matches[-1])
    return value if value == value and abs(value) != float("inf") else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=50)
    ap.add_argument("--out", type=Path, default=Path("sweeps/carbs"))
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    results = args.out / "results.jsonl"

    carbs = CARBS(
        CARBSParams(
            better_direction_sign=BETTER_DIRECTION_SIGN,
            max_suggestion_cost=MAX_SUGGESTION_COST,
            seed=args.seed,
            is_wandb_logging_enabled=False,
            is_saved_on_every_observation=False,  # results.jsonl is the checkpoint
            checkpoint_dir=str(args.out / "checkpoints"),
        ),
        SPACE,
    )

    done = [json.loads(line) for line in results.read_text().splitlines()] if results.exists() else []
    for r in done:
        carbs.observe(ObservationInParam(input=r["params"], output=r["output"], cost=r["cost"], is_failure=r["failed"]))
    print(f"resumed {len(done)} trials from {results}" if done else f"starting sweep in {args.out}")

    for i in range(len(done), args.trials):
        params = carbs.suggest().suggestion
        clean = {k: v for k, v in params.items() if k != "suggestion_uuid"}
        trial_dir = args.out / f"trial_{i:04d}"
        trial_dir.mkdir(exist_ok=True)
        start = time.time()
        output = run_trial(clean, trial_dir)
        cost = time.time() - start
        failed = output is None
        # CARBS only reads output on success; 0.0 is a placeholder for failures.
        carbs.observe(ObservationInParam(input=params, output=output or 0.0, cost=cost, is_failure=failed))
        row = {"trial": i, "params": clean, "output": output or 0.0, "cost": cost, "failed": failed}
        with open(results, "a") as f:
            f.write(json.dumps(row) + "\n")
        print(f"[{i}] {'FAILED' if failed else f'{output:.6g}'} in {cost:.0f}s  {clean}", flush=True)
        done.append(row)

    ok = [r for r in done if not r["failed"]]
    if ok:
        best = max(ok, key=lambda r: BETTER_DIRECTION_SIGN * r["output"])
        print(f"best: trial {best['trial']} output={best['output']:.6g} cost={best['cost']:.0f}s {best['params']}")


if __name__ == "__main__":
    main()
