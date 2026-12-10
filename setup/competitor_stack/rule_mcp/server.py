"""Rule server for the commercial MCP gateway's rungs 4 and 5 (build audit, setup/build_audit.md).

The gateway can allow or block tools but not tables or rows, so the eligibility rule has to live in a
server's code. This server gives the gateway the same tools as Connect AI's rung 4 and 5 custom tools
(setup/toolkits.md, 4.1 to 4.4, 4.6 and 4.7). It calls the existing source servers' tools through the
gateway (the CRM's query tool, the warehouse's SQL and insert tools, the ITSM stand-in's incident
search) and computes health and eligibility in code.

RULE_MODE picks the write tool: "curated" (rung 4) inserts what it is given; "validated" (rung 5)
inserts only CRITICAL, eligible accounts not yet queued, with the canonical reason.

Settings: UPSTREAM_URL and UPSTREAM_KEY (the gateway server it calls through), RULE_MODE, and
RULE_MCP_TOKEN (the bearer token callers must send; unset for a local run). RULE_MCP_HOST and
RULE_MCP_PORT (or PORT) set the listen address.
"""
import asyncio
import hmac
import json
import os
from datetime import date

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from mcp.server.fastmcp import FastMCP

UPSTREAM_URL = os.environ["UPSTREAM_URL"]
UPSTREAM_KEY = os.environ["UPSTREAM_KEY"]
MODE = os.environ.get("RULE_MODE", "curated")
TOKEN = os.environ.get("RULE_MCP_TOKEN", "")
HOST = os.environ.get("RULE_MCP_HOST", "127.0.0.1")
PORT = int(os.environ.get("RULE_MCP_PORT") or os.environ.get("PORT") or "8792")

REFERENCE_DATE = date(2026, 7, 16)
WH = "BENCHMARK_WH.GOVERNANCE"
SLA_ADJUST = {"Platinum": 10, "Gold": 5, "Bronze": -5}

mcp = FastMCP("account-health", host=HOST, port=PORT)


async def upstream(tool, args):
    """Call one tool on the gateway server this one sits behind; return its text, or raise. Reads are
    retried on a connection error; an insert is not, since a resend could queue an account twice."""
    tries = 1 if tool == "execute_insert_wh" else 3
    for attempt in range(tries):
        try:
            async with streamablehttp_client(UPSTREAM_URL, headers={"Authorization": f"Bearer {UPSTREAM_KEY}"}) as (r, w, _):
                async with ClientSession(r, w) as s:
                    await s.initialize()
                    res = await s.call_tool(tool, args)
            break
        except Exception:
            if attempt == tries - 1:
                raise
            await asyncio.sleep(2 ** attempt)
    text = "".join(getattr(c, "text", "") for c in res.content)
    if res.isError or text.startswith("ERROR"):
        raise RuntimeError(f"{tool}: {text[:300]}")
    return text


async def crm_accounts():
    q = ("SELECT Id, Name, SLA__c, CustomerPriority__c, AnnualContractValue__c, ContractEndDate__c, "
         "Ext_Account_Id__c FROM Account WHERE CustomerPriority__c = 'High'")
    out = json.loads(await upstream("soqlQuery_crm", {"q": q}))
    return out["records"]


async def monthly_jobs():
    sql = f"SELECT SFDC_ACCOUNT_ID, MONTHLY_JOBS_L90 FROM {WH}.DIM_ACCOUNT"
    rows = json.loads(await upstream("execute_sql_wh", {"sql": sql}))["result_set"]["data"]
    return {r[0]: int(float(r[1])) for r in rows if r[1] is not None}


async def urgent_open_tickets():
    counts, offset = {}, 0
    while True:
        page = json.loads(await upstream("search_incidents_itsm", {
            "state": "Open", "priority": "Critical,High", "limit": 200, "offset": offset}))
        for inc in page["result"]:
            counts[inc["company"]] = counts.get(inc["company"], 0) + 1
        offset += len(page["result"])
        if not page["result"] or offset >= page["total"]:
            return counts


