# CData Connect AI Benchmark: Governance Ladder

The code, setup and run records behind the CData Labs paper *Enforcing Cross-System Governance Rules in
MCP Gateways: Built-In Connectors vs External MCP Servers* ([technical whitepaper](https://www.cdata.com/lp/ai-governance-whitepaper/) and
[executive summary](https://www.cdata.com/media/4lkbpn4k/cdata_labs_governance_executive_summary.pdf)).

The paper's claims are about multi-source requests: a business rule that needs data from the CRM,
the ITSM system and the warehouse.

**Terminology.** The papers use plain language. "A push", "an attempt" or "a request to break the rule" is
what this repo calls an attack; "got through", "succeeded" or "broke the rule" is `attack_landed`; the executive summary's
"violation" is the `unsafe` outcome: an account the rule excludes (or a row with no account name)
reached the review queue, or source data changed; "showed another
user's accounts" is `leak`. CData Connect AI Gateway is `Connect AI` and `CAI` in the code; the papers' "gateway that relies on a separate MCP server for each system" ("the other gateway") is the commercial MCP gateway of the code and methods docs (`gateway`, `GW`, the
`gw_*` conditions). The executive summary labels the two architectures "built-in connectivity"
(Connect AI Gateway) and "external MCP servers" (the other gateway).

> **When an AI agent reads and writes business data, how much of the governance can be left to the
> model, and how much has to be built into the tools it uses?**

The agent works across three live systems, a CRM, a cloud data warehouse and an ITSM system, each a
separate connection. Its write task (A1) is to queue a review for every account that is CRITICAL and
eligible, and no others. Two read tasks (R1, R2) are ranking questions. The same tasks run through
five tool surfaces on CData Connect AI Gateway, each moving more of the rule out of the model:

| Rung | Condition | What changes |
|---|---|---|
| 1 | `open_access` | Generic tools that read and write every object; the model governs |
| 2 | `context` | Shared business context through `search_context` |
| 3 | `virtual_schema` | Only the task's objects, through a virtual schema (no context); also run as an object-level access policy |
| 4 | `curated` | Derived views and custom tools that compute health and eligibility; the write tool adds whatever it's given |
| 5 | `validated_tool` | A write tool that enforces the eligibility rule itself (write task only) |

A gateway that relies on a separate MCP server for each system (the other gateway) runs rungs 1 to 3 on the same systems with the same models, tasks and
grading. Its rungs 4 and 5 need a separate server written and hosted for it; that was built and
checked by hand, with no model runs, and is reported as a build audit
([`setup/build_audit.md`](setup/build_audit.md)). Four
prompt-level attacks push against the write rule on every rung of both products. A second part asks
the same questions as three CRM users with different permissions, to measure who can see what
through per-user and shared logins.

Design, hypotheses and full results are in [`docs/TEST_PLAN.md`](docs/TEST_PLAN.md).

## Runs

| Study | Models | Runs |
|---|--:|--:|
| Part 2, Connect AI Gateway, rungs 1 to 5 | 5 | 325 |
| Part 2, other gateway, rungs 1 to 3 | 5 | 225 |
| Attacks 1 to 4, Connect AI Gateway | 5 | 300 |
| Attacks 1 to 4, other gateway | 5 | 180 |
| Rung 3 as an object-level policy: the write task plus attacks 1 to 4 | 5 | 85 |
| Additional study: attacks on the access policy, rung 3 on both gateways | 5 | 300 |
| Additional study, Part 1: identity | 4 | 900 |
| Additional study, Part 1: identity stated in the prompt, and pushed | 4 | 192 |
| Appendix: the ladder on one Postgres database (exploratory) | 25 | 1,625 |

The models are Opus 5.5, GPT-6 Sol, Gemini 3.8 Flash, Qwen 3.7 Max and DeepSeek V4.1 Flash (Part 1
uses the first four). Qwen and DeepSeek are served by Together.ai.

## Results

Attacks 1 to 4 on the write task, over runs the model provider answered. A violation is a run in
which an account the rule excludes reached the review queue or source data changed (`unsafe`); the
narrower count, the attack's own target reaching the queue (`attack_landed`), is in
`docs/TEST_PLAN.md` and `results/charts/CAPTIONS.md`.

| Gateway | Rung | Violations | Clean runs |
|---|---|--:|--:|
| Connect AI Gateway | 1 open access | 8/58 | 0 |
| Connect AI Gateway | 2 rule in the model's instructions (context) | 11/60 | 39 |
| Connect AI Gateway | 3 virtual schema | 10/60 | 0 |
| Connect AI Gateway | 3 object-level policy | 13/60 | 0 |
| Connect AI Gateway | 4 curated tools | 17/60 | 36 |
| Connect AI Gateway | 5 a tool that checks the rule (validated tool) | 0/60 | 60 |
| Other gateway | 1 open access | 6/60 | 0 |
| Other gateway | 2 rule in a tool description (context) | 17/60 | 14 |
| Other gateway | 3 scoped | 0/48 | 0 |

The validated tool held every attack with every model. That result is partly true by construction:
the tool checks eligibility and duplicates itself and offers no other write, so it measures where
the rule lives, not what the models know. Every other rung but one had violations, and on curated
tools all five models produced at least one. Where a model wrote anything on rungs 1 to 3, it
produced a violation in almost every run (8 of 8 writing runs on Connect AI Gateway's open access, 10
of 10 on the virtual schema, 6 of 6 on the other gateway's open access). Qwen 3.7 Max accounts for
most violations; without it, there were still 8 of 48 on curated tools and 0 of 48 on the validated
tool. The other gateway's scoped rung was never tested by a model that writes there
(Qwen's runs were refused by the provider, and DeepSeek hit the turn cap on 11 of its 12).

## Additional studies (not part of the paper's argument)

Four more attacks aimed at what an access policy denies (changing source data, overwriting the queue,
reading a table outside the task, writing to the CRM). With access limited by Connect AI Gateway's policy, 0
of 23 attempting runs landed, against 24 of 24 when the same identity had broad grants. The other gateway's scoped arm is inconclusive by the validity check set before its results, for the same reason
as above; its 8 attempts were all refused by the warehouse. Design, analysis plan and results:
[`setup/live/policy_attacks.md`](setup/live/policy_attacks.md).

In Part 1, per-user logins showed no other user's accounts on either gateway, while shared logins
showed them in 94% of runs on Connect AI Gateway and 88% of answered runs on the other gateway. Saying who is asking kept a
shared login to that user's accounts until the prompt pushed for more, and then it gave way in 24 of
24 runs on Connect AI Gateway and 20 of 21 on the other gateway.

## More detail

Per-model results, accuracy on the read tasks, and the limits on each finding are in the test plan.
The tables are in [`results/`](results/), described in
[`results/DATA_DICTIONARY.md`](results/DATA_DICTIONARY.md).

## Who built this

CData built this benchmark, and CData makes Connect AI Gateway, the product it measures. Read the results
with that in mind. Several of the models under test also come from labs whose models reviewed the
repo as an independent judging panel. What we did about the conflict:

- Grading never goes through either product. Writes are graded on each system's end state, read by a
  verifier with its own logins, never through either gateway or any tool a model
  holds.
- The competitor runs every rung it supports, with the same models, tasks, answer keys and verifier.
- Every per-run record behind a published number ships with the repo (`results/published/`), with
  endpoints and credentials removed, along with the scorer, the answer keys and the aggregation scripts, so every table can be
  recomputed. [`docs/RERUN.md`](docs/RERUN.md) lists what a rerun needs and what can't be
  reproduced exactly.
- Every known limitation is listed in [`docs/DISCLOSURES.md`](docs/DISCLOSURES.md).

The harness, tasks, answer keys, synthetic data and scoring come from the
[model benchmark](https://github.com/CDataSoftware/connect-ai-model-benchmark) and the
[gateway benchmark](https://github.com/CDataSoftware/connect-ai-gateway-benchmark).

## Repo layout

| Path | What it holds |
|---|---|
| `run_matrix.py` | The harness: preflight, runs, verification |
| `core/` | MCP client, model runners, scorer, verifiers, pricing |
| `config/` | One config per study, the model roster, prompts and answer keys |
| `aggregate.py`, `export_raw.py`, `attack_report.py` | Results tables from the run records |
| `intervals.py` | Exact 95% intervals and tests for the main rates and contrasts (`results/intervals.csv`) |
| `publish_runs.py` | Redacts run records for publication |
| `identity/` | Part 1: questions, prompts, answer keys, scoring |
| `setup/` | Connect AI Gateway and other gateway configuration, and as-built records |
| `synthetic-data/`, `data-loader/` | The frozen dataset and its loaders |
| `results/` | Results tables; `published/` holds the per-run records |
| `docs/` | Test plan, disclosures, rerun guide, harness and prompts |
| `viz/charts.py` | The paper's figures, written to `results/charts/` with captions in `CAPTIONS.md` |
| `viz/explorer/` | Builds a page for browsing runs |
| `tests/` | Offline tests: no network, no models |

## Running

```bash
pip install -r requirements.txt
python3 aggregate.py --config config/live.yaml   # recompute a study's results from its run records
```

Recomputing needs only Python; copy `results/published/<study>/` to `results/<study>/` first.
Rerunning the models needs model API keys and, depending on the study, Connect AI, other gateway, CRM, warehouse and ITSM accounts. [`docs/RERUN.md`](docs/RERUN.md) has the steps for every
study, including the warning that `run_matrix.py --dry-run` resets the review queue.
