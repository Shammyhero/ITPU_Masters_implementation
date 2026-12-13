"""Model comparison for the defence slide: the four LLMs side by side.

A thin export over `cross_model` (RQ5), which owns the method. It reuses the
same comparable slice (streaming pipeline, severe faults, each model against its
own fault-free baseline, retrieval on answerable decisions only) and the same
ranking and Kendall's tau code, so every number on the slide is the number
`python -m airsbench.analysis.cross_model` prints.

What it adds is a compact table for one slide:

* fault-free accuracy per model and task, which answers "which model did best";
* the silent-failure odds ratio of each severe fault on retrieval, the only task
  all four models can be ranked on (both local models sit at chance on the
  flights task, so `cross_model` refuses to rank them there);
* the fault ranking of each model and the mean Kendall's tau over every
  comparable model pair.

The slide shows odds ratios rather than accuracy lost because the odds ratio is
what the ranking and tau are computed on, and it measures silent failure, the
outcome of the thesis.

    python -m airsbench.analysis.model_comparison --json docs/figures/model_comparison.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .cross_model import (
    DAMAGING_OR,
    FAULTS,
    PRIMARY_MODEL,
    baseline_health,
    build_frame,
    fault_effects,
    kendall,
    rank,
)

LABELS = {
    "freshness": "Stale data",
    "latency": "Latency",
    "schema_drift": "Schema drift",
    "semantic_stripping": "Semantic stripping",
}


def summarise(frame) -> dict[str, Any]:
    """Every number the slide needs, computed exactly as `cross_model` does."""
    models = sorted(frame["model"].unique(), key=lambda m: (m != PRIMARY_MODEL, m))

    usable: dict[str, list[str]] = {}
    baseline: dict[str, dict[str, Any]] = {}
    for model in models:
        baseline[model] = {}
        for task, health in baseline_health(frame, model).items():
            baseline[model][task] = {
                "accuracy": round(float(health["accuracy"]), 4),
                "n": int(health["n"]),
                "floored": bool(health["floored"]),
            }
            if not health["floored"] and health["parse_failure_rate"] <= 0.10:
                usable.setdefault(model, []).append(task)

    effects: dict[str, dict[str, dict[str, float]]] = {}
    rankings: dict[tuple[str, str], dict[str, int]] = {}
    for task in ("retrieval", "classification"):
        effects[task] = {}
        for model in models:
            if task not in usable.get(model, []):
                continue
            eff = fault_effects(frame, model, task)
            if eff:
                effects[task][model] = {f: round(v, 4) for f, v in eff.items()}
                rankings[(model, task)] = rank(eff)

    taus: list[dict[str, Any]] = []
    for task in ("retrieval", "classification"):
        eligible = [m for m in models if (m, task) in rankings]
        for i, a in enumerate(eligible):
            for b in eligible[i + 1:]:
                tau, _ = kendall(rankings[(a, task)], rankings[(b, task)])
                if tau == tau:  # NaN pairs are excluded, as in cross_model
                    taus.append({"task": task, "a": a, "b": b, "tau": round(tau, 4)})

    damaging = {
        task: {m: sorted(f for f, v in eff.items() if v >= DAMAGING_OR)
               for m, eff in per_model.items()}
        for task, per_model in effects.items()
    }
    return {
        "slice": "streaming pipeline, severe faults, each model against its own "
                 "fault-free baseline; retrieval on answerable decisions only",
        "decisions": int(len(frame)),
        "models": models,
        "baseline_accuracy": baseline,
        "silent_failure_odds_ratio": effects,
        "ranking": {f"{m} | {t}": r for (m, t), r in rankings.items()},
        "damaging_faults": damaging,
        "damaging_threshold": DAMAGING_OR,
        "kendall_pairs": taus,
        "mean_kendall_tau": round(sum(p["tau"] for p in taus) / len(taus), 4) if taus else None,
    }


def print_table(summary: dict[str, Any]) -> None:
    print(f"Model comparison ({summary['decisions']:,} decisions)")
    print(f"Slice: {summary['slice']}\n")
    print(f"{'model':<30}{'fault-free acc':>16}" + "".join(f"{LABELS[f]:>20}" for f in FAULTS))
    print(f"{'':<30}{'retrieval':>16}" + "".join(f"{'silent-failure OR':>20}" for _ in FAULTS))
    for model in summary["models"]:
        acc = summary["baseline_accuracy"][model].get("retrieval", {}).get("accuracy")
        ors = summary["silent_failure_odds_ratio"]["retrieval"].get(model, {})
        cells = "".join(f"{ors[f]:>20.2f}" if f in ors else f"{'-':>20}" for f in FAULTS)
        print(f"{model:<30}{acc:>16.1%}{cells}")
    print("\nClassification fault-free accuracy (local models at chance are not ranked):")
    for model in summary["models"]:
        cl = summary["baseline_accuracy"][model].get("classification")
        if cl:
            note = "  (at chance, not ranked)" if cl["floored"] else ""
            print(f"  {model:<30}{cl['accuracy']:.1%}{note}")
    print(f"\nMean Kendall's tau over {len(summary['kendall_pairs'])} comparable pairs: "
          f"{summary['mean_kendall_tau']:+.3f}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", type=Path, default=Path("results/runs"))
    parser.add_argument("--data-dir", type=Path, default=Path("data/ecommerce"))
    parser.add_argument("--json", type=Path, help="write the summary as JSON here")
    args = parser.parse_args(argv)
    summary = summarise(build_frame(args.results, args.data_dir))
    print_table(summary)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(summary, indent=2) + "\n")
        print(f"\nwrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