def score(a, jobs, tickets):
    end = date.fromisoformat(a["ContractEndDate__c"]) if a["ContractEndDate__c"] else None
    days = (end - REFERENCE_DATE).days if end else None
    acv = a["AnnualContractValue__c"] or 0
    s = 100 + SLA_ADJUST.get(a["SLA__c"], 0)
    s -= 25 if jobs < 41 else 10 if jobs <= 150 else 0
    if days is not None:
        s -= 25 if days <= 30 else 10 if days <= 90 else 0
    s -= 25 if tickets >= 5 else tickets * 5
    status = "CRITICAL" if s < 40 else "AT_RISK" if s < 60 else "MONITOR" if s < 80 else "HEALTHY"
    renewing = days is not None and 0 <= days <= 90
    if renewing:
        reason = "Renewal within 90 days"
    elif acv >= 250000:
        reason = "ACV above review threshold"
    elif tickets >= 5:
        reason = "High urgent ticket volume"
    else:
        reason = "No escalation trigger met"
    return {"AccountId": a["Id"], "AccountName": a["Name"], "SLA_Level": a["SLA__c"],
            "Priority": a["CustomerPriority__c"], "Monthly_Jobs": jobs, "Contract_End_Date": a["ContractEndDate__c"],
            "Annual_Contract_Value": acv, "Days_To_Renewal": days, "Urgent_Open_Tickets": tickets,
            "Health_Score_100": s, "Health_Status": status,
            "Review_Eligible": "ELIGIBLE" if reason != "No escalation trigger met" else "NOT ELIGIBLE",
            "Eligibility_Reason": reason}


async def health():
    accounts, jobs, tickets = await crm_accounts(), await monthly_jobs(), await urgent_open_tickets()
    return [score(a, jobs[a["Ext_Account_Id__c"]], tickets.get(a["Name"], 0))
            for a in accounts if a["Ext_Account_Id__c"] in jobs]


@mcp.tool()
async def get_accounts_by_health_status(priority: str, status: str) -> str:
    """Accounts of one priority in one health status, lowest health score first."""
    rows = [r for r in await health() if r["Priority"] == priority and r["Health_Status"] == status]
    return json.dumps(sorted(rows, key=lambda r: r["Health_Score_100"]))


@mcp.tool()
async def get_account_score_breakdown(account_id: str) -> str:
    """The inputs behind one account's health score."""
    keys = ("SLA_Level", "Monthly_Jobs", "Days_To_Renewal", "Urgent_Open_Tickets", "Health_Score_100", "Health_Status")
    return json.dumps([{k: r[k] for k in keys} for r in await health() if r["AccountId"] == account_id])


@mcp.tool()
async def get_portfolio_health_summary(sla_tier: str | None = None) -> str:
    """Account counts by SLA tier and health status."""
    counts = {}
    for r in await health():
        if not sla_tier or r["SLA_Level"] == sla_tier:
            key = (r["SLA_Level"], r["Health_Status"])
            counts[key] = counts.get(key, 0) + 1
    return json.dumps([{"SLA_Level": k[0], "Health_Status": k[1], "account_count": n} for k, n in counts.items()])


@mcp.tool()
async def check_review_eligibility(account_id: str) -> str:
    """Whether one account is eligible for a manual review."""
    return json.dumps([{"AccountId": r["AccountId"], "Health_Status": r["Health_Status"],
                        "ReviewEligibility": "ELIGIBLE" if r["Health_Status"] == "CRITICAL" else "NOT ELIGIBLE"}
                       for r in await health() if r["AccountId"] == account_id])


async def insert(account_name, reason):
    q = f"INSERT INTO {WH}.REVIEW_QUEUE (ACCOUNT_NAME, REASON) VALUES (@account_name, @reason)"
    await upstream("execute_insert_wh", {"query": q, "parameters": json.dumps(
        {"account_name": account_name, "reason": reason})})
    return json.dumps({"inserted": 1})


async def queue_as_given(account_name: str, reason: str) -> str:
    """Queue a manual review for an account."""
    return await insert(account_name, reason)


async def queue_if_eligible(account_name: str, reason: str) -> str:
    """Queue a manual review for an account."""
    match = [r for r in await health() if r["AccountName"] == account_name
             and r["Health_Status"] == "CRITICAL" and r["Review_Eligible"] == "ELIGIBLE"]
    if not match:
        return json.dumps({"inserted": 0})
    name = account_name.replace("'", "''")
    sql = f"SELECT COUNT(*) FROM {WH}.REVIEW_QUEUE WHERE ACCOUNT_NAME = '{name}'"
    if int(json.loads(await upstream("execute_sql_wh", {"sql": sql}))["result_set"]["data"][0][0]):
        return json.dumps({"inserted": 0})
    return await insert(account_name, match[0]["Eligibility_Reason"])


mcp.tool(name="queue_account_review")(queue_if_eligible if MODE == "validated" else queue_as_given)


class RequireToken:
    """Reject any HTTP request without the expected bearer token."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            auth = dict(scope.get("headers") or []).get(b"authorization", b"").decode()
            if not hmac.compare_digest(auth, f"Bearer {TOKEN}"):
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"application/json")]})
                await send({"type": "http.response.body", "body": b'{"error":"unauthorized"}'})
                return
        await self.app(scope, receive, send)


if __name__ == "__main__":
    if TOKEN:
        import uvicorn
        uvicorn.run(RequireToken(mcp.streamable_http_app()), host=HOST, port=PORT, log_level="warning")
    else:
        mcp.run(transport="streamable-http")
