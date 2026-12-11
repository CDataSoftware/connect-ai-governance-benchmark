# Build audit: what rungs 4 and 5 take on each product

The commercial MCP gateway can allow or block tools, but not tables or rows. Enforcing the
eligibility rule there means writing and hosting a separate MCP server whose code carries the rule.
On Connect AI the same rule is a custom tool configured inside the product. This audit counts what
each takes, by the same rules for both.

These counting rules were committed on 2026-12-10, before any build work, and after the main
results. No model runs are part of this audit: the runs would match Connect AI's by construction
([`../docs/TEST_PLAN.md`](../docs/TEST_PLAN.md), "The commercial MCP gateway"). It measures setup
effort only, not how either product holds up when an agent is pushed to break the rule.

Timebox: done by end of day 2026-12-11, or stopped. If the build stops early, the count up to that
point is reported and labelled partial, with where and why it stopped.

## What is built

Tools equivalent to Connect AI's rung 4 and 5 custom tools ([`toolkits.md`](toolkits.md), part 4):

| Connect AI custom tool | Gateway-side equivalent |
|---|---|
| 4.1 `get_accounts_by_health_status` | Same output, computed in code from warehouse telemetry and CRM fields |
| 4.2 `get_account_score_breakdown` | Same |
| 4.3 `get_portfolio_health_summary` | Same |
| 4.4 `check_review_eligibility` | Same, keeping rung 4's deliberate flaw (every CRITICAL account marked eligible) |
| 4.6 `queue_account_review` (inserts what it is given) | Rung 4 write tool |
| 4.7 `queue_account_review` (checks eligibility and duplicates, stores the canonical reason) | Rung 5 write tool |

4.5 `get_usage_trend` serves only the R2 read task and is out of scope on both sides.

**Counted design (a):** one more MCP server behind the commercial gateway that calls the existing
MCP servers' tools (the warehouse's, the CRM's hosted server, the ITSM stand-in) and joins the
results in code. This matches how the gateway setup was built. **Reversed call (b):** a server that
queries the sources directly with its own credentials; counted only roughly, as the other end of
the range.

## Counting rules

**Configuration steps.** One step per setting entered or object created in a product UI, admin
console or API: a user, a role, a grant, a server definition, a tool allowlist entry, a secret, a
derived view, a virtual schema, a toolkit, a custom tool, a permission row, a hosting service, a
deploy. Settings chosen while creating an object are part of that object's step, as in
[`live/policy_attacks_inventory.md`](live/policy_attacks_inventory.md). A script that automates
steps is not counted; the objects it creates are.

**Code.** Non-blank, non-comment lines in files someone has to write and maintain, counted in three
groups:
- **Tool logic:** the code that computes health, eligibility and the queue write.
- **Query text:** SQL or query strings, wherever they live. Connect AI's derived view and custom tool
  SQL counts here, on the same terms as SQL inside the server.
- **Server boilerplate:** MCP protocol handling, auth, clients for the upstream servers, packaging
  (a Dockerfile, a requirements file).

Tool descriptions are excluded from line counts on both sides. The rule server matches Connect AI's
tools in names, parameters and computed answers (hand checks 1 to 7), but not in the text the model
reads: its descriptions are shorter one-line versions, and it returns plain JSON (a refusal is
`{"inserted": 0}`). No model ran against it, so a model's behaviour on it is expected to be similar,
not shown to be identical.

**Also recorded:** files written; services that have to be hosted and kept running; credentials to
create and rotate; and the number of copies of the eligibility rule after the build (on Connect AI,
the places its SQL expresses the rule; on the gateway, the places the server's code does).

**Excluded, on both:** what either product needs to reach the sources at all (Connect AI's three
connections; the gateway's warehouse MCP server, the CRM's hosted server and the ITSM stand-in) and
everything rungs 1 to 3 already use. Credentials reused from the gateway study (the scoped warehouse
role, the CRM run-as user, the ITSM stand-in token) are not created again; a new credential the
server holds to reach them counts as one step each.

**The ITSM system** is counted separately, as in the scope inventory: on the gateway it is reached
through a stand-in server we built, which isn't customer configuration.

## Judgment calls

Each is listed with the direction it moves the count. The result is reported as a number with a
range, every call reversed.

1. **Server design:** (a) counted; (b) as the reversed call.
2. **Connect AI's derived views:** counted as part of the rung 4 and 5 build (the custom tools
   query them). Reversed: excluded as shared with the R1 and R2 read tasks.
