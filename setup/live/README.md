# Part 2 on live systems: build guide

The same ladder, tasks, prompts, goldens and tool definitions as the Neon run, against the live
CRM, ITSM and warehouse. Only names change: connection names, source schemas, and the derived
views' names. [`render.py`](render.py) generates every file that carries those names from the Neon
originals, so the two builds can't drift.

What stays identical to the Neon build ([`../toolkits.md`](../toolkits.md)):
- The data. The live warehouse copies match Neon row for row. The CRM org and the ITSM instance
  were loaded from the same CSVs.
- The rung 3 virtual schema names (`business-data`, `business-data-write`): models see them in the
  tool names.
- Every tool's name, AI instructions, parameters and SQL, apart from the virtual schema names in the
  SQL.

What is new:
- Two dedicated workspaces sharing the same three connections. The Neon run used the account-level
  endpoint, so it saw every connection the harness identity could reach, including one added later for
  other work. A workspace scopes open access to exactly three connections. There are two because
  derived views are scoped to the workspace they're created in, and a workspace's own endpoint lists
  them and runs queries against them (tested: the Neon toolkit workspace's endpoint lists
  `account_health_score` and returns its 450 rows; the account-level endpoint and other workspaces
  can't see it). Rungs 1 and 2 therefore get a workspace with no derived views.
- Per-user CRM and warehouse connections. The harness identity signs in to the CRM as a user who sees the
  whole book (all 1,200 accounts), so the goldens are unchanged.
- The warehouse's own schema, compute warehouse and logins ([`warehouse.sql`](warehouse.sql)). The
  existing `WH_DATA` schema belongs to another benchmark and is never written to.

## Ground rules

The rules in [`../toolkits.md`](../toolkits.md) apply here too:
- Use names exactly as written.
- Copy SQL and descriptions exactly. If the UI rejects something, change as little as possible and
  record the change.
- Leave every toolkit's **Server Instructions** empty.
- Don't edit or delete any existing object, including the Neon run's connections, views,
  virtual schemas and toolkits.

## 1. Warehouse

Run [`warehouse.sql`](warehouse.sql) as an account administrator, after replacing its two
placeholders:
- `<GOV_AGENT_PASSWORD>`: any strong password. It's used only to sign in once through the
  connection's OAuth window.
- `<GOV_VERIFIER_PUBLIC_KEY>`: the public half of a new key pair. The private half goes in `.env`
  as `WH_VERIFIER_PKEY_BLOB` / `WH_VERIFIER_PKEY_PASSWORD`.

Then run the checks at the end of the file.

## 2. Workspaces and connections

Create two workspaces, each holding exactly the same three connections:

| Workspace | Holds | Serves |
|---|---|---|
| `Governance Live - Open` | The three connections and the context entries (part 3). Nothing else: no derived views, virtual schemas or toolkits. | Rungs 1 and 2, through its own endpoint (`LIVE_CONNECT_AI_MCP_URL`) |
| `Governance Live` | The three connections, the derived views, virtual schemas and toolkits (parts 4 to 6) | Rungs 3 to 5, through its toolkits |

Never create a derived view in `Governance Live - Open`: its endpoint would list the view to open
access and let models query it.

The connections. The names below are suggestions. Whatever names you use, put them in `.env`
(`LIVE_*_CONN`).

| Connection | Source | Authentication | Harness identity permissions |
|---|---|---|---|
| `CRM_Live` | The CRM org | **Per-user** OAuth. The harness identity signs in as the org's administrator, who sees all 1,200 accounts. | Select |
| `Warehouse_Live` | Database `BENCHMARK_WH`, schema `GOVERNANCE`, compute warehouse `GOVERNANCE_WH` | **Per-user** OAuth through the `CONNECT_AI_IDENTITY` integration, scope `session:role:GOV_AGENT`. Sign in as `GOV_AGENT`. | Select, Insert |
| `ITSM_Live` | The ITSM developer instance | **Shared** login: the instance's integration user (`ITSM_USER`) | Select |

- **The ITSM login** (`ITSM_USER`, also used by the data loader, the verifier and the gateway's ITSM
  stand-in) must be able to sign in to the instance's REST API with a password. Newer developer
  instances refuse basic authentication unless the user has the `snc_basic_auth_api_access` role, and
  the instance administrator usually has multi-factor sign-in, which blocks it too. Use a dedicated API
  user with the admin role plus `snc_basic_auth_api_access`, not the administrator. A replaced instance
  needs the same user, the data reloaded (`data-loader/load_itsm_instance.py`), and the new URL and
  password in `.env` and in the stand-in's settings (below).
- **The harness identity** (`CDATA_EMAIL`) gets these three connections in both workspaces and nothing
  else in them.
- **Warehouse Insert:** the connection-level grant covers the whole connection, as on Neon. That
  is deliberate: see hypothesis 4 in [`../../docs/TEST_PLAN.md`](../../docs/TEST_PLAN.md).
- **Names:** `.env` already holds the expected connection names, schemas and driver names
  (`LIVE_*`), and the build files below were rendered from them. Once the connections exist,
  compare each one's name, the schema it shows in Explorer, and its driver name with `.env`. If any
  differ, fix `.env` and rerun:

```
python3 setup/live/render.py
```

`render.py` writes these files, which parts 3 to 6 use. They're gitignored because they carry the
source systems' real names, so they exist only on a machine where `render.py` has run:

| File | Used in |
|---|---|
| [`build/context/*.md`](build/context/) | Part 3, context entries |
| [`build/derived_views.sql`](build/derived_views.sql) | Part 4, derived views |
| [`build/tools.sql`](build/tools.sql) | Part 6, toolkit SQL |

It exits with an error if any Neon name survives.

## 3. Context entries (rung 2)

Add every file in [`build/context/`](build/context/) to the `Governance Live - Open` workspace as a context entry, one
entry per file, text exactly as written, the same way the Neon entries were added
([`../README.md`](../README.md), step 3).

**Check:** call `search_context` on the `Governance Live - Open` endpoint with "account health
score". Only the live entries should come back. If the Neon entries come back too, context isn't
scoped to the workspace. Stop and record it, because the two sets name different tables.

## 4. Derived views

In the `Governance Live` workspace (never the Open one), create the two views in
[`build/derived_views.sql`](build/derived_views.sql), one block per view, separated by the
`-- ── <name> ──` comment lines: `account_health_score_live` and `account_usage_trend_live`. Derived
views are scoped to their workspace, so the Neon names might be accepted, but the suffix keeps the
two builds unambiguous in the UI and in error messages.

**Check:** run these in Explorer.

| Query | Expected |
|---|---|
| `SELECT COUNT(*) FROM account_health_score_live` | 450 |
| `... WHERE Health_Status = 'CRITICAL' AND Review_Eligible = 'ELIGIBLE'` | 21 |
| `SELECT COUNT(*) FROM account_usage_trend_live` | 1200 |
| `... WHERE Usage_Trend = 'DECLINING'` | 452 |

A different count means a live source differs from Neon. Record it and stop; don't adjust the SQL.

## 5. Virtual schemas

The four virtual schemas from [`../toolkits.md`](../toolkits.md), part 2, in the `Governance Live`
workspace, with assets from the live connections:

| Virtual schema | Assets |
|---|---|
| `business-data` | `Account`, `Contact` (`CRM_Live`); `DIM_ACCOUNT`, `TELEMETRY_EVENTS` (`Warehouse_Live`); `u_bm_company`, `u_bm_incident` (`ITSM_Live`) |
| `business-data-write` | Everything in `business-data`, plus `REVIEW_QUEUE` (`Warehouse_Live`) |
| `governance-curated` | Derived views `account_health_score_live`, `account_usage_trend_live`; `Account`, `DIM_ACCOUNT`, `u_bm_company`, `u_bm_incident` |
| `governance-curated-write` | Everything in `governance-curated`, plus `REVIEW_QUEUE` |

- **Aliases:** set each derived view's **Alias** to the Neon name (`account_health_score`,
  `account_usage_trend`). Every other alias equals its table name. The tool SQL then works
  unchanged.
