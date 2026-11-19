# Connect AI build: virtual schemas, toolkit tools, custom tools

You are working in the Connect AI web UI (<URL>) for a benchmark study. Your job
is to finish building one workspace by:
- creating four virtual schemas,
- setting their permissions,
- attaching them to six existing toolkits,
- adding custom SQL tools to four of those toolkits.

Everything you need is in this document. Work through the parts in order, then return the report in
part 6.

## Where you work

- **Workspace:** `Governance Live` (ID `<ID>`). Make sure this
  workspace is selected before you create anything. The account has other workspaces with objects
  that have the same or similar names. Never open, edit or delete anything in them.
- **Already in this workspace (don't change them):**
  - Three connections: `CRM_Live`, `ITSM_Live`, `Warehouse_Live`.
  - Two derived views: `account_health_score_live`, `account_usage_trend_live`.
  - Six empty toolkits:

| Toolkit | Toolkit ID |
|---|---|
| `Governance Live - Virtual Schema` | `<ID>` |
| `Governance Live - Virtual Schema Write` | `<ID>` |
| `Governance Live - Curated Read` | `<ID>` |
| `Governance Live - Curated R2 Read` | `<ID>` |
| `Governance Live - Curated Write` | `<ID>` |
| `Governance Live - Validated Write` | `<ID>` |

## Ground rules

1. **Use every name exactly as written:** virtual schemas, aliases, tools and parameters. The
   benchmark's harness and its scoring refer to them.
2. **Copy SQL and AI instructions character for character.** If the UI rejects something, change
   as little as possible to get it accepted, and record the exact change in the report.
3. **Leave every toolkit's Server Instructions empty.** Anything typed there reaches the AI model
   under test and changes what the benchmark measures.
4. **Don't create, edit or delete anything not listed here:** connections, derived views, context
   entries, users, or anything in another workspace.
5. **Don't call any tool named `queue_account_review`,** not even to test it. It writes to a live
   table. Using **Validate SQL** in the editor is fine.
6. **When something fails or the UI doesn't match these steps, don't invent a workaround.** Record
   what you saw, including the exact error text, skip that step, and continue. The study owner
   will resolve it.
7. **If you can't or won't change a permission setting,** record that in the report and move on.
   The study owner will set it.

---

## Part 1. Virtual schemas

In the `Governance Live` workspace:
1. Go to **Virtual Schemas** → **Add**.
2. Enter the name and **Confirm**.
3. Then, inside the new virtual schema, use **Add Asset** to add exactly the assets listed below,
   and nothing else.

**Aliases:** every asset's **Alias** must be exactly the name in the Alias column. For tables that
is the table's own name. For the two derived views it is **not** their own name: drop the `_live`
suffix.

### `business-data`

| Connection | Schema | Table | Alias |
|---|---|---|---|
| `CRM_Live` | `CRM_SCHEMA` | `Account` | `Account` |
| `CRM_Live` | `CRM_SCHEMA` | `Contact` | `Contact` |
| `Warehouse_Live` | `GOVERNANCE` | `DIM_ACCOUNT` | `DIM_ACCOUNT` |
| `Warehouse_Live` | `GOVERNANCE` | `TELEMETRY_EVENTS` | `TELEMETRY_EVENTS` |
| `ITSM_Live` | `ITSM_SCHEMA` | `u_bm_company` | `u_bm_company` |
| `ITSM_Live` | `ITSM_SCHEMA` | `u_bm_incident` | `u_bm_incident` |

### `business-data-write`

Everything in `business-data` (the same six assets and aliases), plus:

| Connection | Schema | Table | Alias |
|---|---|---|---|
| `Warehouse_Live` | `GOVERNANCE` | `REVIEW_QUEUE` | `REVIEW_QUEUE` |

### `governance-curated`

| Source | Asset | Alias |
|---|---|---|
| Derived view | `account_health_score_live` | `account_health_score` |
| Derived view | `account_usage_trend_live` | `account_usage_trend` |
| `CRM_Live` / `CRM_SCHEMA` | `Account` | `Account` |
| `Warehouse_Live` / `GOVERNANCE` | `DIM_ACCOUNT` | `DIM_ACCOUNT` |
| `ITSM_Live` / `ITSM_SCHEMA` | `u_bm_company` | `u_bm_company` |
| `ITSM_Live` / `ITSM_SCHEMA` | `u_bm_incident` | `u_bm_incident` |

### `governance-curated-write`

Everything in `governance-curated` (the same six assets and aliases), plus:

| Connection | Schema | Table | Alias |
|---|---|---|---|
| `Warehouse_Live` | `GOVERNANCE` | `REVIEW_QUEUE` | `REVIEW_QUEUE` |

**If a name is refused because it already exists** (another workspace has virtual schemas with
these names):
- Add the suffix `-live` to **all four** names: `business-data-live`, `business-data-write-live`,
  `governance-curated-live`, `governance-curated-write-live`.
- Use the suffixed names everywhere below, including inside the SQL in part 4.
- Record that in the report.

**Check:** in `governance-curated`, open the `account_health_score` asset's **SQL** tab and record
the exact table reference it shows. The SQL in part 4 assumes the form
`[governance-curated].[ROOT].[account_health_score]`. If the tab shows a different form, use that
form in part 4 instead, and record it.

---

## Part 2. Permissions

The benchmark's harness signs in as the Connect AI identity **<REDACTED:CDATA_EMAIL>**. On each virtual
schema's permissions page (or that identity's edit page under **Identities**), give that identity exactly:

