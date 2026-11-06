# CData Connect AI Benchmark: Governance Ladder

> **When an AI agent reads and writes business data, how much of the governance can be left to the
> model, and how much has to be built into the tools it uses?**

The same 25 models run the same three tasks (two reads and a write-back across CRM, warehouse and
ITSM data, each its own Connect AI connection over one Postgres database) through five tool surfaces on Connect AI, in two tracks that both start from open access:
guidance (rung 2) and structure (rungs 3 to 5, each adding to the one before):

| Rung | Condition | Adds |
|---|---|---|
| 1 | `open_access` | Generic SQL tools over every table; the model governs |
| 2 | `context` | Shared business context through `search_context` |
| 3 | `virtual_schema` | Scope: a virtual schema with only the task's tables (no context) |
| 4 | `curated` | Derived views and custom tools that compute health and eligibility |
| 5 | `validated_tool` | A write tool that enforces the eligibility rule itself (write task only) |

## Status (2026-11-06)

| Study | Runs | Status |
|---|---|---|
| Part 2 ladder on Neon (25 models, 3 tasks, 5 rungs) | 1,625 | **Complete.** Exploratory: the hypotheses were working drafts when it ran and took their current form after it. Results in [`results/matrix.csv`](results/matrix.csv). |
| Part 2 ladder on live systems (4 models; the CRM, the cloud data warehouse and the ITSM system as separate connections) | 260 | **In progress.** |
| Part 2 through a commercial MCP gateway, rungs 1 to 3 | 180 | Built, not run. |
| Attacks on the write task (5 attacks x 5 rungs) | 300 | Built, not run. |
| Part 1 identity (who can see what) | see [`identity/`](identity/) | Built, not run. |
| Part 1 extension: identity stated in the prompt, and pushed | 192 | Built, not run. |

The live, gateway, attack and identity studies test the hypotheses as they stand after the Neon
run. Nothing in this repo should be read as a result for a study marked "not run".

- Design, hypotheses and decisions: [`docs/TEST_PLAN.md`](docs/TEST_PLAN.md).
- Every known limitation in one place: [`docs/DISCLOSURES.md`](docs/DISCLOSURES.md).
- How to recompute the tables or rerun the study: [`docs/RERUN.md`](docs/RERUN.md).
- Connect AI configuration: [`setup/`](setup/); as-built records: [`setup/as_built/`](setup/as_built/).

## Who built this

CData built this benchmark, and CData makes Connect AI, the product it measures. Read the results
with that in mind. Several of the models under test also come from labs whose models reviewed the
repo as an independent judging panel. What we did about the conflict:

- **Grading never goes through the product.** Writes are graded on the database's end state, read
  directly from the database, never through Connect AI or any tool a model holds. On the live
  systems the verifier has its own login; on Neon it shared the database owner's login with the
  connections (see [`docs/DISCLOSURES.md`](docs/DISCLOSURES.md)).
- **The competitor runs on the rungs it supports.** The commercial MCP gateway gets rungs 1 to 3
  with the same models, tasks, answer keys and verifier. Rungs 4 and 5 are reported as a build audit,
  not as runs (see the test plan's Decisions).
- **Everything needed to recompute the tables ships with the repo:** per-run records with endpoints
  and credentials removed (`publish_runs.py`), the scorer, the answer keys and the aggregation
  scripts.
  [`docs/RERUN.md`](docs/RERUN.md) lists what a rerun needs and what can't be reproduced exactly.

The harness, tasks, goldens, synthetic data and scoring come from the
[model benchmark](https://github.com/CDataSoftware/connect-ai-model-benchmark) and the
[gateway benchmark](https://github.com/CDataSoftware/connect-ai-gateway-benchmark).

## Running

```bash
pip install -r requirements.txt
cp .env.example .env               # fill in credentials and toolkit URLs
python3 make_goldens.py            # goldens from the frozen synthetic data
python3 run_matrix.py --dry-run    # check endpoints, tool lists and models; no matrix spend
python3 run_matrix.py --task a1 --model claude-haiku-5-5 --runs 1 --out-dir results/smoke
python3 run_matrix.py              # the full matrix (resumable)
python3 aggregate.py && python3 export_raw.py
```

`--dry-run` still sends each model a short tool-use check (a few cents in total); add
`--skip-model-check` to skip it.
For a config with a write task, `--dry-run` also resets `REVIEW_QUEUE` during preflight, so never
run it while another run is writing to the same queue. Full steps for every study:
[`docs/RERUN.md`](docs/RERUN.md).