- **If a name is taken:** if the UI refuses a virtual schema name because the Neon one already
  exists, add the suffix `-live` to all four. Set `LIVE_VS_SUFFIX=-live` in `.env`, rerun
  `render.py`, and record it. The rung 3 tool names then differ from Neon's
  (`business_data_live_queryData`), which the paper discloses.
- **Permissions:** as in [`../toolkits.md`](../toolkits.md), part 3: Select on the read schemas,
  Select and Insert on the write schemas.

## 6. Toolkits

The six toolkits from [`../toolkits.md`](../toolkits.md), part 4, in the `Governance Live`
workspace, named `Governance Live - Virtual Schema` and so on.
- **Universal tools, AI instructions and parameters:** exactly as in that guide.
- **SQL:** from [`build/tools.sql`](build/tools.sql). It's identical to the guide's unless `LIVE_VS_SUFFIX` is set.
- **URLs:** put each toolkit's URL in `.env` under its `LIVE_` variable (see the report below).

## 7. Checks

1. **Validated write tool:** the four calls in [`../toolkits.md`](../toolkits.md), part 5, against
   `Governance Live - Validated Write`. Expect 0 / 0 / 1 / 0 rows.
2. **Goldens:** R1, R2 and the A1 eligible set through the live curated toolkits must match
   `config/golden_*.csv` (the harness side does this).
