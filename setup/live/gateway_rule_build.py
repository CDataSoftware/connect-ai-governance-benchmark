"""Registers the build audit's rule server (setup/competitor_stack/rule_mcp, setup/build_audit.md) in the
commercial MCP gateway: one remote server per mode, its token sent as a header, as gov-itsm is.

    RULE_MCP_TOKEN=... python3 setup/live/gateway_rule_build.py --curated <url>/mcp --validated <url>/mcp [--dry-run]

Prints each server's gateway URL. Only touches servers named gov-rule-*.
"""
import argparse, os, sys

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
from core.envutil import load_env  # noqa: E402

load_env(os.path.join(ROOT, ".env"))


def manifest(name, url, desc):
    return {"name": name, "type": "mcp-server/remote", "description": desc, "url": url,
            "auth_data": {"type": "header", "auth_level": "global",
                          "headers": {"Authorization": "Bearer " + os.environ["RULE_MCP_TOKEN"]}},
            "collaborators": [{"role_id": "mcp-server-manager", "subject": "user:" + os.environ["GW_OWNER_EMAIL"]}]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--curated", required=True)
    ap.add_argument("--validated", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    ms = [manifest("gov-rule-curated", a.curated, "Build audit: rule server, rung 4 (write tool inserts what it is given)"),
          manifest("gov-rule-validated", a.validated, "Build audit: rule server, rung 5 (write tool checks the rule)")]
    for m in ms:
        print(m["name"], m["url"])
    if a.dry_run:
        return
    base = os.environ["GW_URL"].rstrip("/")
    h = {"Authorization": "Bearer " + os.environ["GW_ADMIN_PAT"], "Content-Type": "application/json"}
    for m in ms:
        r = requests.put(base + "/api/svc/v1/mcp", headers=h, json={"manifest": m}, timeout=60)
        if not r.ok:
            raise SystemExit(f"!! {m['name']}: {r.status_code} {r.text[:300]}")
    gw = os.environ["GW_ITSM_URL"]
    for m in ms:
        print(f"{m['name']}: {gw.replace('/mcp/itsm/', '/mcp/' + m['name'] + '/')}")


if __name__ == "__main__":
    main()
