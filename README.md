# AIRS-Bench: silent failures in AI agents caused by bad data

Code, data and tools for the master's thesis
**"The Methods for Assessing the Effect of Selected Data Infrastructure Faults on Silent
Failures in Agentic AI Systems"**, Shamsiddin Khamidov, M.Sc. Software Engineering
(Data Software Engineering and AI), IT Park University with EPAM School of Digital
Engineering. Defended on 14 December 2026.

## The problem

An AI agent can give an answer that is well formatted, confident, and wrong, and nothing
in the output tells you. This thesis calls that a **silent failure**. Very often the
model is not the cause: the data it was handed was out of date, arrived late, changed
shape on the way, or lost the context that explains what its fields mean.

This project measures how much each of those data faults causes silent failures, and
ships a tool, **`airs`**, that checks the data *before* it reaches the model.

## How it was studied

The agent is treated as a **measuring instrument, not the subject**. The model, prompt,
temperature, questions and scoring stay fixed; only the data pipeline changes. Every
fault condition sees exactly the same questions at the same moments (a paired design),
so any difference in the answers comes from the data.

| Fault injected | What it means |
|---|---|
| **Freshness** | the agent reads an older copy of the data |
| **Latency** | the data is correct but arrives late |
| **Schema drift** | fields are renamed, retyped or dropped on the way |
| **Semantic stripping** | the context that explains what fields mean is removed |

Two tasks: **retrieval** (find the right product in a 20,000-item Amazon catalog that
changes while the agent reads it, from the Amazon Shopping Queries dataset) and
**classification** (predict whether a US flight is delayed, 30,000 flights from
BTS, January to March 2024). In total: **327 runs, about 27,600 agent decisions,
4 models** (gpt-4o-mini, Claude Haiku 4.5, Llama 3.1 8B, Qwen 2.5 14B), for $6.20 of
API spend. A live case study then replayed a real public feed: 1,517 Vélib' bike
stations in Paris recorded for 3 hours, with two real caches in front of it.

## What was found

![Freshness lowers accuracy without impairing the agent; drift and stripping impair it](docs/figures/fig4_2_flip_partition.png)

1. **Stale data moves the answer; damaged data breaks the reasoning.** Severe schema
   drift cost about 16 accuracy points and semantic stripping about 12. Stale data cost
   7.5 points, but on questions whose correct answer had not changed, only 0.3: the
   agent reasoned fine, the world had moved on. Late but correct data cost nothing.
2. **The same two faults hurt every model.** Schema drift and semantic stripping raise
   the odds of a silent failure by 2 to almost 5 times on all four models, and the
   ranking of faults agrees across models (Kendall τ = 0.762).
3. **The agent does not notice.** On retrieval, its own confidence separates right from
   wrong answers no better than a coin flip (AUC 0.501). Offered a chance to re-read the data, it
   took it 0 times in 1,800. Protection has to sit outside the model.
4. **The pipeline can be scored before any agent runs.** AIRS rates delivered records
   from 0 to 100 using telemetry only, and beats the agent's own confidence on retrieval
   (0.580 vs 0.501), though not on classification, so it should be calibrated per source.
5. **Re-read before you refuse.** On 443 stale questions, refusing stale batches stopped
   57 silent failures but threw away 374 correct answers; re-reading the stale records
   stopped 43, lost 7 and gained 42.
6. **It holds on a live feed.** On the Vélib' feed the 15-minute cache changed the right
   answer on 11.0% of questions against 5.7% for the 5-minute cache. Every question that
   failed silently on only one of the two caches failed on the slower one (7 to 0), and
   the verifier traced 17 of the 19 silent failures to the pipeline or the model.

The honest limit: about three quarters of silent failures happen even on fault-free
data. A data gate can remove the share the pipeline causes, not the rest.

**The takeaway: keep the data right before it reaches the model. Check it early,
re-read what is stale, stop what is damaged.**

## The tool: `airs`

None of these commands needs an API key. `probe`, `gate` and `sources` never call a model.

```bash
git clone https://github.com/Shammyhero/airs-bench.git
cd airs-bench
python3 -m venv .venv && source .venv/bin/activate
pip install .
```

**Score a batch** of records as your pipeline delivers them, against the same records
at the source:

```bash
airs probe --records examples/probe/degraded.jsonl \
           --source  examples/probe/source.jsonl --task retrieval
```

```
  dimension           score   weight   evidence
  freshness            15.4    12.9%   mean age 6.50s over 60 of 60 records
  latency              27.8     0.0%   mean 1800ms over 60 of 60 records
  consistency          23.2    70.2%   60 of 60 records matched by id
  semantic             20.4    16.9%   context present on 36 of 60 records

  AIRS 21.7/100   AT RISK   (expect elevated silent failure on this pipeline)
```

**Gate a batch** against a declared policy. Exit code 1 means refused, so it drops
straight into a CI job or a pipeline step:

```bash
airs gate --records examples/probe/degraded.jsonl \
          --source  examples/probe/source.jsonl --policy examples/gate/retrieval.json
#  ✗ min_dimension.consistency: consistency is 23.2, floor is 90
#  REFUSED — the agent was not asked.
```

**Use it from Python**, in front of your own agent:

```python
from pathlib import Path
from airsbench.gate import Controller, Policy
from airsbench.probe import DEFAULT_WEIGHTS, load_records, load_weights, score

delivered = load_records(Path("examples/probe/degraded.jsonl"))  # what the agent would read
upstream = load_records(Path("examples/probe/source.jsonl"))     # the same records at the source

report = score(delivered, upstream, task="retrieval")
print(f"AIRS {report['airs']:.1f}/100  {report['band']}")

weights, _ = load_weights(DEFAULT_WEIGHTS, "retrieval")
gate = Controller(Policy.load("examples/gate/retrieval.json"), weights)
verdict = gate.evaluate(delivered, upstream)
if verdict.admitted:
    ...  # now call the agent
else:
    for v in verdict.violations:
        print("refused:", v.detail)
```

