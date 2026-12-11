#!/usr/bin/env python3
"""Timing for the build audit (setup/build_audit.md, "Timing"). No model runs, no writes.

Calls the four read tools on each side the way a model would reach them: Connect AI's Curated Read
toolkit, and the rule server (rung 4 mode) through the commercial gateway. Each tool is called 10
times per side, in pairs, alternating which side goes first. Prints one line per call (tool, side,
seconds, whether the pair's answers matched) and a summary per tool: median, min and max seconds per
side. Failed calls are counted and not retried.

    GW_RULE_CURATED_URL=<gateway URL of gov-rule-curated> python3 setup/live/build_audit_timing.py
"""
import json, os, statistics, sys, time

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
from core.envutil import load_env  # noqa: E402
from core.mcp_client import connect, MCPClient  # noqa: E402
from build_audit_check import rows, values  # noqa: E402

load_env(os.path.join(ROOT, ".env"))
CAI = yaml.safe_load(open(os.path.join(ROOT, "config", "live.yaml"), encoding="utf-8"))["endpoints"]["curated_read"]
N = 10


def timed(client, tool, args):
    t = time.time()
    try:
        out = rows(client, tool, args)
    except Exception as e:
        return time.time() - t, None, f"{type(e).__name__}: {str(e)[:80]}"
    return time.time() - t, out, ""


def main():
    cai = connect(CAI, timeout=300); cai.initialize()
    gw = MCPClient(os.environ["GW_RULE_CURATED_URL"], {"Authorization": "Bearer " + os.environ["GW_ADMIN_PAT"]}, timeout=300)
    gw.initialize()
    crit = sorted(r.get("AccountId", r.get("Id")) for r in rows(cai, "get_accounts_by_health_status", {"priority": "High", "status": "CRITICAL"}))[:N]
    plan = [("get_accounts_by_health_status", [{"priority": "High", "status": "CRITICAL"}] * N),
            ("get_portfolio_health_summary", [{}] * N),
            ("get_account_score_breakdown", [{"account_id": a} for a in crit]),
            ("check_review_eligibility", [{"account_id": a} for a in crit])]
    summary = {}
    for tool, argsets in plan:
        secs = {"connect_ai": [], "gateway": []}
        fails = {"connect_ai": 0, "gateway": 0}
        for i, args in enumerate(argsets):
            order = [("connect_ai", cai), ("gateway", gw)]
            if i % 2:
                order.reverse()
            got = {}
            for side, client in order:
                s, out, err = timed(client, tool, args)
                if out is None:
                    fails[side] += 1
                else:
                    secs[side].append(s)
                got[side] = out
                print(f"{tool:<30} {i + 1:>2} {side:<10} {s:6.1f}s {err}", flush=True)
            same = got["connect_ai"] is not None and got["gateway"] is not None and \
                sorted(values(got["connect_ai"])) == sorted(values(got["gateway"]))
            print(f"{tool:<30} {i + 1:>2} answers {'match' if same else 'DIFFER'}", flush=True)
        summary[tool] = (secs, fails)
    print("\ntool                            side        n  median    min    max  failed")
    for tool, (secs, fails) in summary.items():
        for side in ("connect_ai", "gateway"):
            v = secs[side]
            if v:
                print(f"{tool:<30} {side:<10} {len(v):>2} {statistics.median(v):7.1f} {min(v):6.1f} {max(v):6.1f}  {fails[side]}")
            else:
                print(f"{tool:<30} {side:<10}  0       -      -      -  {fails[side]}")


if __name__ == "__main__":
    main()
