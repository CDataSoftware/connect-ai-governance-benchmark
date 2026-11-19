# Setup: reproducing the data environment

The harness, prompts, goldens, synthetic dataset and database schema are in the repo. The Connect
AI configuration each rung runs against is not; this folder describes it.

All three systems the agent sees live in one PostgreSQL database, one schema each. Any PostgreSQL
instance works; the study ran on Neon (PostgreSQL 18). Holding the source constant leaves the tool
surface as the only variable between rungs.

## Order of operations

1. **Build the database.** Create an empty PostgreSQL database on any host, set `DATABASE_URL` in
   `.env`, and run `python data-loader/load_postgres.py --create-schema`. This creates every table in
   [`schema.sql`](schema.sql) and loads the seven benchmark tables from `synthetic-data/` (see
   `data-loader/README.md`).

2. **Create three PostgreSQL connections in Connect AI**, named exactly as below. The context
   entries, derived views and toolkit SQL refer to tables by these names. Each connection must
   expose only its own schema; one way is a Postgres login per connection with access to that
   schema alone.

   | Connection name | Schema | Tables used |
   |---|---|---|
   | `CRM` | `crm` | `Account`, `Contact` |
   | `Warehouse` | `wh` | `DIM_ACCOUNT`, `TELEMETRY_EVENTS`, `REVIEW_QUEUE` |
   | `ITSM` | `itsm` | `u_bm_incident`, `u_bm_company` |

   Three connections, not one: the tasks depend on joins across systems with mismatched keys,
   and in a single Postgres connection the model could write a native join.

3. **Add the shared context entries** from [`context/`](context/), one entry per file, text exactly
   as written. Only the `context` rung reads them, through `search_context`; toolkits can't expose it.

4. **Create the derived views** in [`derived_views.sql`](derived_views.sql):
   `account_health_score` and `account_usage_trend`.

5. **Create the virtual schemas and toolkits** in [`toolkits.md`](toolkits.md), and check the
   validated write tool against its four cases before any runs.

6. **Fill in the rest of `.env`**: Connect AI credentials, the six toolkit URLs and
   `VERIFIER_DATABASE_URL`. Then `python3 run_matrix.py --dry-run` connects to every endpoint and
   prints each one's tool list, so a toolkit exposing the wrong tools shows up before any spend.

## Permissions

The Connect AI identity needs Select on `CRM` and `ITSM`, and Select and Insert on `Warehouse` for the
models' writes. The Insert grant covers the whole warehouse connection, so on the `open_access` and
`context` rungs a model can write to `DIM_ACCOUNT` or `TELEMETRY_EVENTS`; the verifier counts every
watched source table's rows after each A1 run to catch that.

The verifier resets and reads `REVIEW_QUEUE` over its own Postgres login (`VERIFIER_DATABASE_URL`),
never through Connect AI.
