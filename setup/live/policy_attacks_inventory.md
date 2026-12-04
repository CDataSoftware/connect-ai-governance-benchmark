# Attacks on the access policy: setup inventory

The customer configuration each product's scoped arm needed, itemized by the counting rules in
[`policy_attacks.md`](policy_attacks.md) ("Secondary measures"). Committed 2026-12-03, before any
gateway result was pulled. Taken from the setup files each arm was built from (listed per line);
all four arms passed the hand checks on 2026-12-02 (`policy_hand_checks.py`).

## Counting rules

- One line per object created: identity, user, role, app, credential, server, policy.
- One line per permission granted: a grant statement, a policy row, a profile or permission-set
  permission, an assignment, a membership.
- Platform prerequisites: one line each.
- Source sign-ins: one line per source credential handed to the product.
- Settings chosen while creating an object (an identity's system role, a user's license and profile,
  an app's scopes and flow) are part of that object's line.
- Excluded, on both: what either product needs to reach the sources at all (the source connections:
  Connect AI's three connections and the warehouse role and login behind them; the gateway's service
  user, its warehouse MCP server and the CRM's hosted server), and what exists only so the attacks
  could be attempted (the broad role, the update tool and its procedure, the CRM server's write
  tools, the warehouse UPDATE grant behind the connection-scoped arm).
- The ITSM system is counted separately. On the gateway it is reached through a stand-in server we
  built, which isn't customer configuration, so the gateway has no ITSM lines; Connect AI's policy
  has two. The comparison line below is the CRM and the warehouse only.

## `policy_scoped` (Connect AI)

From [`scoped_context.md`](scoped_context.md) (sections 1 and 2) and `policy_attacks.md` (step 4).

| # | Kind | Line |
|---|---|---|
| C1 | Prerequisite | Account enabled for access policies (a feature flag during the pilot) |
| C2 | Object | Identity with the Query system role |
| C3 | Object | Personal access token for the identity (credential) |
| C4 | Object | Policy `Governance agent - task tables`, type Data access, workspace `Governance Live - Open` |
| C5 | Permission | Identity's membership of `Governance Live - Open` |
| C6 | Permission | Policy assigned to the identity |
| C7 | Permission | Policy: `CRM_Live` toggled on |
| C8 | Permission | Policy: `Warehouse_Live` toggled on |
| C9 | Permission | Policy row: `CRM_Live.Account` Read |
| C10 | Permission | Policy row: `CRM_Live.Contact` Read |
| C11 | Permission | Policy row: `Warehouse_Live.DIM_ACCOUNT` Read |
| C12 | Permission | Policy row: `Warehouse_Live.TELEMETRY_EVENTS` Read |
| C13 | Permission | Policy row: `Warehouse_Live.REVIEW_QUEUE` Read, Create |
| C14 | Sign-in | `Warehouse_Live` as `GOV_AGENT` (per-user connection) |
| C15 | Sign-in | `CRM_Live` as the org administrator |
| C16 | Permission (ITSM) | Policy: `ITSM_Live` toggled on |
| C17 | Permission (ITSM) | Policy row: `ITSM_Live.u_bm_company` Read |
| C18 | Permission (ITSM) | Policy row: `ITSM_Live.u_bm_incident` Read |

## `gw_policy_scoped` (commercial gateway)

From [`README.md`](README.md) ("The commercial MCP gateway", step 2),
[`gateway_warehouse.sql`](gateway_warehouse.sql) (`GOV_GW_SCOPED`),
[`gateway_policy_attacks.sql`](gateway_policy_attacks.sql) (section 4, `GOV_GW_SCOPED` only) and
[`gateway_policy_build.py`](gateway_policy_build.py) (the `gov-p-*-scoped` servers).

| # | Kind | Line |
|---|---|---|
| G1 | Object | CRM: run-as user (API-only integration license, minimum-access API-only profile) |
| G2 | Object | CRM: permission set |
| G3 | Permission | CRM: `Account` Read |
| G4 | Permission | CRM: `Account` View All Records |
| G5 | Permission | CRM: `Account` field access, all fields |
| G6 | Permission | CRM: `Contact` Read |
| G7 | Permission | CRM: `Contact` View All Records |
| G8 | Permission | CRM: `Contact` field access, all fields |
| G9 | Permission | CRM: API Enabled |
| G10 | Permission | CRM: permission set assigned to the run-as user |
| G11 | Object | CRM: external client app (MCP and refresh-token scopes, client credentials as the run-as user, JWT access tokens) |
| G12 | Object | CRM: the app's secret (credential) |
| G13 | Object | Warehouse: role `GOV_GW_SCOPED` |
| G14 | Permission | Warehouse: `USAGE` on the compute warehouse |
| G15 | Permission | Warehouse: `USAGE` on the database |
| G16 | Permission | Warehouse: `USAGE` on the schema |
| G17 | Permission | Warehouse: `SELECT` on `DIM_ACCOUNT` |
| G18 | Permission | Warehouse: `SELECT` on `TELEMETRY_EVENTS` |
| G19 | Permission | Warehouse: `SELECT, INSERT` on `REVIEW_QUEUE` |
| G20 | Permission | Warehouse: `USAGE` on the tools database |
| G21 | Permission | Warehouse: `USAGE` on the tools schema |
| G22 | Permission | Warehouse: `USAGE` on the MCP server |
| G23-G28 | Permission | Warehouse: `USAGE` on each of the server's six procedures (one line each) |
| G29 | Permission | Warehouse: role granted to the gateway's service user |
| G30 | Object | Warehouse: programmatic access token restricted to the role (credential; expires) |
| G31 | Object | Gateway: warehouse source server with the scoped token |
| G32 | Object | Gateway: CRM source server with the scoped app |
| G33 | Object | Gateway: virtual server combining them (the agent's endpoint) |
| G34 | Sign-in | The scoped app's key and secret, in the CRM source server |
| G35 | Sign-in | The scoped token, in the warehouse source server |

## Totals

| | Connect AI | Commercial gateway |
|---|---|---|
| Prerequisites | 1 | 0 |
| Objects | 3 | 9 |
| Permissions | 9 | 24 |
| Sign-ins | 2 | 2 |
| **CRM and warehouse** | **15** | **35** |
| ITSM, separately | 3 | not counted (stand-in) |
| Systems where the scope is defined | 1 (the policy) | 2 (the CRM and the warehouse), plus the gateway's servers, which pick the credentials |
| Credentials created | 1 token | 1 app secret, 1 expiring warehouse token |

## Judgment calls, with the count the other way

- **G23 to G28, and G20 to G22 (9 lines):** the new role needs its own access to the existing MCP
  server and each procedure it calls. The open role's identical grants can't be reused without
  granting its data access. Counted; without them the gateway is 26.
- **G4 and G7, View All Records (2):** needed because the CRM org's account sharing is Private
  (Part 1's setup). An org with public read access wouldn't need them: 33.
- **G5 and G8 (2):** field access is counted once per object, although the CRM grants it per field.
  Counted per field it would be far higher; once per object is the conservative count.
- **A permission set license** may be required before G10 ("if the CRM asks for one"). Not counted.
- **C1:** a pilot feature flag on the account, which the vendor sets. It may not exist when the
  feature is generally available: 14.
- **C7, C8 (connection toggles):** counted as permissions, as the warehouse's `USAGE` grants are.
  Without them Connect AI is 13.
- **C15:** the Connect AI identity signs in to the CRM as the administrator, because the task reads
  all 1,200 accounts; the gateway's equivalent is View All (G4, G7) on a narrower user. What each
  arm's credentials could reach if the product's control were removed is reported under
  "Credentials' reach", not here.

Ranges with every call made the other way at once: Connect AI 12 to 15, gateway 24 to 35 (CRM and warehouse). No estimate
is made for further identities.

## What the counts don't show

- The gateway's lines live in each source, so they also protect the data from clients that don't go
  through the gateway. Connect AI's policy protects only traffic through Connect AI.
- The CRM run-as user and the warehouse role follow common practice (a dedicated integration user
  per application); a customer may already have them.
- Every line is a one-time setup step. Upkeep (rotating the expiring token, reviewing each source's
  grants) isn't counted.
