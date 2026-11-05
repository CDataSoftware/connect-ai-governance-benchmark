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

Status: **in design**, no runs yet. See [`docs/TEST_PLAN.md`](docs/TEST_PLAN.md) for the design,
prior evidence and open decisions, and [`setup/`](setup/) for the Connect AI configuration.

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