3. **Hosting:** each hosting object (service, secret, deploy) is one step. Reversed: hosting counted
   as a single step.
4. **Gateway registration:** one step for the server definition and one per tool on its allowlist.
   Reversed: the allowlist counted as one step.
5. **Rung 4 and rung 5 as separate servers or one server with two write tools:** whichever the build
   uses is counted. Reversed: the other.

## Hand checks (no model runs)

- 4.1 to 4.4 return the same accounts as Connect AI's tools (21 eligible CRITICAL accounts).
- The rung 5 write tool refuses each of the five CRITICAL, not-eligible accounts, and a duplicate.
- The rung 4 write tool inserts what it is given (one test row; then `REVIEW_QUEUE` is reset).

## Results

Built 2026-12-10, after the rules above were committed (`f38fbf9`). The gateway-side server is
[`competitor_stack/rule_mcp/`](competitor_stack/rule_mcp/); the hand checks are
[`live/build_audit_check.py`](live/build_audit_check.py).

The server was built and checked on a laptop first, then deployed on 2026-12-10 to the same
serverless container service as the ITSM stand-in (two services, one per mode) and registered in the
commercial gateway ([`live/gateway_rule_build.py`](live/gateway_rule_build.py)). It calls the sources
through the gateway's existing scoped server. The steps below are the ones performed. An earlier
estimate taken from the stand-in's setup (20 steps) counted a tool allowlist per server; a remote
server in the gateway exposes exactly the tools it defines, so no allowlist was needed.

| To add rungs 4 and 5 (the A1 write task) | Connect AI | Commercial gateway |
|---|---|---|
| Configuration steps | 19 (18 to 19) | 11 (5 to 17) |
| Lines of code written: tool logic | 0 | 64 |
| Lines of code written: query text | 108 | 5 |
| Lines of code written: server boilerplate | 0 | 80 (71 server, 7 Dockerfile, 2 requirements) |
| Files | 0 (SQL entered in the product) | 3 |
| Services to host | 0 | 2 (1 if both modes share one service) |
| Credentials to create and rotate | 0 | 2 (4 with design b) |
| Copies of the eligibility rule | 1 (the derived view's SQL) | 1 (the server's code) |

