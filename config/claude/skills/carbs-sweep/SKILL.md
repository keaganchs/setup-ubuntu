---
name: carbs-sweep
description: Run a hyperparameter optimization sweep on a codebase with CARBS (Cost Aware pareto-Region Bayesian Search, github.com/imbue-ai/carbs). Use when the user asks to tune, sweep, or optimize hyperparameters (learning rate, batch size, epochs, etc.) of a training script, or mentions CARBS.
---

# CARBS hyperparameter sweep

CARBS is a local Bayesian search that models both the metric and the cost
(runtime) of a trial and searches along the cost/performance pareto front. It
needs a sensible starting point (the repo's current defaults) and works best
when trials start cheap.

`sweep.py` (next to this file) is a ready driver: sequential trials, one
subprocess per trial, results in `results.jsonl`, resumes on rerun.

## Steps

1. **Understand the training entry point.** Find the script/command that
   trains, how hyperparameters are passed (argparse, hydra, yaml, env vars),
   the current defaults, and which metric means "good" (val loss, accuracy,
   reward). Prefer a held-out validation metric over training loss.

2. **Confirm with the user** before running anything long: the metric and
   direction, which params to search, the cost knob (epochs/steps), number
   of trials, and the time/GPU budget. Suggest 4-8 params; more needs more
   trials (rough rule: ≥10 trials per param).

3. **Install CARBS** into the project's environment if `import carbs` fails:
   `pip install git+https://github.com/imbue-ai/carbs.git` (or `uv pip install ...`).

4. **Make the metric parseable.** The default `run_trial` looks for the last
   `CARBS_METRIC=<float>` line in the trial's output. Add one `print` at the
   end of training/eval, or change `run_trial` to read a metrics file the
   repo already writes. Don't restructure the training code.

5. **Copy and edit the driver:** `cp ~/.claude/skills/carbs-sweep/sweep.py <repo>/sweep.py`, then edit:
   - `SPACE`: one `Param` per hyperparameter, `search_center` = current default.
   - `BETTER_DIRECTION_SIGN`: `-1` minimize, `1` maximize.
   - `MAX_SUGGESTION_COST`: optional soft cap in seconds per trial.
   - `run_trial`: the command line, mapping params to the repo's flags.

6. **Smoke test** one cheap trial (`--trials 1 --out sweeps/smoke`, with a
   low epoch/step center) and check `trial_0000/log.txt` shows the params
   took effect and the metric was parsed. Delete `sweeps/smoke` afterwards.
   Then run ~8 trials against a stub (e.g. temporarily make `run_trial` return
   a dummy value) and grep the output for `No candidates found, choosing at random`.
   If it appears after the first `num_random_samples` trials, the GP is
   erroring and CARBS is silently doing random search. Seen with a Python
   3.11.0rc1 interpreter (fine on 3.12 + torch 2.14). Fix the environment
   before running the real sweep.

7. **Run the sweep** in the background (`nohup python sweep.py --trials N --out sweeps/<name> > sweeps/<name>.log 2>&1 &`
   or a background Bash call) and check on it periodically. Rerunning the
   same command after a crash resumes from `results.jsonl`.

8. **Report**: the best trial, its params vs. the defaults, and the
   cost/metric tradeoff (cheapest trial within ~1% of best is often the
   better pick). Offer to update the repo's defaults; don't do it unasked.

## Choosing spaces

| Space | Use for | Notes |
|---|---|---|
| `LogSpace()` | learning rate, weight decay, batch size, epochs, width | Must be > 0. Integers need `min`. |
| `LinearSpace(scale=...)` | values that can be ≤ 0 or vary additively | Always set `scale` (a meaningful step size). |
| `LogitSpace()` | values strictly in (0, 1): dropout, momentum, gamma, EMA decay | Not for integers. |

- Integer params: `is_integer=True`, optional `rounding_factor` (e.g. 8 for batch size).
- The default search radius is 0.3 in basic space. For integer `LinearSpace`, set
  `scale >= 4` or neighbouring integers are unreachable. For integer `LogSpace`
  with small centers (< 4), raise `scale`.
- `LogSpace(scale=...)` widens/narrows steps; `scale=0.5` is a good LR default.
- Add `min`/`max` only for hard constraints (memory limits, valid ranges).
- CARBS has no categorical spaces. Fix categorical choices, or run one sweep per choice.

## Cost and failures

- Cost is wall-clock seconds per trial (the driver measures it). Put the
  cost knob (epochs/steps/data size) in `SPACE` with a low center so early
  trials are fast; CARBS grows it when that pays off.
- `run_trial` returning `None` reports a failure (non-zero exit, timeout,
  NaN, no metric). CARBS models failure probability, which is right for
  hyperparameter-caused failures (OOM from huge batch, divergence). For
  infrastructure failures (preemption, disk full), fix the cause, delete
  that line from `results.jsonl`, and rerun instead.

## Gotchas

- Strip `suggestion_uuid` from the suggestion before passing it to training
  (the driver does); pass the unmodified dict back to `observe`.
- `num_random_samples` (default 4) trials are random before modelling starts.
- `resample_frequency` (default 5) re-runs a pareto point every 5 trials to
  measure noise. Expected; not a bug.
- Wandb logging is off in the driver. To enable, set
  `is_wandb_logging_enabled=True` and `wandb_params=WandbLoggingParams(project_name=..., run_name=...)`.
- `CARBS.load_from_file` uses `torch.load`, which fails with torch ≥ 2.6
  (`weights_only=True`). The driver avoids it by replaying `results.jsonl`.
- Parallel trials (multiple GPUs): call `suggest()` once per worker before
  observing; CARBS remembers outstanding suggestions and avoids duplicates.
  The driver is sequential; use a process pool around `run_trial` if needed,
  setting `CUDA_VISIBLE_DEVICES` per worker.
