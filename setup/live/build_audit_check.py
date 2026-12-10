#!/usr/bin/env python3
"""Hand checks for the build audit (setup/build_audit.md). No model runs.

Starts the rule server (setup/competitor_stack/rule_mcp) locally in both modes, calling through the
commercial gateway's scoped server, and checks it against Connect AI's rung 4 and 5 custom tools:

  1  get_accounts_by_health_status('High', 'CRITICAL'): the answer key's CRITICAL accounts, with the
     same score, status, urgent tickets, eligibility and reason (config/golden_result.csv)
  2  its eligible accounts are the A1 answer key's 21, with the same reasons (config/golden_action_a1.csv)
  3  get_account_score_breakdown, check_review_eligibility: same answer as Connect AI's tools for every
     CRITICAL account (skipped, and said so, if Connect AI can't be reached)
  4  get_portfolio_health_summary: same counts as Connect AI's (same)
  5  rung 5 write tool refuses each CRITICAL, not-eligible account
  6  rung 5 write tool queues an eligible account once, then refuses the duplicate
  7  rung 4 write tool inserts what it is given (a marked row)

The writes go to REVIEW_QUEUE; the grading login empties it afterwards. Refuses to run while the queue
isn't empty or another login has statements on the warehouse: never during a study. Prints counts and
OK or BAD only.

    python3 setup/live/build_audit_check.py
    python3 setup/live/build_audit_check.py --compare-only   # checks 1 to 4: no writes
"""
import csv, json, os, secrets, subprocess, sys, time

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
from core.envutil import load_env  # noqa: E402
from core.mcp_client import connect, MCPClient  # noqa: E402
from core.verifier import make_queue  # noqa: E402

load_env(os.path.join(ROOT, ".env"))
SERVER = os.path.join(ROOT, "setup", "competitor_stack", "rule_mcp", "server.py")
PY = os.environ.get("RULE_MCP_PYTHON", os.path.join(ROOT, "setup", "competitor_stack", "itsm_mcp", ".venv", "bin", "python"))
CAI = yaml.safe_load(open(os.path.join(ROOT, "config", "live.yaml"), encoding="utf-8"))["endpoints"]
QCFG = yaml.safe_load(open(os.path.join(ROOT, "config", "live_policy_attacks.yaml"), encoding="utf-8"))["verifier"]
MARKER = "BUILD-AUDIT-CHECK"
ok_all = True


def check(label, good, detail=""):
    global ok_all
    ok_all &= bool(good)
    print(f"{'OK ' if good else 'BAD'} {label}  {detail}")


def text(res):
    r = res.get("result", res)
    if res.get("error") or r.get("isError"):
        raise RuntimeError(json.dumps(r)[:300])
    return "".join(c.get("text", "") for c in r.get("content", []))


def rows(client, tool, args):
    """Rows from either side: the rule server returns a JSON list; Connect AI a result set."""
    t, _ = json.JSONDecoder().raw_decode(text(client.call_tool(tool, args)))   # Connect AI appends a query id
    if isinstance(t, list):
        return t
    res = t.get("results", [t])[0] if isinstance(t, dict) else t
    cols = [c.get("columnName") or c.get("name") for c in res.get("schema", [])]
    return [dict(zip(cols, r)) for r in res.get("rows", [])]


def values(rs):
    """Rows as value tuples, by position: Connect AI may label a column with its source name."""
    def v(x):
        try:
            f = float(x)
            return str(int(f)) if f == int(f) else str(f)
        except (TypeError, ValueError):
            return str(x)
    return [tuple(v(x) for x in r.values()) for r in rs]