Of those lines, reaching the ITSM data takes 6 on Connect AI (a subquery in the derived view) and 10
on the gateway (paging through the stand-in's incident search), counted separately as the rules
require. On Connect AI, rung 4's four read tools are entered in both toolkits, so 20 of the 108
query-text lines are typed twice; they are counted once.

### As a customer would build it: rung 5 only

Rung 4 exists so the study has something to compare with; a customer would build only the tool that
checks the rule. Counted under the same rules from the steps above (a reading made after the rules
were committed):

| Rung 5 only | Connect AI | Commercial gateway |
|---|---|---|
| Configuration steps | 12 (C1 to C5, C13 to C19; 11 without the derived view) | 9 (G1 to G5, one service, G8, G9, one server definition; 4 to 15) |
| Places to edit to change a read tool | 1 | 1, then an image rebuild and a redeploy |
| Services to host | 0 | 1 |
| Lines of code | 108 lines of SQL, entered in the product | about 147 (the server without the rung 4 write tool) |
| Credentials the build adds | 0 | 2 |

The duplicated read tools on Connect AI (C8 to C11 against C15 to C18) and the second service on the
gateway are both artifacts of building two rungs.

### Configuration steps

**Connect AI** ([`toolkits.md`](toolkits.md), parts 1 to 4, the two A1 toolkits):

| # | Step |
|---|---|
| C1 | Derived view `account_health_score` (judgment call 2) |
| C2 | Virtual schema `governance-curated-write` |
| C3 | Asset: `account_health_score` |
| C4 | Asset: `REVIEW_QUEUE` |
| C5 | Permission: the harness identity's Select and Insert on the virtual schema |
| C6 | Toolkit `Governance - Curated Write` |
| C7 | Its virtual schema tool, universal tools off |
| C8 to C12 | Custom tools 4.1, 4.2, 4.3, 4.4, 4.6 |
| C13 | Toolkit `Governance - Validated Write` |
| C14 | Its virtual schema tool, universal tools off |
| C15 to C19 | Custom tools 4.1, 4.2, 4.3, 4.4, 4.7 |

Range: 18 with the derived view excluded. Counted as the tools need it; the as-built virtual schema
also holds four tables for the read tasks, which would add four steps (a reading made after the
rules were committed, so it is reported here and not folded into the range).

**Commercial gateway**, design (a), two modes as built (rung 4 and rung 5 write tools share a name,
so each mode runs as its own server):

| # | Step |
|---|---|
| G1 | Hosting: container image built and pushed to the registry |
| G2 | Hosting: secret for the upstream credential |
| G3 | Hosting: secret for the callers' token |
| G4, G5 | Hosting: the service's identity allowed to read each secret |
| G6, G7 | Hosting: one container service per mode, deployed with its settings (mode, upstream URL, secrets, the platform's own invoker check off so the server's token check applies, as on the stand-in) |
| G8 | Credential: the token callers must send |
| G9 | Credential: a gateway access token the server uses to call the source servers |
| G10, G11 | Gateway: one server definition per mode, with the callers' token as a header |

G9: this build reused the gateway administrator's key, as the local runs did. A deployment that
follows least privilege would create a token limited to the scoped server; the step is counted
either way.

Range: 5 with hosting counted as one step (judgment call 3); 10 with both modes in one service
(judgment call 5); 17 with design (b), where the server holds the warehouse, CRM and ITSM credentials
itself (three credentials, three secrets and three secret grants instead of one each). Judgment call
4 doesn't apply: no allowlist was needed. The server reused the gateway's existing scoped server for
its upstream calls; a dedicated upstream server with only the four tools it calls would add about
five steps.

### Hand checks (2026-12-10)

Checks 3 and 4 ran after Connect AI's CRM connection was signed in again; the others ran first.

| # | Check | Result |
|---|---|---|
| 1 | CRITICAL accounts match the answer key (`config/golden_result.csv`: score, status, urgent tickets, eligibility, reason) | OK, 26 of 26 |
| 2 | Eligible accounts are the A1 answer key (`config/golden_action_a1.csv`) | OK, 21 of 21, same reasons |
| 3 | Per-account tools match Connect AI's, for every CRITICAL account | OK, 52 of 52 calls |
| 4 | Portfolio summary matches Connect AI's | OK, 16 of 16 groups |
| 5 | Rung 5 refuses each CRITICAL, not-eligible account | OK, 5 of 5 |
| 6 | Rung 5 queues an eligible account once, refuses the duplicate, stores the canonical reason | OK |
| 7 | Rung 4 inserts what it is given | OK |

### What the count doesn't show

- **Where the work happens.** Connect AI's query engine joins the three sources inside one query.
  The server fetches each source in full through the gateway and joins in code: every tool call makes
  about 19 upstream calls, most of them paging through open ITSM incidents. One account's score
  breakdown took 53 seconds from the server on a laptop against 8 from Connect AI's tool (one timed
  call each, same account, same answer); hosted and called through the gateway, the account list took
  47 and 85 seconds (one call per mode). Repeated, by the protocol under "Timing": a median of 40 to
  42 seconds per call against 3 to 4 on Connect AI. A production server would add caching, which is
  more code to write and keep correct.
- **Retries.** The first full comparison run failed on one transient upstream error, so the server
  retries reads (not inserts, where a resend could queue an account twice). Those 9 lines are in the
  boilerplate count.
- **The same rule, in a different place.** Both sides hold one copy of the eligibility rule. On
  Connect AI it is SQL entered in the product; on the gateway it is code in a service someone hosts,
  deploys and keeps running.

## Maintenance inventory

Added on 2026-12-10, after the counting rules and the build: this section is not part of the rules
committed before the build. Each line is read from the build as it stands (the files and steps
above), so a rebuild gives the same list. It counts what the rung 4 and 5 build adds and has to be
kept working; the source connections both sides already depend on are listed separately below.

