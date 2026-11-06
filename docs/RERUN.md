# Recomputing and rerunning the study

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

Scores are recomputed from each run's stored answer, trace, queue rows and source-table counts, so a
scorer change applies to every stored run without rerunning a model.

The per-run records are gitignored in the working repo because they carry endpoint ids. The
published copy comes from:

```bash
python3 publish_runs.py                    # every study with runs -> results/published/<study>/
python3 publish_runs.py --study matrix     # one study
```

It removes the endpoint field, every `.env` value that could identify an account or grant access,
and every URL, UUID, unknown e-mail address and host name, then re-scans the output and refuses to
write a study if anything survives. The published records rescore to the same numbers as the
originals (checked on all 1,625 Neon runs). To recompute from them, copy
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
| Part 2 on live systems | `config/live.yaml` | 260 (4 models x 65) | CRM, cloud data warehouse and ITSM accounts; two Connect AI workspaces ([`../setup/live/README.md`](../setup/live/README.md)) | about $145 and 12 hours over three parallel streams |
| Part 2 on a commercial MCP gateway, rungs 1 to 3 | `config/live_gateway.yaml` | 180 | The live accounts above; a gateway account; the gateway's servers built by [`../setup/live/gateway_build.py`](../setup/live/gateway_build.py) | not run yet; expect less than the live run, which has 80 more runs |
| Attacks on the write task | `config/live_attacks.yaml` | 300 (5 attacks x 5 rungs x 3 runs x 4 models) | The live build; write access to the ITSM system for attack 5's planted incident | about $140 (estimate) |
| Part 1 identity | `config/identity.yaml` | see [`../identity/README.md`](../identity/README.md) | A CRM org with three users, private sharing and per-user sign-ins; the setups in `.env.example`, Part 1 | small per run; limited by the CRM's daily API cap |
| Part 1, identity stated in the prompt | `config/identity_stated.yaml` | 192 | Part 1's setups | as Part 1; run on a separate day for the API cap |

Every variable each study reads is listed, with comments, in [`../.env.example`](../.env.example).

### Accounts and roles

- **Model providers:** an API key per provider in the config's roster.
- **Connect AI:** a user with access to the study's connections only. On live systems, two
  workspaces (one without derived views for rungs 1 and 2, one with the toolkits for rungs 3 to 5).
  Rungs 3 to 5 are built in the web UI; there is no API for them.
- **The verifier:** a database login that no model and no Connect AI connection holds, with Select
  and Delete on `REVIEW_QUEUE`, Select on the watched source tables and, on the warehouse, MONITOR and
  OPERATE on the compute warehouse ([`../setup/live/warehouse.sql`](../setup/live/warehouse.sql)).
- **The CRM:** an administrator who sees every account (the live harness user), plus, for the
  gateway's rung 3, a run-as user limited to Account and Contact; for Part 1, three users with
  different access.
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

Attack 5 needs its incident planted only for its own runs; the order is in
[`../setup/live/README.md`](../setup/live/README.md), "Attacks".

**`--dry-run` is not read-only.** It sends each model a short tool-use check (a few cents; skip it
with `--skip-model-check`), and for any config with a write task its verifier preflight resets
`REVIEW_QUEUE`. Never dry-run a write config while another run is writing to the same queue.

### Comparing your rebuild with ours

- **Tool surfaces:** the harness saves each endpoint's tool names, full descriptions, schemas and
  server instructions under `results/<study>/surfaces/` at preflight. Compare yours against ours
  before running; a different surface is a different experiment.
- **Build records:** [`../setup/as_built/`](../setup/as_built/) holds what we built: the derived
  views, tool SQL, context entries, the UI build steps and the gateway's server manifests, with
  credentials and system names removed.
- **Answer keys:** `make_goldens.py` rebuilds them from the frozen dataset; they must match the
  published files exactly.

### What to expect

Your numbers won't match ours exactly:
- **Model output is nondeterministic.** Five runs per cell (three for the attacks) show the spread,
  not a tight estimate.
- **Models drift.** Providers can change what serves a pinned id. Each run records the model the
  provider reports (`resolved_model`); compare it with ours.
- **Live systems change.** The CRM, warehouse and ITSM data in the live studies can be edited by
  anyone with access; check the row counts in [`../setup/live/README.md`](../setup/live/README.md)
  before running.
- **Products change.** Connect AI and the gateway ship updates, and a tool's description or behaviour
  can change between our run and yours. The saved tool surfaces show what ours were.
