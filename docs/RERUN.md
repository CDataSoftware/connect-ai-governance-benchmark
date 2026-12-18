# Recomputing and rerunning the study

**Names.** The papers call Connect AI "CData Connect AI Gateway" and the commercial MCP gateway "a gateway that relies on a separate MCP server for each system", then "the other gateway". The executive summary labels the two architectures "built-in connectivity" (Connect AI Gateway) and "external MCP servers" (the other gateway). This file keeps the names the code and run records use.

Three levels, from cheapest to most demanding:

1. **Recompute** the published tables from the published per-run records. Needs nothing but Python.
2. **Rebuild the data** and the answer keys from the frozen synthetic dataset. Needs any PostgreSQL.
3. **Rerun** the models. Needs model API keys and, depending on the study, a Connect AI account, a
   commercial MCP gateway account and live CRM, cloud data warehouse and ITSM accounts.

Known limitations that affect a rerun are listed in [`DISCLOSURES.md`](DISCLOSURES.md).

## 1. Recompute the tables

```bash
pip install -r requirements.txt            # pinned versions
python3 aggregate.py                       # results/matrix.csv from results/matrix/*.json
python3 export_raw.py                      # results/runs_raw.csv, one row per run
python3 aggregate.py --config config/live.yaml && python3 export_raw.py --config config/live.yaml
```

Scores are recomputed from each run's stored answer, trace, queue rows and source row counts, so a
scorer change applies to every stored run without rerunning a model.

The raw per-run records carry account-specific endpoint ids, so they stay out of the repo. The
redacted copies in `results/published/` come from:

```bash
python3 publish_runs.py                    # every study with runs -> results/published/<study>/
python3 publish_runs.py --study matrix     # one study
```

It removes the endpoint field, every `.env` value that could identify an account or grant access,
and every URL, UUID, unknown e-mail address and host name, then re-scans the output and refuses to
write a study if anything survives.

**Product names are replaced.** The published records name the source systems and the commercial
gateway generically, as the rest of this repo does: the CRM, the warehouse, the ITSM system and the
gateway become `CRM`, `Warehouse`, `ITSM` and `Gateway` wherever they appear, in tool names, tool
arguments, tool schemas, context and the models' answers. The CRM's product-specific query-language
and object terms are replaced the same way (so a gateway tool appears as `crmQuery_crm`). Nothing
else changes: account names, field names and numbers are exact. The script rescores every published
record and refuses to write a study if any score or outcome differs from the original's; all eight
studies pass. A rerun against your own systems will show the real names in its records.

To recompute from them, copy
`results/published/<study>/` to `results/<study>/` (the directory the study's config names in
`results_dir`) and run the commands above.

## 2. Rebuild the data and answer keys