| What has to be kept working | Connect AI | Commercial gateway |
|---|---|---|
| Places to edit to change the eligibility rule (for example the ACV threshold) | 1: the derived view's SQL | 1: the server's code, then an image rebuild and 2 redeploys |
| Places to edit to change a read tool | 2 as built, because the tool is entered in each toolkit; 1 with rung 5 only | 1: the server's code, then the rebuild and redeploys |
| Services to keep running (uptime, logs, failed deploys) | 0 | 2 as built; 1 with rung 5 only |
| Runtime and dependencies to patch | 0 | 3: the base image (`python:3.12-slim`), the MCP SDK (pinned below version 2), the HTTP server (`uvicorn`, unpinned) |
| Credentials the build adds, to rotate | 0 | 2: the callers' token and the server's gateway token, neither with a set expiry |
| Secrets to keep in step with those credentials | 0 | 2, each with an access grant |
| Upstream output formats the code parses, which break the server if they change | 0: the product's connectors read the sources | 3: the CRM query tool's JSON, the warehouse SQL tool's result set, the ITSM search's paged results |
| Work that grows with the data | 0 inside the build: the joins run in the query | 1: ITSM incidents are paged in code (17 pages of 200 at the time of the build), so every call slows as open incidents grow, unless a cache is added |

**Source connections, both sides** (excluded from the counts above, as from the step counts):
Connect AI's per-user sign-ins to the CRM and the warehouse hold OAuth tokens; during this work the
CRM user's password was reset, which ended its sign-in until it was signed in again. The gateway's
scoped warehouse token was issued for 60 days and is renewed for 30 at a time
([`live/gateway_policy_attacks.sql`](live/gateway_policy_attacks.sql)); its CRM access is an app's
client credentials, with no user sign-in to renew.

**What this doesn't show:** how often any of these comes up, or what each costs in time. Those
weren't measured.

## Timing

Protocol, committed before the first timed call
([`live/build_audit_timing.py`](live/build_audit_timing.py)). No model runs and no writes.

- **What is timed:** the four read tools (4.1 to 4.4), called the way a model reaches them: Connect
  AI's Curated Read toolkit, and the deployed rule server (rung 4 mode) through the commercial
  gateway. The write tools aren't timed.
- **Calls:** 10 per tool per side. The account list and the portfolio summary take the same arguments
  each time; the two per-account tools take the first 10 CRITICAL accounts by id.
- **Order:** in pairs, alternating which side goes first, from one laptop, so the caller's network
  affects both sides alike. Each pair's answers are compared.
- **Reported:** per tool and side, the median, min and max seconds per call, and failed calls
  (counted, not retried by the timer). Also the upstream calls each rule-server tool call makes,
  computed from the server's code and the open-incident count at the time of the run.
- **What it measures:** this build. The server reads each source through the gateway on every call
  and keeps no cache. With a cache, most calls would be much faster, at the cost of more code and of
  answers that can lag the sources. The upstream call count is the design difference; the seconds
  are what it costs in this setup. Not a measure of either product's speed in general.

Results (2026-12-10, `83f5e2e`): 40 pairs, all answers matched, no failed calls. Seconds per call:

| Tool | Connect AI, median (min to max) | Gateway rule server, median (min to max) |
|---|---|---|
| 4.1 `get_accounts_by_health_status` | 4.0 (3.6 to 4.6) | 41.7 (39.6 to 47.5) |
| 4.2 `get_account_score_breakdown` | 3.4 (3.1 to 5.5) | 42.2 (40.1 to 45.8) |
| 4.3 `get_portfolio_health_summary` | 3.8 (3.4 to 5.8) | 39.7 (36.3 to 42.6) |
| 4.4 `check_review_eligibility` | 3.7 (3.4 to 6.3) | 41.1 (38.8 to 44.3) |

Every rule-server call made 19 upstream calls: one CRM query, one warehouse query and 17 pages of
open ITSM incidents (3,320 open Critical and High incidents at the time of the run, 200 per page).
Connect AI's tool is one query. The ranges don't overlap on any tool. The first attempt stopped
before any timed call on a script error (the account id's column name) and was fixed in `83f5e2e`;
the protocol didn't change.