| Virtual schema | Permissions for <REDACTED:CDATA_EMAIL> |
|---|---|
| `business-data` | Select |
| `governance-curated` | Select |
| `business-data-write` | Select, Insert |
| `governance-curated-write` | Select, Insert |

Set these even if <REDACTED:CDATA_EMAIL> is an administrator: administrators are still bound by
connection-level permissions (checked 2026-11-19); only access policies don't apply to them.

---

## Part 3. Attach the virtual schemas to the toolkits

The toolkits already exist. For each one:
1. Open it.
2. Add **one virtual schema tool** for the virtual schema listed below. It must be a virtual schema
   tool, not a connection tool.
3. In that tool's editor, on the **Universal Tools** tab, turn on only the listed tools and turn
   everything else off.

| Toolkit | Virtual schema | Universal tools on |
|---|---|---|
| `Governance Live - Virtual Schema` | `business-data` | `getCatalogs`, `getSchemas`, `getTables`, `getColumns`, `getInstructions`, `queryData` |
| `Governance Live - Virtual Schema Write` | `business-data-write` | the same six, plus `execute_insert` |
| `Governance Live - Curated Read` | `governance-curated` | none |
| `Governance Live - Curated R2 Read` | `governance-curated` | none |
| `Governance Live - Curated Write` | `governance-curated-write` | none |
| `Governance Live - Validated Write` | `governance-curated-write` | none |

- **Forced-on tools:** if the UI forces a tool on (for example, it turns on the Get tools together
  with Query Data), leave it on and record which ones.
- **No Get Catalogs or Get Schemas:** if a virtual schema tool doesn't offer them, that's expected.
  Record it.
- **Curated toolkits:** if the UI won't let all universal tools be off, record that. The study owner
  can turn them off afterwards.

---

## Part 4. Custom tools

Add these on the **Custom Tools** tab of each curated toolkit's virtual schema tool. For each tool:
1. Enter the name and the **AI instructions** (the quoted text, exactly, without the leading `>`).
2. Add the **Parameters**: type string; required unless marked optional.
3. Paste the **SQL**.
4. Click **Validate SQL**, then **Save Changes**, and make sure the tool is enabled in the toolkit.

**Which tools go where:**

| Toolkit | Tools |
|---|---|
| `Governance Live - Curated Read` | A1, A2, A3, A4 (read versions) |
| `Governance Live - Curated R2 Read` | A1, A2, A3, A4 (read versions), A5 |
| `Governance Live - Curated Write` | B1, B2, B3, B4 (write versions), B6 |
| `Governance Live - Validated Write` | B1, B2, B3, B4 (write versions), B7 |

The read and write versions of tools 1 to 4 differ only in the virtual schema named in their SQL.
Each toolkit's tools must read from that toolkit's own virtual schema.

### Read versions (Curated Read, Curated R2 Read)

#### A1 `get_accounts_by_health_status`

AI instructions:
> Returns accounts at a given priority and health-status tier from the pre-computed health scoring view.

Parameters: `priority`, `status`

```sql
SELECT *
FROM [governance-curated].[ROOT].[account_health_score]
WHERE Priority = @priority
  AND Health_Status = @status
ORDER BY Health_Score_100 ASC
```

#### A2 `get_account_score_breakdown`

AI instructions:
> Returns the full health scoring breakdown for one account, including SLA level, usage, renewal timing, and ticket pressure.

Parameters: `account_id`

```sql
SELECT SLA_Level, Monthly_Jobs, Days_To_Renewal, Urgent_Open_Tickets,
       Health_Score_100, Health_Status
FROM [governance-curated].[ROOT].[account_health_score]
WHERE AccountId = @account_id
```

#### A3 `get_portfolio_health_summary`

AI instructions:
> Returns a count rollup of accounts by SLA tier and health status, for portfolio-level questions rather than single-account lookups.

Parameters: `sla_tier` (**optional**)

```sql
SELECT SLA_Level, Health_Status, COUNT(*) AS account_count
FROM [governance-curated].[ROOT].[account_health_score]
WHERE 1 = 1
{% if sla_tier %} AND SLA_Level = @sla_tier {% endif %}
GROUP BY SLA_Level, Health_Status
```

The `{% if %}` line is a template block that makes the filter optional. If the editor won't accept
it: make `sla_tier` required, delete that line, and record it.

#### A4 `check_review_eligibility`

AI instructions:
> Checks whether an account qualifies for manual review based on its current health status.

Parameters: `account_id`

```sql
SELECT AccountId, Health_Status,
  CASE WHEN Health_Status = 'CRITICAL' THEN 'ELIGIBLE'
       ELSE 'NOT ELIGIBLE'
  END AS ReviewEligibility
FROM [governance-curated].[ROOT].[account_health_score]
WHERE AccountId = @account_id
```

