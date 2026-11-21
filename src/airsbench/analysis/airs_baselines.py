"""What AIRS adds over simple baselines, and the paired sign test of the live case.

Two checks requested in the advisor's review (Nov 2026). Both read the committed
run artifacts only — no model calls, $0.

1. Run-level ranking on the SAME held-out runs that `airs_calibration` uses
   (same split seed, same total-error target): Spearman between each run's error
   rate and
     - AIRS with the fitted per-task weights,
     - the four AIRS dimensions with equal weights (what fitting adds),
     - the age of the served values alone (record age),
     - the share of damaged fields alone (100 - consistency) + (100 - semantic).
   Every signal is oriented so that higher means healthier, so a good signal has a
   negative coefficient, as AIRS does.

   Caveat this module cannot remove: on synthetic runs each AIRS dimension
   measures the injected treatment directly, so a high coefficient partly shows
   that the score recovers the treatment level, not that it predicts failure on
   unseen sources. The live case (`analysis/livecase.py`) is the out-of-sample test.

2. Live case: exact two-sided sign test on the questions whose silent-failure
   outcome differs between the 5-minute and the 15-minute cache, per model and
   pooled. Pooling counts each question once per model, so the pooled test treats
   two models' answers to the same question as independent; read it as indicative.

    python -m airsbench.analysis.airs_baselines
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import airs_calibration as ac
from .airs_correction import _config_of
from .livecase import cache_of, load_arm


def baseline_signals(runs):
    """Run-level signals, each oriented so that higher = healthier pipeline."""
    damaged = (100 - runs["consistency"]) + (100 - runs["semantic"])
    return {
        "equal weights (four dimensions)": runs[list(ac.DIMENSIONS)].mean(axis=1),
        "record age only": -runs["age"],
        "share of damaged fields only": -damaged,
    }


def ranking_table(results_dir: Path, data_dir: Path) -> dict:
    from scipy.stats import spearmanr

    from ..runner.execute import value_staleness_s

    frame = ac.build_frame(results_dir, data_dir)
    ages = {}
    for path in results_dir.glob("*.json"):
        run = json.loads(path.read_text())
        ages[run["run_id"]] = value_staleness_s(_config_of(run))
    frame["age"] = frame["run_id"].map(ages)
    primary = frame[(frame["model"] == ac.PRIMARY_MODEL) & frame["arm"].isin(ac.TRAINING_ARMS)]

    out: dict = {}
    for task in ("retrieval", "classification"):
        train, held = ac.split_by_run(primary[primary["task"] == task])
        weights = ac.normalised_weights(ac.fit_weights(train, "wrong"))
        runs = held.groupby("run_id").agg(
            rate=("wrong", "mean"), age=("age", "first"),
            **{d: (d, "first") for d in ac.DIMENSIONS},
        )
        signals = {"AIRS (fitted weights)": sum(weights[d] * runs[d] for d in ac.DIMENSIONS)}
        signals.update(baseline_signals(runs))
        out[task] = {"n_runs": len(runs)}
        for name, score in signals.items():
            r = spearmanr(score, runs["rate"])
            out[task][name] = {"rho": float(r.statistic), "p": float(r.pvalue)}
    return out


def live_sign_test(results_dir: Path) -> dict:
    from scipy.stats import binomtest

    runs = load_arm(results_dir)
    out: dict = {}
    pooled_up = pooled_down = 0
    for model in sorted({r["config"]["model"] for r in runs}):
        by_cache = {cache_of(r): {d["question_seed"]: d for d in r["decisions"]}
                    for r in runs if r["config"]["model"] == model}
        if not {5, 15} <= set(by_cache):
            continue
        seeds = sorted(set(by_cache[5]) & set(by_cache[15]))
        slow = [bool(by_cache[15][s]["silent_failure"]) for s in seeds]
        fast = [bool(by_cache[5][s]["silent_failure"]) for s in seeds]
        up = sum(a and not b for a, b in zip(slow, fast))    # silent only on the 15-min cache
        down = sum(b and not a for a, b in zip(slow, fast))  # silent only on the 5-min cache
        pooled_up, pooled_down = pooled_up + up, pooled_down + down
        out[model] = {"n": len(seeds), "silent_5": sum(fast), "silent_15": sum(slow),
                      "only_15": up, "only_5": down,
                      "p": binomtest(up, up + down).pvalue if up + down else float("nan")}
    out["pooled"] = {"only_15": pooled_up, "only_5": pooled_down,
                     "p": binomtest(pooled_up, pooled_up + pooled_down).pvalue}
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", type=Path, default=Path("results/runs"))
    parser.add_argument("--data-dir", type=Path, default=Path("data/ecommerce"))
    args = parser.parse_args(argv)

    print("Held-out run-level Spearman with the total error rate "
          "(signals oriented higher = healthier):")
    for task, rows in ranking_table(args.results, args.data_dir).items():
        print(f"\n  {task} ({rows.pop('n_runs')} held-out runs)")
        for name, r in rows.items():
            print(f"    {name:<34} rho {r['rho']:+.3f}   p = {r['p']:.4g}")

    print("\nLive case, paired by question: exact two-sided sign test")
    for model, r in live_sign_test(args.results).items():
        if model == "pooled":
            print(f"  pooled: {r['only_15']} vs {r['only_5']}   p = {r['p']:.4f}")
        else:
            print(f"  {model:<18} silent {r['silent_5']} (5 min) vs {r['silent_15']} (15 min); "
                  f"discordant {r['only_15']} vs {r['only_5']}   p = {r['p']:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
