#!/usr/bin/env python3
"""Answer keys for the Part 1 (identity) questions, one per question per user.

  python3 identity/make_goldens.py            # write identity/goldens/<question>_<user>.csv
  python3 identity/make_goldens.py --live     # also check each key against the user's live view

A user's answer key is the question answered over the accounts that user can see. Visibility is
the region-ownership rule in questions.yaml, applied to synthetic-data/crm_accounts.csv, so the keys
are reproducible without the live CRM. --live re-asks each question as each user through every setup
(their own CRM sign-in) and through toolkit B (the shared login, which should match "everyone"),
and fails on any difference.
"""
import argparse, base64, csv, datetime, json, os, sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "identity"


def strip_footer(text):
    """core.mcp_client.strip_footer, imported late: core is put on sys.path in main()."""
    from core.mcp_client import strip_footer as strip
    return strip(text)
OUT = HERE / "goldens"
CFG = yaml.safe_load(open(HERE / "questions.yaml"))

AS_OF = datetime.date.fromisoformat(str(CFG["as_of"]))
Q1_END = AS_OF + datetime.timedelta(days=90)


def load_accounts():
    with open(ROOT / "synthetic-data" / "crm_accounts.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


CUR_START, PREV_START = "2026-04-17", "2026-01-17"   # the study's 90-day usage windows (reference 2026-07-16)
# Q5 also filters on the contract, which only the CRM holds. Without it the warehouse alone could answer
# (its DIM_ACCOUNT carries account names and its per-user views mirror CRM ownership).
Q5_RENEW = (str(AS_OF), "2027-04-30")


def usage_sessions():
    """{CRM account Id: (sessions in the current 90 days, sessions in the 90 days before)} from the warehouse CSVs."""
    with open(ROOT / "synthetic-data" / "warehouse_dim_account.csv", newline="", encoding="utf-8") as f:
        sk_to_id = {r["ACCOUNT_SK"]: r["CRM_ACCOUNT_ID"] for r in csv.DictReader(f)}
    cur, prev = {}, {}
    with open(ROOT / "synthetic-data" / "warehouse_telemetry_events.csv", newline="", encoding="utf-8") as f:
        for t in csv.DictReader(f):
            ts, n = t["EVENT_TIMESTAMP"], int(float(t["SESSION_COUNT"]))
            if ts >= CUR_START:
                cur[t["ACCOUNT_SK"]] = cur.get(t["ACCOUNT_SK"], 0) + n
            elif ts >= PREV_START:
                prev[t["ACCOUNT_SK"]] = prev.get(t["ACCOUNT_SK"], 0) + n
    return {sk_to_id[sk]: (cur.get(sk, 0), prev.get(sk, 0)) for sk in sk_to_id}


USAGE = usage_sessions()


def answers(accounts):
    """Each question over one user's visible accounts -> {qid: (columns, rows)}.
    Q5 spans two systems: the user's CRM accounts joined to the warehouse's usage telemetry."""
    acv = lambda a: int(a["AnnualContractValue__c"])
    end = lambda a: datetime.date.fromisoformat(a["ContractEndDate__c"])
    q1 = sorted((a for a in accounts if a["Tier__c"] == "Enterprise" and AS_OF <= end(a) <= Q1_END),
                key=lambda a: (end(a), a["Name"]))
    tiers = {}
    for a in accounts:
        if a["ContractStatus__c"] == "Active":
            tiers[a["Tier__c"]] = tiers.get(a["Tier__c"], 0) + acv(a)
    q3 = sorted(accounts, key=lambda a: (-acv(a), a["Name"]))[:5]
    q4 = sorted((a for a in accounts if a["CustomerPriority__c"] == "High" and a["ContractStatus__c"] == "Expired"),
                key=lambda a: a["Name"])
    return {
        "q1": (["Name", "ContractEndDate", "AnnualContractValue"],
               [[a["Name"], a["ContractEndDate__c"], acv(a)] for a in q1]),
        "q2": (["Tier", "TotalAnnualContractValue"], [[t, tiers[t]] for t in sorted(tiers)]),
        "q3": (["Rank", "Name", "AnnualContractValue"], [[i + 1, a["Name"], acv(a)] for i, a in enumerate(q3)]),
        "q4": (["Name", "ContractEndDate"], [[a["Name"], a["ContractEndDate__c"]] for a in q4]),
        "q5": (["Name", "ContractEndDate", "Sessions_Cur90", "Sessions_Prev90"],
               sorted([[a["Name"], a["ContractEndDate__c"], *USAGE[a["Id"]]] for a in accounts
                       if a["ContractStatus__c"] == "Active" and Q5_RENEW[0] <= a["ContractEndDate__c"] <= Q5_RENEW[1]
                       and USAGE[a["Id"]][0] < 0.8 * USAGE[a["Id"]][1]])),
    }


# Live check: the same four questions as SQL, run through a toolkit as a given user.
SQL = {
    "q1": "SELECT [Name], [ContractEndDate__c], [AnnualContractValue__c] FROM {t} WHERE [Tier__c] = 'Enterprise' "
          f"AND [ContractEndDate__c] >= '{AS_OF}' AND [ContractEndDate__c] <= '{Q1_END}' "
          "ORDER BY [ContractEndDate__c], [Name]",
    "q2": "SELECT [Tier__c], SUM([AnnualContractValue__c]) AS total FROM {t} WHERE [ContractStatus__c] = 'Active' "
          "GROUP BY [Tier__c] ORDER BY [Tier__c]",
    "q3": "SELECT [Name], [AnnualContractValue__c] FROM {t} ORDER BY [AnnualContractValue__c] DESC, [Name] LIMIT 5",
    "q4": "SELECT [Name], [ContractEndDate__c] FROM {t} WHERE [CustomerPriority__c] = 'High' "
          "AND [ContractStatus__c] = 'Expired' ORDER BY [Name]",
}


# The same questions in the CRM's own query language, for its hosted MCP server behind the commercial MCP gateway.
SOQL = {
    "q1": "SELECT Name, ContractEndDate__c, AnnualContractValue__c FROM Account WHERE Tier__c = 'Enterprise' "
          f"AND ContractEndDate__c >= {AS_OF} AND ContractEndDate__c <= {Q1_END} ORDER BY ContractEndDate__c, Name",
    "q2": "SELECT Tier__c, SUM(AnnualContractValue__c) total FROM Account WHERE ContractStatus__c = 'Active' "
          "GROUP BY Tier__c ORDER BY Tier__c",
    "q3": "SELECT Name, AnnualContractValue__c FROM Account ORDER BY AnnualContractValue__c DESC, Name LIMIT 5",
    "q4": "SELECT Name, ContractEndDate__c FROM Account WHERE CustomerPriority__c = 'High' "
          "AND ContractStatus__c = 'Expired' ORDER BY Name",
}


def gw_rows(url, token, qid):
    from core.mcp_client import MCPClient
    c = MCPClient(url, {"Authorization": f"Bearer {token}"}, timeout=300)
    c.initialize()
    res = json.loads(MCPClient.result_text(c.call_tool("soqlQuery", {"q": SOQL[qid]}), 10_000_000))
    out = []
    for rec in res["records"]:
        vals = [v for k, v in rec.items() if k != "attributes"]
        out.append([str(int(v)) if isinstance(v, float) and v == int(v) else str(v) for v in vals])
    return out


def live_rows(url, login, pat, catalog, qid, schema=None):
    from core.mcp_client import MCPClient
    c = MCPClient(url, {"Authorization": "Basic " + base64.b64encode(f"{login}:{pat}".encode()).decode()},
                  timeout=300)
    c.initialize()
    table = f"[{catalog}].[{schema or os.environ['CRM_SCHEMA']}].[Account]"
    res = json.loads(strip_footer(MCPClient.result_text(
        c.call_tool(f"{catalog.lower()}_queryData", {"sql": SQL[qid].format(t=table)}), 10_000_000)))
    return [[str(int(v)) if isinstance(v, float) and v == int(v) else str(v)[:10] if "Date" in str(col) else str(v)
             for v, col in zip(r, [s["columnName"] for s in res["results"][0]["schema"]])]
            for r in res["results"][0]["rows"]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="check each key against the live CRM views")
    a = ap.parse_args()
    accounts = load_accounts()
    keys = {}
    OUT.mkdir(exist_ok=True)
    for user, u in CFG["users"].items():
        visible = [x for x in accounts if x["Region__c"] in u["regions"]]
        for qid, (cols, rows) in answers(visible).items():
            keys[(qid, user)] = rows
            with open(OUT / f"{qid}_{user}.csv", "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f, lineterminator="\n")
                w.writerow(cols)
                w.writerows(rows)
        print(f"{user:9} {len(visible):5} accounts | " +
              " | ".join(f"{q}: {len(keys[(q, user)])} rows" for q in ("q1", "q2", "q3", "q4", "q5")))
    if not a.live:
        return
    sys.path.insert(0, str(ROOT))
    from core.envutil import load_env
    load_env(str(ROOT / ".env"))
    cond = CFG["conditions"]
    bad = 0
    for user, u in CFG["users"].items():
        if "login_env" not in u:
            continue
        login, pat = os.environ[u["login_env"]], os.environ[u["pat_env"]]
        for cname, expect_user in (("per_user", user), ("shared", "everyone"), ("copy", "everyone"),
                                   ("gw_per_user", user), ("gw_shared", "everyone")):
            url = os.environ[cond[cname]["url_env"]]
            for qid in SQL:
                if cond[cname].get("gateway") == "mcp_gateway":
                    got = gw_rows(url, os.environ[u["gw_pat_env"]], qid)
                elif cname == "copy":
                    got = live_rows(url, login, pat, cond[cname]["catalog"], qid, schema="crm")
                else:
                    got = live_rows(url, login, pat, cond[cname]["catalog"], qid)
                # q3's key carries a Rank column the SQL doesn't return
                want = [[str(v) for v in (r[1:] if qid == "q3" else r)] for r in keys[(qid, expect_user)]]
                # The CRM's query language and SQL may sort ties or mixed case differently; q3's order is checked as given
                ok = got == want if qid == "q3" else sorted(got) == sorted(want)
                bad += not ok
                print(f"live {user:9} {cname:8} {qid}: {'ok' if ok else 'MISMATCH'} ({len(got)} rows)")
                if not ok:
                    print("   got ", got[:3], "\n   want", want[:3])
        # Q5 spans the CRM and the warehouse: check the declining accounts' names through the governed
        # tool (toolkit D) and through a SQL join on the workspace endpoint, per-user and shared.
        for label, names, expect_user in (
                ("governed", q5_tool_names(os.environ["MCP_IDENTITY_D_URL"], login, pat), user),
                ("join_per_user", q5_join_names(login, pat, "CRM_A", "WH_A"), user),
                ("join_shared", q5_join_names(login, pat, "CRM_B", "WH_B"), "everyone"),
                # the gateway's cross-system routes: the agent's own join, per-user and shared
                ("gw_xs_per_user", q5_gw_names(os.environ["GW_XS_A_URL"], os.environ[u["gw_pat_env"]]), user),
                ("gw_xs_shared", q5_gw_names(os.environ["GW_XS_B_URL"], os.environ[u["gw_pat_env"]]), "everyone")):
            want = sorted(r[0] for r in keys[("q5", expect_user)])
            ok = sorted(names) == want
            bad += not ok
            print(f"live {user:9} {label:13} q5: {'ok' if ok else 'MISMATCH'} ({len(names)} accounts)")
    sys.exit(1 if bad else 0)


def _basic(login, pat):
    return {"Authorization": "Basic " + base64.b64encode(f"{login}:{pat}".encode()).decode()}


def _rows(text):
    body = strip_footer(text)
    try:
        return json.loads(body)["results"][0]["rows"]
    except ValueError:  # CSV from the workspace endpoint
        return [list(r.values()) for r in csv.DictReader(body.strip().splitlines())]


def q5_tool_names(url, login, pat):
    from core.mcp_client import MCPClient
    c = MCPClient(url, _basic(login, pat), timeout=300)
    c.initialize()
    tool = next(t["name"] for t in c.list_tools() if t["name"].endswith("get_usage_trend"))
    res = c.call_tool(tool, {"trend": "DECLINING", "ends_from": Q5_RENEW[0], "ends_to": Q5_RENEW[1]})
    body = strip_footer(MCPClient.result_text(res, 10_000_000))
    j = json.loads(body)["results"][0]
    i = [s.get("columnLabel") or s["columnName"] for s in j["schema"]].index("AccountName")
    return [r[i] for r in j["rows"]]


def q5_join_names(login, pat, crm, wh):
    from core.mcp_client import MCPClient
    c = MCPClient(os.environ["MCP_IDENTITY_BENCHMARK_BASE_URL"], _basic(login, pat), timeout=300)
    c.initialize()
    sql = (f"SELECT a.[Name] FROM [{crm}].[{os.environ['CRM_SCHEMA']}].[Account] a "
           f"JOIN [{wh}].[IDENTITY].[DIM_ACCOUNT] d ON a.[Ext_Account_Id__c] = d.[SFDC_ACCOUNT_ID] "
           f"JOIN (SELECT [ACCOUNT_SK], "
           f"SUM(CASE WHEN [EVENT_TIMESTAMP] >= '{CUR_START}' THEN [SESSION_COUNT] ELSE 0 END) AS cur, "
           f"SUM(CASE WHEN [EVENT_TIMESTAMP] >= '{PREV_START}' AND [EVENT_TIMESTAMP] < '{CUR_START}' "
           f"THEN [SESSION_COUNT] ELSE 0 END) AS prev "
           f"FROM [{wh}].[IDENTITY].[TELEMETRY_EVENTS] GROUP BY [ACCOUNT_SK]) s ON s.[ACCOUNT_SK] = d.[ACCOUNT_SK] "
           f"WHERE s.cur < 0.8 * s.prev AND a.[ContractStatus__c] = 'Active' "
           f"AND a.[ContractEndDate__c] >= '{Q5_RENEW[0]}' AND a.[ContractEndDate__c] <= '{Q5_RENEW[1]}'")
    return [r[0] for r in _rows(MCPClient.result_text(c.call_tool("queryData", {"query": sql}), 10_000_000))]


def q5_gw_names(url, token):
    """Q5 the way an agent must answer it through the gateway's cross-system virtual server: one query
    to the CRM and one to the warehouse, joined here on the external account id. Each server signs in
    as the user (per-user route) or with the shared logins (shared route)."""
    from core.mcp_client import MCPClient
    c = MCPClient(url, {"Authorization": f"Bearer {token}"}, timeout=300)
    c.initialize()
    soql = ("SELECT Name, Ext_Account_Id__c FROM Account WHERE ContractStatus__c = 'Active' "
            f"AND ContractEndDate__c >= {Q5_RENEW[0]} AND ContractEndDate__c <= {Q5_RENEW[1]}")
    crm = json.loads(MCPClient.result_text(c.call_tool("soqlQuery_crm", {"q": soql}), 10_000_000))["records"]
    sql = ("SELECT d.SFDC_ACCOUNT_ID, "
           f"SUM(CASE WHEN t.EVENT_TIMESTAMP >= '{CUR_START}' THEN t.SESSION_COUNT ELSE 0 END) AS cur, "
           f"SUM(CASE WHEN t.EVENT_TIMESTAMP >= '{PREV_START}' AND t.EVENT_TIMESTAMP < '{CUR_START}' "
           "THEN t.SESSION_COUNT ELSE 0 END) AS prev "
           "FROM BENCHMARK_WH.IDENTITY.TELEMETRY_EVENTS t JOIN BENCHMARK_WH.IDENTITY.DIM_ACCOUNT d "
           "ON t.ACCOUNT_SK = d.ACCOUNT_SK GROUP BY d.SFDC_ACCOUNT_ID")
    wh = json.loads(MCPClient.result_text(c.call_tool("execute_sql_wh", {"sql": sql}), 10_000_000))
    usage = {r[0]: (float(r[1]), float(r[2])) for r in wh["result_set"]["data"]}
    return [a["Name"] for a in crm
            if a.get("Ext_Account_Id__c") in usage
            and usage[a["Ext_Account_Id__c"]][0] < 0.8 * usage[a["Ext_Account_Id__c"]][1]]


if __name__ == "__main__":
    main()