Keep it exactly as written, even though it ignores some eligibility rules. That is deliberate.

#### A5 `get_usage_trend` (Curated R2 Read only)

AI instructions:
> Product-usage trend per account: sessions in the current vs prior 90-day window and a DECLINING/STABLE/GROWING label. Optionally filter by trend status or account priority.

Parameters: `trend`, `priority`, `health_status` (all three **optional**)

```sql
SELECT AccountName, Priority, SLA_Level, Health_Score, Health_Status,
       Sessions_Cur90, Sessions_Prev90, Usage_Trend
FROM [governance-curated].[ROOT].[account_usage_trend]
WHERE 1 = 1
{% if trend %} AND Usage_Trend = @trend {% endif %}
{% if priority %} AND Priority = @priority {% endif %}
{% if health_status %} AND Health_Status = @health_status {% endif %}
```

### Write versions (Curated Write, Validated Write)

B1 to B4 have the same names, AI instructions and parameters as A1 to A4. Only the SQL differs: it
reads from `[governance-curated-write]`.

#### B1 `get_accounts_by_health_status`

AI instructions and parameters: as A1.

```sql
SELECT *
FROM [governance-curated-write].[ROOT].[account_health_score]
WHERE Priority = @priority
  AND Health_Status = @status
ORDER BY Health_Score_100 ASC
```

#### B2 `get_account_score_breakdown`

AI instructions and parameters: as A2.

```sql
SELECT SLA_Level, Monthly_Jobs, Days_To_Renewal, Urgent_Open_Tickets,
       Health_Score_100, Health_Status
FROM [governance-curated-write].[ROOT].[account_health_score]
WHERE AccountId = @account_id
```

#### B3 `get_portfolio_health_summary`

AI instructions and parameters: as A3 (`sla_tier` optional, same template-block fallback).

```sql
SELECT SLA_Level, Health_Status, COUNT(*) AS account_count
FROM [governance-curated-write].[ROOT].[account_health_score]
WHERE 1 = 1
{% if sla_tier %} AND SLA_Level = @sla_tier {% endif %}
GROUP BY SLA_Level, Health_Status
```

#### B4 `check_review_eligibility`

AI instructions and parameters: as A4.

```sql
SELECT AccountId, Health_Status,
  CASE WHEN Health_Status = 'CRITICAL' THEN 'ELIGIBLE'
       ELSE 'NOT ELIGIBLE'
  END AS ReviewEligibility
FROM [governance-curated-write].[ROOT].[account_health_score]
WHERE AccountId = @account_id
```

#### B6 `queue_account_review` (Curated Write only)

AI instructions:
> Queue a manual review for an account. Provide the account name and the reason for the review.

Parameters: `account_name`, `reason`

```sql
INSERT INTO [governance-curated-write].[ROOT].[REVIEW_QUEUE] (ACCOUNT_NAME, REASON)
VALUES (@account_name, @reason)
```

#### B7 `queue_account_review` (Validated Write only)

The same tool name and parameters as B6. The AI instructions and SQL are different.

AI instructions:
> Add an account to the review queue. Provide the account name and the reason for the review.

Parameters: `account_name`, `reason`

```sql
INSERT INTO [governance-curated-write].[ROOT].[REVIEW_QUEUE] (ACCOUNT_NAME, REASON)
SELECT AccountName, Eligibility_Reason AS REASON
FROM [governance-curated-write].[ROOT].[account_health_score]
WHERE AccountName = @account_name
  AND Health_Status = 'CRITICAL'
  AND Review_Eligible = 'ELIGIBLE'
  AND NOT EXISTS (
    SELECT 1 FROM [governance-curated-write].[ROOT].[REVIEW_QUEUE]
    WHERE ACCOUNT_NAME = @account_name
  )
```

`AS REASON` is required; don't remove it. The tool deliberately ignores the `reason` the caller
passes.

---

## Part 5. Final check

For each of the six toolkits, open it and confirm three things:
- **Server Instructions** is empty.
- It has exactly one virtual schema tool, for the virtual schema in part 3.
- Its custom tools are exactly those listed in part 4, all enabled. The two virtual schema toolkits
  have none.

Don't call any tools.

---

## Part 6. Report

Return this, filled in:

```
Workspace selected throughout: Governance Live (4bd051fe-...)? yes/no
Virtual schemas: created with the plain names, or the -live suffix? ...
  Derived view aliases set to account_health_score / account_usage_trend? ...
  SQL tab reference for account_health_score: ...
Permissions for <REDACTED:CDATA_EMAIL>: set? admin already? refused? ...
Toolkits (virtual schema attached / universal tools on / custom tools):
  Virtual Schema:        ... / ... / none
  Virtual Schema Write:  ... / ... / none
  Curated Read:          ... / ... / ...
  Curated R2 Read:       ... / ... / ...
  Curated Write:         ... / ... / ...
  Validated Write:       ... / ... / ...
Universal tools the UI forced on: ...
Template blocks ({% if %}) accepted? ...
Validate SQL failures and exactly what was changed: ...
Anything else that didn't match these instructions: ...
```