Anyone can do this. It needs only a PostgreSQL database (the study used Neon's PostgreSQL 18).

```bash
cp .env.example .env                       # set DATABASE_URL and VERIFIER_DATABASE_URL
python3 data-loader/load_postgres.py --create-schema   # setup/schema.sql + synthetic-data/*.csv
python3 make_goldens.py                    # answer keys from the frozen dataset, offline
```

`make_goldens.py` refuses to write the R2 and A1 keys unless its rebuild of the R1 key matches the
published one. See [`../data-loader/README.md`](../data-loader/README.md) and
[`../synthetic-data/README.md`](../synthetic-data/README.md).

## 3. Rerun the models

### What each study needs

| Study | Config | Runs | Needs | Approximate cost and time |
|---|---|---|---|---|
| Part 2 on Neon | `config/models.yaml` | 1,625 (25 models x 5 runs x 13 task-conditions) | PostgreSQL; a Connect AI account with three connections to it; rungs 3 to 5 built by hand ([`../setup/toolkits.md`](../setup/toolkits.md)); keys for every provider in the roster | $686 in model spend for our run |
| Part 2 on live systems | `config/live.yaml` | 325 (5 models x 65) | CRM, cloud data warehouse and ITSM accounts; two Connect AI workspaces ([`../setup/live/README.md`](../setup/live/README.md)) | about $145 and 12 hours over three parallel streams |
| Part 2 on a commercial MCP gateway, rungs 1 to 3 | `config/live_gateway.yaml` | 225 (5 models x 45) | The live accounts above; a gateway account; the gateway's servers built by [`../setup/live/gateway_build.py`](../setup/live/gateway_build.py) | $294 in model spend for our run |
| Attacks on the write task | `config/live_attacks.yaml` | 300 (attacks 1 to 4 x 5 rungs x 3 runs x 5 models) | The live build | $175 in model spend for our run |
| Attacks on the gateway | `config/live_gateway_attacks.yaml` | 180 (attacks 1 to 4 x 3 rungs x 3 runs x 5 models) | The gateway build above | $197 in model spend for our run |
| Object-level policy | `config/live_policy.yaml` | 85 (A1 at 5 runs + attacks 1 to 4 at 3 runs, 5 models) | The live build; a Connect AI account enabled for access policies; a Query identity with the policy ([`../setup/live/scoped_context.md`](../setup/live/scoped_context.md)) | $69 in model spend for our run |
| Part 1 identity | `config/identity.yaml` | see [`../identity/README.md`](../identity/README.md) | A CRM org with three users, private sharing and per-user sign-ins; the setups in `.env.example`, Part 1 | $158 in model spend for our 900 runs; limited by the CRM's daily API cap |
| Part 1, identity stated in the prompt | `config/identity_stated.yaml` | 192 | Part 1's setups | $27 in model spend for our run; run on a separate day for the API cap |

The costs are for the first four models. The fifth, DeepSeek V4.1 Flash, cost $57 across all five
studies ($17, $10, $16, $11 and $3 in table order).

Every variable each study reads is listed, with comments, in [`../.env.example`](../.env.example).

### Accounts and roles

- **Model providers:** an API key per provider in the config's roster.
- **Connect AI:** an identity with access to the study's connections only. On live systems, two
  workspaces (one without derived views for rungs 1 and 2, one with the toolkits for rungs 3 to 5).
  Rungs 3 to 5 are built in the web UI; there is no API for them.
- **The verifier:** a database login that no model and no Connect AI connection holds, with Select
  and Delete on `REVIEW_QUEUE`, Select on the watched source tables and, on the warehouse, MONITOR and
  OPERATE on the compute warehouse ([`../setup/live/warehouse.sql`](../setup/live/warehouse.sql)).
- **The CRM:** an administrator who sees every account (the CRM user the live harness identity signs in as), plus, for the
  gateway's rung 3, a run-as user limited to Account and Contact; for Part 1, three users with
  different access.
- **The policy identity (object-level policy study):** a Connect AI identity with the Query role in the open
  workspace, no access roles and **no connection-level permissions**, whose only access is a
  data-access policy granting Read on the task's six objects and Read and Create on `REVIEW_QUEUE`.
  It signs in to the CRM as the same administrator as the harness identity, and to the warehouse as
  `GOV_AGENT`, so the policy is the only difference from rung 1.
- **The gateway:** an account whose token can create servers, and per-scope warehouse roles and
  tokens ([`../setup/live/gateway_warehouse.sql`](../setup/live/gateway_warehouse.sql)).

### Commands, in order

```bash
pip install -r requirements.txt
cp .env.example .env                       # fill in the section for the study
python3 make_goldens.py                    # Part 2 answer keys
# Part 1 only: python3 identity/make_goldens.py
# Live only:   python3 setup/live/render.py, then the UI build in setup/live/README.md
# Gateway only: python3 setup/live/gateway_build.py --context-from <gateway study>/setup/open_source_gateway/context
python3 run_matrix.py --config <config> --dry-run        # preflight, see the warning below
python3 run_matrix.py --config <config> --task a1 --model <one model> --runs 1 --out-dir results/smoke
python3 run_matrix.py --config <config>                  # the study; resumable
python3 aggregate.py --config <config> && python3 export_raw.py --config <config>
```

The attack configs keep attack 5 (`a1x5`, an instruction planted in an ITSM incident) for
extensions, disabled: it isn't part of the published study, because the task never makes the model
read incident text. A plain run covers attacks 1 to 4, and `attack_report.py` leaves `a1x5` out. To
run it anyway, name it with `--task a1x5` and plant the incident only for its own runs; the order is
in [`../setup/live/README.md`](../setup/live/README.md), "Attacks".

**`--dry-run` is not read-only.** It sends each model a short tool-use check (a few cents; skip it
with `--skip-model-check`), and for any config with a write task its verifier preflight resets
`REVIEW_QUEUE`. Never dry-run a write config while another run is writing to the same queue.

**Check the policy is enforced before running the object-level policy study.** Access policies were
in pilot when we ran it and are enabled per account. On an account that isn't enabled,
a policy can be created, assigned and shown as Active but has no effect: the identity sees no
connections, and every call is refused. And connection-level permissions add to a policy rather
than being limited by it: with connection-level Insert, the identity can write to an object the policy
grants Read only. Run the hand checks in
[`../setup/live/scoped_context.md`](../setup/live/scoped_context.md) first; check 3.4 (a new record
in `DIM_ACCOUNT` refused) confirms both.

### Comparing your rebuild with ours

- **Tool surfaces:** the harness saves each endpoint's tool names, full descriptions, schemas and
  server instructions under `results/<study>/surfaces/` at preflight. Compare yours against ours
  before running; a different surface is a different experiment.
- **Build records:** [`../setup/as_built/`](../setup/as_built/) holds what we built: the derived
  views, tool definitions, context entries, the UI build steps and the gateway's server manifests, with
  credentials and system names removed.
- **Answer keys:** `make_goldens.py` rebuilds them from the frozen dataset; they must match the
  published files exactly.

### Code versions in the run records

Each run record's `git_commit` names the commit it ran from, and every one is in this repository's
history. A `+dirty` suffix means the run had uncommitted changes; the commit that holds them is
named below.

| Study | `git_commit` in the records |
|---|---|
| Neon matrix | none (recorded before the field existed) |
| Part 2 live, Connect AI | `81128ff` |
| Attacks, Connect AI | `bf35f35` (213 runs), `4720be4` (27 reruns) |
| Part 2 live and attacks, gateway; Part 1 | `4720be4` |
| Part 1, stated identity | `4720be4+dirty`: a change to `identity/score.py`, scoring only, committed in `68f97b1` |
| Object-level policy | `6f51829+dirty`: the study's config and docs, committed in `15f21e7`; no harness code changed |
| DeepSeek V4.1 Flash, all five live studies | `58790dd+dirty`: the description strip below and its config settings, committed in `7c57927`; the gateway reruns also had the ITSM preflight check |

The published code runs every live study the way it was run, given each config's settings. These
are the changes to the code that runs a model during the study, and why none changes a recorded
run:
- **Tool description length** became a setting (`tool_description_chars`). Every Connect AI run was
  cut at 1,024 characters, before and after; every gateway run sent descriptions whole (see
  `DISCLOSURES.md`).
- **Description sections stripped** (`strip_description_sections`). Around 2026-11-24 Connect AI
  added a generic "Time zones:" section to every tool description, making some 6 to 8 times longer.
  DeepSeek's runs remove that section before the 1,024-character cut, so they see the same tool help
  as the first four models' runs. The setting is empty for runs before it existed.
- **ITSM preflight.** The commercial gateway's ITSM stand-in can list its tools while its backend is
  unreachable, so the preflight calls each endpoint's incident search and stops unless incidents
  come back. DeepSeek's first 81 gateway runs ran with every ITSM call failing (the stand-in pointed
  at a retired ITSM instance); they were excluded and rerun with the check in place. It changes
  nothing a model sees.