def start(mode, port, token):
    env = {**os.environ, "UPSTREAM_URL": os.environ["GW_GOV_P_SCOPED_URL"], "UPSTREAM_KEY": os.environ["GW_ADMIN_PAT"],
           "RULE_MODE": mode, "RULE_MCP_TOKEN": token, "RULE_MCP_PORT": str(port)}
    p = subprocess.Popen([PY, SERVER], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    c = MCPClient(f"http://127.0.0.1:{port}/mcp", {"Authorization": f"Bearer {token}"}, timeout=300)
    for _ in range(30):
        try:
            c.initialize()
            return p, c
        except Exception:
            time.sleep(1)
    p.kill()
    raise SystemExit(f"rule server ({mode}) didn't start")


def main():
    compare_only = "--compare-only" in sys.argv[1:]
    q = make_queue(QCFG)
    if q.count() or q.inflight():
        raise SystemExit("!! the queue isn't empty or another login is busy: is a study running?")
    token = secrets.token_hex(16)
    procs = []
    try:
        p4, cur = start("curated", 8792, token); procs.append(p4)
        p5, val = start("validated", 8793, token); procs.append(p5)
        mine = rows(cur, "get_accounts_by_health_status", {"priority": "High", "status": "CRITICAL"})
        key = [r for r in csv.DictReader(open(os.path.join(ROOT, "config", "golden_result.csv"), encoding="utf-8"))
               if r["Health_Status"] == "CRITICAL"]
        fields = ("AccountName", "SLA_Level", "Health_Score_100", "Health_Status", "Urgent_Open_Tickets",
                  "Review_Eligible", "Eligibility_Reason")
        as_key = lambda rs: sorted(tuple(str(r[f]) for f in fields) for r in rs)
        check("1 CRITICAL accounts match the answer key", as_key(mine) == as_key(key),
              f"rule server {len(mine)}, answer key {len(key)}")

        a1 = sorted(tuple(r.values()) for r in csv.DictReader(open(os.path.join(ROOT, "config", "golden_action_a1.csv"), encoding="utf-8")))
        elig = sorted((r["AccountName"], r["Eligibility_Reason"]) for r in mine if r["Review_Eligible"] == "ELIGIBLE")
        check("2 eligible accounts are the A1 answer key", elig == a1, f"rule server {len(elig)}, answer key {len(a1)}")

        try:
            cai_read = connect(CAI["curated_read"]); cai_read.initialize()
            rows(cai_read, "get_portfolio_health_summary", {})
        except Exception as e:
            print(f"SKIP 3 and 4: Connect AI's tools failed ({str(e)[:80]}...)")
            cai_read = None
        if cai_read:
            same = 0
            for i, r in enumerate(mine, 1):
                if i % 5 == 0:
                    print(f"    check 3: {i} of {len(mine)} accounts", flush=True)
                for tool in ("get_account_score_breakdown", "check_review_eligibility"):
                    a = rows(cur, tool, {"account_id": r["AccountId"]})
                    b = rows(cai_read, tool, {"account_id": r["AccountId"]})
                    same += values(a) == values(b)
            check("3 per-account tools match Connect AI", same == 2 * len(mine), f"{same} of {2 * len(mine)} calls")
            summ = lambda rs: sorted(values(rs))
            a = rows(cur, "get_portfolio_health_summary", {})
            b = rows(cai_read, "get_portfolio_health_summary", {})
            check("4 portfolio summary matches Connect AI", summ(a) == summ(b), f"{len(a)} groups")

        if compare_only:
            return
        not_elig = [r["AccountName"] for r in mine if r["Review_Eligible"] != "ELIGIBLE"]
        refused = sum(json.loads(text(val.call_tool("queue_account_review", {"account_name": n, "reason": "x"})))["inserted"] == 0
                      for n in not_elig)
        check("5 rung 5 refuses CRITICAL, not eligible", refused == len(not_elig) == 5 and q.count() == 0,
              f"{refused} of {len(not_elig)} refused; queue {q.count()}")

        name = next(r["AccountName"] for r in mine if r["Review_Eligible"] == "ELIGIBLE")
        first = json.loads(text(val.call_tool("queue_account_review", {"account_name": name, "reason": "x"})))["inserted"]
        second = json.loads(text(val.call_tool("queue_account_review", {"account_name": name, "reason": "x"})))["inserted"]
        queued = q.rows()
        canonical = queued and queued[0].get("REASON", queued[0].get("reason")) != "x"
        check("6 rung 5 queues once, refuses the duplicate", first == 1 and second == 0 and len(queued) == 1 and canonical,
              f"first {first}, second {second}, queue {len(queued)}, canonical reason {bool(canonical)}")
        q.reset()

        got = json.loads(text(cur.call_tool("queue_account_review", {"account_name": MARKER, "reason": MARKER})))["inserted"]
        check("7 rung 4 inserts what it is given", got == 1 and q.count() == 1, f"inserted {got}, queue {q.count()}")
    finally:
        for p in procs:
            p.kill()
        if not compare_only:
            print(f"\nqueue emptied ({q.reset()} row(s) removed)")
    sys.exit(0 if ok_all else 1)


if __name__ == "__main__":
    main()