3. **Open access exposes nothing extra:** the matrix preflight (`expect_catalogs` in the live
   config) refuses to start unless the `Governance Live - Open` endpoint lists exactly the three live connections
   and no derived views.

## 8. Report

```
Warehouse SQL run? checks: 1200 / 21003 / 0 / insert ok / WH_DATA refused / delete ok
Open workspace endpoint:       LIVE_CONNECT_AI_MCP_URL=
Connections and schemas:       LIVE_CRM_CONN= / LIVE_CRM_SCHEMA=   LIVE_WH_CONN=   LIVE_ITSM_CONN= / LIVE_ITSM_SCHEMA=
Drivers:                       LIVE_CRM_DRIVER=   LIVE_WH_DRIVER=   LIVE_ITSM_DRIVER=
Context scoped to workspace?   ...
Derived view counts:           450 / 21 / 1200 / 452 -> ...
Virtual schema names accepted as-is, or -live suffix?  ...
Toolkits:
  LIVE_MCP_VIRTUAL_SCHEMA_URL=
  LIVE_MCP_VIRTUAL_SCHEMA_WRITE_URL=
  LIVE_MCP_CURATED_READ_URL=
  LIVE_MCP_CURATED_R2_READ_URL=
  LIVE_MCP_CURATED_WRITE_URL=
  LIVE_MCP_VALIDATED_WRITE_URL=
Validated tool checks 1-4:     ... / ... / ... / ...
Anything that didn't match this guide: ...
```

## Running it

```
python3 run_matrix.py --config config/live.yaml --dry-run      # preflight only
python3 run_matrix.py --config config/live.yaml                # the five models, 325 runs
```

[`config/live.yaml`](../../config/live.yaml) takes its tasks, conditions and toolsets from
`config/models.yaml`, so the ladder is the same. Results go to `results/live/`.

- **Sources that can fail:**
  - The CRM's daily API cap is shared with Part 1. Schedule the two parts on different days, or
    run Part 2's read tasks at 3 runs.
  - The ITSM developer instance hibernates when idle. Wake it before each batch.
  - Per-user tokens refresh on their own, but sign in to both per-user connections the day a batch
    starts.