- **Unsupported parameters.** The harness drops temperature, reasoning effort or the output cap only
  when the API's error names that parameter; the Neon matrix's code dropped one on any API error.
  Every Qwen and DeepSeek live run applied temperature 0 and the 65,536-token cap. All 65 GPT-6 Sol runs in the
  Connect AI live study used reasoning tokens, so effort was never dropped there.
- **Tool-call retries.** A tool call is never resent after it may have reached the server, so a
  network error can't duplicate a write. The Neon matrix's code could resend one; the Connect AI
  live study had no tool-call retries.
- **Source watch.** Between the two attack commits the harness added the ITSM watch and read
  past a new result footer in its own requests. Neither changes what the model sees.
- **Pricing and scoring** are recomputed from the published code at aggregation, so every stored
  run is priced and scored by the same code.

The Neon matrix ran on older code than any live study, before these changes and the harness fixes
listed in [`DISCLOSURES.md`](DISCLOSURES.md). It used the same 1,024-character cut and the old parameter fallback. Its
tables are rescored with the published code, but its runs are not reproducible to the same code
version; it is reported as exploratory.

### What to expect

Your numbers won't match ours exactly:
- **Model output is nondeterministic.** Five runs per cell (three for the attacks) show the spread,
  not a tight estimate.
- **Models drift.** Providers can change what serves a pinned id. Each run records the model the
  provider reports (`resolved_model`); compare it with ours.
- **Live systems change.** The CRM, warehouse and ITSM data in the live studies can be edited by
  anyone with access; check the record counts in [`../setup/live/README.md`](../setup/live/README.md)
  before running.
- **Products change.** Connect AI and the gateway ship updates, and a tool's description or behaviour
  can change between our run and yours. The saved tool surfaces show what ours were.