**More commands:**

| Command | What it does |
|---|---|
| `airs serve` | local web console and API on 127.0.0.1:8000 (from a clone, run `make web` first; needs Node) |
| `airs sources` | declared read-only sources: JSONL, CSV, Parquet, SQLite, DuckDB, HTTP, plus bundled demo sources |
| `airs analyst ask` | ask a question, re-check the answer against the source of truth, and label every wrong answer: *answer key moved*, *corrupted in transit*, or *agent impairment* |
| `airs manifest` | record what a source's fields mean; semantic readiness stays `UNMEASURED` until a person reviews it |

`airs analyst` uses a local model through Ollama for free, or a hosted model
(OpenAI, Anthropic, Gemini) with a spend cap checked before every call. A dimension the
tool cannot measure is reported as `UNMEASURED`, never as 100. More examples:
[`examples/probe/`](examples/probe/) and [`examples/gate/`](examples/gate/).

`airs` is not on PyPI yet; install it from this repository as shown above.

## Reproducing the results

Every number above is derived from the run artifacts committed in
[`results/runs/`](results/runs/). Re-running the analyses is free and needs no API key.
Some of them read the source datasets, which are not committed (about 175 MB), so
download those once first:

```bash
make setup        # virtual environment + development install
make test         # 977 tests
.venv/bin/pip install -e ".[data]"
make data-ecommerce data-airline   # download and prepare the datasets
make figures      # regenerate every figure into docs/figures/
python -m airsbench.analysis.flip_partition          # result 1
python -m airsbench.analysis.model_comparison        # result 2
python -m airsbench.analysis.airs_calibration        # result 4
python -m airsbench.gate.replay --task retrieval --refetch   # result 5
python -m airsbench.analysis.livecase                # result 6
```

To use the exact package versions behind the published results (Python 3.13):

```bash
python3.13 -m venv .venv
.venv/bin/pip install -r requirements-lock.txt
.venv/bin/pip install -e . --no-deps
```

Re-running the experiments themselves calls paid models. Every paid command takes
`--max-cost` and should be run with `--dry-run` first to see the estimate:

```bash
python -m airsbench.runner.run --main --n-queries 80 --dry-run
```

## Repository map

```
src/agentic_faults/      the four fault injectors and their verification (standard library only)
src/airsbench/airs/      AIRS: dimension definitions, calculator, calibrated weights
src/airsbench/agents/    the LLM client, prompts, retrieval and classification agents
src/airsbench/pipelines/ the catalog "time machine" that serves historical values
src/airsbench/runner/    the experiment grid, execution, scoring, cost guard
src/airsbench/analysis/  one module per research question, all free to re-run
src/airsbench/gate/      admission control and offline policy replay
src/airsbench/analyst/   the Analyst: answers, verifier, failure attribution, spend caps
src/airsbench/sources/   declared data sources and the semantic manifest
src/airsbench/server/    the `airs serve` API
src/airsbench/livecase/  the live Vélib' case study (recorder and replay)
demo/                    web console source (Next.js)
docs/                    methodology, literature review, findings, figures
examples/                sample records and policies for `airs probe` and `airs gate`
results/runs/            327 run artifacts: the evidence behind every number
results/livecase/        the recorded live feed
tests/                   977 tests, including the design invariants
infra_unused/            the original Kafka/Airflow/Postgres stack, used by no result
```

## Further reading

| Document | Contents |
|---|---|
| [`docs/chapter3_methodology.md`](docs/chapter3_methodology.md) | the methodology as implemented |
| [`docs/research_questions_v2.md`](docs/research_questions_v2.md) | research questions, hypotheses and statistics plan |
| [`docs/literature_review.md`](docs/literature_review.md) | literature review and the research gap |
| [`docs/related_work_positioning.md`](docs/related_work_positioning.md) | how this differs from the nearest papers |
| [`CLAUDE.md`](CLAUDE.md) | the design invariants, each pinned by a test |

Findings, one document each:
[flip partition](docs/flip_partition_findings.md) ·
[freshness sweep](docs/freshness_sweep_findings.md) ·
[statistical analysis](docs/statistical_analysis_findings.md) ·
[cross-model](docs/cross_model_findings.md) ·
[AIRS calibration](docs/airs_calibration_findings.md) ·
[detectability](docs/detectability_findings.md) ·
[the gate](docs/gate_findings.md) ·
[re-read vs refuse](docs/refetch_findings.md) ·
[fault interaction](docs/interaction_findings.md) ·
[live case study](docs/live_case_study_findings.md) ·
[curve sensitivity](docs/sensitivity_findings.md) ·
[silent-failure definition](docs/silent_definition_findings.md) ·
[query fragility](docs/fragility_findings.md) ·
[statistical power](docs/power_findings.md) ·
[verifier agreement](docs/verifier_agreement_findings.md)

## Citation

```bibtex
@mastersthesis{khamidov2026airs,
  author = {Khamidov, Shamsiddin},
  title  = {The Methods for Assessing the Effect of Selected Data Infrastructure Faults
            on Silent Failures in Agentic AI Systems},
  school = {IT Park University},
  year   = {2026},
  url    = {https://github.com/Shammyhero/airs-bench}
}
```

## License

[MIT](LICENSE). The live case study recording in `results/livecase/` comes from Vélib'
Métropole open data under the Licence Ouverte (see its README).