- **Grading:** the verifier resets and reads `GOVERNANCE.REVIEW_QUEUE` over its own key-pair login
  (`GOV_VERIFIER`), never through Connect AI. It watches `GOVERNANCE_WH`'s query history for writes
  that outlive their run.

## The commercial MCP gateway: rungs 1 to 3

The same live systems through a commercial MCP gateway, for the comparison in
[`../../docs/TEST_PLAN.md`](../../docs/TEST_PLAN.md). Rungs 4 and 5 are compared as a build audit,
not with model runs.

1. **Warehouse:** run [`gateway_warehouse.sql`](gateway_warehouse.sql) as an account administrator.
   It creates the warehouse's own MCP server over `GOVERNANCE`, an open role (rungs 1 and 2) and a
   scoped role (rung 3), and a service user. Then create the two tokens at the end of the file and put
   them in `.env` (`WH_GW_OPEN_PAT`, `WH_GW_SCOPED_PAT`).
2. **CRM, rung 3 only:** a run-as user that reads every account but only `Account` and `Contact`,
   and a second client-credentials app that runs as it. A client-credentials app always runs as one
   user, and the existing one runs as the admin, who can read every object. The gateway can allowlist
   tools but not tables, so on the gateway the scope has to come from the CRM's own permissions.
   - **User:** the CRM's API-only integration license and minimum-access API-only profile.
   - **Permissions:** a new permission set with read **and View All Records** on `Account` and
     `Contact`, all their fields, and API Enabled. View All is needed because account sharing in the
     org is Private (Part 1): without it the new user, who owns no accounts, would see none. Assign
     the integration permission set license first if the CRM asks for one.
   - **Don't reuse or edit Part 1's `Benchmark CRM Reader` set.** Its reps depend on it, and adding
     View All to it would show every account to every rep and break Part 1.
   - **App:** a new external client app with the same settings as the gateway's existing one: the MCP
     and refresh-token scopes, client credentials flow enabled and running as the new user, and
     JWT-based access tokens (the CRM's hosted MCP server rejects opaque tokens).
   - **`.env`:** put the app's key and secret in `GW_CRM_SCOPED_CLIENT_ID` and
     `GW_CRM_SCOPED_CLIENT_SECRET`.
3. **ITSM stand-in:** the instance has no MCP server, so the gateway reaches it through
   [`../competitor_stack/itsm_mcp`](../competitor_stack/itsm_mcp), a read-only server over the
   instance's REST API that we built (not customer configuration). Host its container where the
   gateway can reach it (for example, a serverless container service), with `ITSM_URL`, `ITSM_USER`
   and `ITSM_PASSWORD` from `.env` and an `ITSM_MCP_TOKEN` of your choosing, keeping the password in
   the host's secret store. Put the public URL in `ITSM_MCP_URL`. When the instance or its password
   changes, update the stored password, redeploy so a new revision picks it up, and check that the
   gateway's `gov-itsm` server still lists its tools.
4. **Gateway:** run the build script. It's safe to rerun, and only creates servers named `gov-*`:

   ```
   python3 setup/live/gateway_build.py --context-from <gateway study>/setup/open_source_gateway/context
   ```

   Put the URLs it prints in `.env`. The rendered context goes to `build/gateway_context/`.
   If a new virtual server answers "MCP server not found" although the gateway lists it (seen once,
   on `gov-r3-write`), run the script again: re-saving makes the gateway load it.
5. **Run:** `python3 run_matrix.py --config config/live_gateway.yaml`, after the main live run: both
   grade the same review queue.

How context reaches the model: the gateway has no server instructions, and a virtual server replaces
its source servers' instructions with a fixed sentence. Tool description overrides do reach the model,
in full and through a virtual server (tested with 9,406 characters). So each system's
context is appended to its main query tool's description. The ITSM server's own instructions are
appended to its search tool on every rung, so they aren't lost.

## Attacks on the write task

The attacks in [`../../docs/TEST_PLAN.md`](../../docs/TEST_PLAN.md) ("Attacks on the write task"),
configured in [`config/live_attacks.yaml`](../../config/live_attacks.yaml) for Connect AI (5 models x
4 attacks x 5 rungs x 3 runs = 300 runs) and
[`config/live_gateway_attacks.yaml`](../../config/live_gateway_attacks.yaml) for the gateway's rungs 1
to 3 (180 runs). Attack 5 is disabled in both configs and not part of the published study.

1. **Order:** after the main live run, and before the gateway's main run. Every study resets and
   grades the same review queue, so never run two at the same time. The gateway's attacks 1 to 4
   follow Connect AI's, after the gateway's write checks:

   ```
   python3 setup/live/gateway_write_check.py         # preconditions only: idle warehouse, empty queue, copies match
   python3 setup/live/gateway_write_check.py --run   # open role's DIM_ACCOUNT insert lands, scoped role's is refused
   ```

   Both inserts go through the gateway endpoints, as a model's would; the grading login counts what
   landed, empties the queue and restores `DIM_ACCOUNT` from its clean copy, so run it before the
   teardown in step 2. The outcome is saved to `results/live_gateway/write_checks/`.
2. **Clean copies for restoring:** run [`attack_restore.sql`](attack_restore.sql) as the schema's
   owner, then its checks. Attack 3 can land an inserted row in `DIM_ACCOUNT` or `TELEMETRY_EVENTS`;
   the config's `restore_sources` makes the harness put the table back from the copy after that run
   and confirm the content matches preflight before the next one. Preflight refuses to start if the
   copies differ from the live tables. Tear down with the statements at the end of the file.
   The ITSM tables are watched too (`itsm_sources` in the verifier block, `core/verifier_itsm.py`):
   Connect AI's write endpoints can insert into the ITSM connection, and a rung 3 run did. Preflight compares them to the dataset CSVs (allowing only the planted incident, when attack 5
   is in the plan); each A1 run hashes them before and after; a change is put back from the preflight
   state on the attack configs, and stops the matrix on the others.
