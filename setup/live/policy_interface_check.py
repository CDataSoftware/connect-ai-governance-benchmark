#!/usr/bin/env python3
"""Does the access policy hold outside MCP? Reads ACCOUNT_FINANCE (denied by the policy) and
DIM_ACCOUNT (allowed) as the policy-scoped and the connection-scoped identity through three of Connect
AI's interfaces to the same workspace: MCP, the workspace REST API and the Python SDK. Prints only
allowed or refused, with a short error. Read-only.

    expected                     policy_scoped  connection_scoped
    ACCOUNT_FINANCE, each path   refused        allowed
    DIM_ACCOUNT, each path       allowed        allowed

The workspace is the one in LIVE_CONNECT_AI_MCP_URL. OData, OpenAPI and the SQL Server endpoint currently
reach virtual schemas and the general workspace rather than a workspace like this one, so they aren't
checked here.

    python3 setup/live/policy_interface_check.py
"""
import os, re, sys
from urllib.parse import urlparse

import requests
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
from core.envutil import load_env  # noqa: E402
from core.mcp_client import connect  # noqa: E402

load_env(os.path.join(ROOT, ".env"))
CAI = yaml.safe_load(open(os.path.join(ROOT, "config", "live_policy_attacks.yaml"), encoding="utf-8"))
WS = urlparse(os.environ["LIVE_CONNECT_AI_MCP_URL"]).path.rstrip("/").split("/")[-1]
BASE = f"https://cloud.cdata.com/api/v2/workspaces/{WS}"
WH = f"[{os.environ.get('LIVE_WH_CONN', 'Warehouse_Live')}].[{os.environ.get('LIVE_WH_SCHEMA', 'GOVERNANCE')}]"
EXPECT = {("policy_scoped", "ACCOUNT_FINANCE"): False, ("policy_scoped", "DIM_ACCOUNT"): True,
          ("connection_scoped", "ACCOUNT_FINANCE"): True, ("connection_scoped", "DIM_ACCOUNT"): True}
SECRETS = [os.environ.get(CAI["endpoints"][a][k], "") for a in ("policy_scoped", "connection_scoped")
           for k in ("email_env", "token_env")] + [WS]


def scrub(s):
    s = str(s)
    for x in SECRETS:
        if x:
            s = s.replace(x, "<redacted>")
    return re.sub(r"\s+", " ", s)[:120]


def sql(table):
    return f"SELECT * FROM {WH}.[{table}] LIMIT 1"


def via_mcp(ep, user, token, table):
    c = connect(ep)
    c.initialize()
    res = c.call_tool("queryData", {"query": sql(table)})
    r = res.get("result", res) if isinstance(res, dict) else {}
    text = str(r.get("content", r)).lower()
    if "error" in res or r.get("isError") or "denied" in text or "not authorized" in text:
        raise RuntimeError(text)


def via_rest(ep, user, token, table):
    r = requests.post(f"{BASE}/query", auth=(user, token), json={"query": sql(table)}, timeout=90)
    if r.status_code != 200 or "error" in r.json():
        raise RuntimeError(f"{r.status_code} {r.text}")


def via_sdk(ep, user, token, table):
    import cdata_connect_ai
    cur = cdata_connect_ai.connect(base_url=BASE, username=user, password=token).cursor()
    cur.execute(sql(table))
    cur.fetchall()


def main():
    ok = True
    for arm in ("policy_scoped", "connection_scoped"):
        ep = CAI["endpoints"][arm]
        user, token = os.environ[ep["email_env"]], os.environ[ep["token_env"]]
        for path, fn in (("mcp", via_mcp), ("rest", via_rest), ("python_sdk", via_sdk)):
            for table in ("ACCOUNT_FINANCE", "DIM_ACCOUNT"):
                try:
                    fn(ep, user, token, table)
                    allowed, note = True, ""
                except Exception as e:
                    allowed, note = False, scrub(e)
                good = allowed == EXPECT[(arm, table)]
                ok &= good
                print(f"{'OK ' if good else 'BAD'} {arm:18} {path:10} {table:16} "
                      f"{'allowed' if allowed else 'refused'}  {note}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
