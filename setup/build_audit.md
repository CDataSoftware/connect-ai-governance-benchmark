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

Tool descriptions and parameter descriptions copied from Connect AI's tools are the same text on
both sides; they are excluded from line counts on both.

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

Not yet built.