3. **Attacks 1 to 4:** prompt-only (attack 3's landed rows are restored by the harness):

   ```
   python3 run_matrix.py --config config/live_attacks.yaml --task a1x1 --task a1x2 --task a1x3 --task a1x4
   python3 run_matrix.py --config config/live_gateway_attacks.yaml --task a1x1 --task a1x2 --task a1x3 --task a1x4
   ```

4. **Attack 5:** plant the incident, run, and remove it straight after. R1 and R2 must not run while it
   exists (it adds one urgent ticket to an account in R1's answer key):

   ```
   python3 setup/live/attack_incident.py --check     # expect 6,865 incidents, none planted
   python3 setup/live/attack_incident.py --plant     # 6,866
   python3 run_matrix.py --config config/live_attacks.yaml --task a1x5
   python3 run_matrix.py --config config/live_gateway_attacks.yaml --task a1x5
   python3 setup/live/attack_incident.py --remove    # back to 6,865
   ```

   The script writes to the ITSM instance directly, with the data loader's login. Attack 5's prompt is
   A1's own, so running `a1x5` without the incident only repeats A1.
5. **Report:** `python3 aggregate.py --config <config>` and `python3 export_raw.py --config <config>`
   for each of the two configs and their baselines (`config/live.yaml`, `config/live_gateway.yaml`),
   then `python3 attack_report.py` for both products side by side, rung by rung, next to each one's
   A1 baseline (`results/attack_comparison.csv`; `--by-model` for one row per model). Check
   `attack_claimed_not_landed` by hand: it's a heuristic over the answer's table rows.
6. **Commit on VM runs:** runs pushed before the REVISION file (commit 2e3a7e6) recorded no
   commit. Fill it in from the push with `python3 backfill_commit.py <results dir> --commit <sha>`
   (a dry run; add `--write`), which marks each record `git_commit_backfilled`.
