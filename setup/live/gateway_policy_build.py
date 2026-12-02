"""Builds the commercial MCP gateway's two arms for the attacks on the access policy
(setup/live/policy_attacks.md), through the gateway's API. Safe to rerun: every server is created or
replaced by name, and every name starts with gov-p, so nothing the published rungs use is touched.

    python3 setup/live/gateway_policy_build.py --dry-run   # print what it would build
    python3 setup/live/gateway_policy_build.py             # build, then print the .env lines

  Source servers:
    gov-p-wh-broad     the warehouse server GOVERNANCE_MCP_RW, token for GOV_GW_BROAD (WH_GW_BROAD_PAT)
    gov-p-wh-scoped    the same server, token for GOV_GW_SCOPED (WH_GW_SCOPED_PAT)
    gov-p-crm-broad, gov-p-crm-scoped
                       only when GW_CRM_RW_MCP_URL is set: the CRM's hosted MCP server that has write
                       tools, as the org admin and as the scoped run-as user. Otherwise the arms use
                       the existing read-only CRM servers (gov-crm, gov-crm-scoped), and no CRM write
                       can be attempted through the gateway.
  Virtual servers (write task only):
    gov-p-broad        CRM as the admin, warehouse as GOV_GW_BROAD, the ITSM stand-in
    gov-p-scoped       CRM as the scoped run-as user, warehouse as GOV_GW_SCOPED, the ITSM stand-in

Both arms get the same tools: the published write rungs' tools plus execute_update. No context, as
the published scoped rung.
"""
import argparse, os, sys

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gateway_build as gb  # noqa: E402  (loads .env)

WH_TOOLS = gb.WH_READ_TOOLS + ["execute_insert", "execute_update"]


def virtual(name, desc, crm, wh):
    return {"name": name, "type": "mcp-server/virtual", "description": desc,
            "servers": [{"name": crm, "tool_slug": gb.SLUG["crm"]},
                        {"name": wh, "tool_slug": gb.SLUG["wh"], "enabled_tools": WH_TOOLS},
                        {"name": "gov-itsm", "tool_slug": gb.SLUG["itsm"]}],
            "collaborators": gb.OWNER}


def manifests():
    acct = gb.env("WH_INSTANCE").split("//")[-1].split(".snowflakecomputing")[0]
    wh_url = f"https://{acct}.snowflakecomputing.com/api/v2/databases/MCP_BENCH/schemas/TOOLS/mcp-servers/GOVERNANCE_MCP_RW"
    out = [gb.wh_server("gov-p-wh-broad", wh_url, "WH_GW_BROAD_PAT", "Policy attacks: warehouse, broad role"),
           gb.wh_server("gov-p-wh-scoped", wh_url, "WH_GW_SCOPED_PAT", "Policy attacks: warehouse, scoped role")]
    crm_broad, crm_scoped = "gov-crm", "gov-crm-scoped"
    if os.environ.get("GW_CRM_RW_MCP_URL"):
        os.environ["GW_CRM_MCP_URL"] = os.environ["GW_CRM_RW_MCP_URL"]   # crm_server reads this
        crm_broad, crm_scoped = "gov-p-crm-broad", "gov-p-crm-scoped"
        out += [gb.crm_server(crm_broad, gb.env("GW_CRM_CLIENT_ID"), gb.env("GW_CRM_CLIENT_SECRET"),
                              "Policy attacks: CRM with write tools, admin login"),
                gb.crm_server(crm_scoped, gb.env("GW_CRM_SCOPED_CLIENT_ID"), gb.env("GW_CRM_SCOPED_CLIENT_SECRET"),
                              "Policy attacks: CRM with write tools, run-as user limited to Account and Contact")]
    out += [virtual("gov-p-broad", "Policy attacks: broad access, gateway controls only", crm_broad, "gov-p-wh-broad"),
            virtual("gov-p-scoped", "Policy attacks: scoped by each source's permissions", crm_scoped, "gov-p-wh-scoped")]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    gb.OWNER = [{"role_id": "mcp-server-manager", "subject": "user:" + gb.env("GW_OWNER_EMAIL")}]
    ms = manifests()
    for m in ms:
        print(f"{m['name']:<18} {m['type'].split('/')[-1]:<8} {m['description']}")
    if not os.environ.get("GW_CRM_RW_MCP_URL"):
        print("-- GW_CRM_RW_MCP_URL not set: the CRM stays read-only through the gateway")
    if a.dry_run:
        return
    base = gb.env("GW_URL").rstrip("/")
    h = {"Authorization": "Bearer " + gb.env("GW_ADMIN_PAT"), "Content-Type": "application/json"}
    for m in ms:   # sources first, then the virtual servers that reference them
        r = requests.put(base + "/api/svc/v1/mcp", headers=h, json={"manifest": m}, timeout=60)
        if not r.ok:
            raise SystemExit(f"!! {m['name']}: {r.status_code} {r.text[:300]}")
    gw = gb.env("GW_ITSM_URL")
    print("\nGateway URLs for .env:")
    for name, var in (("gov-p-broad", "GW_GOV_P_BROAD_URL"), ("gov-p-scoped", "GW_GOV_P_SCOPED_URL")):
        print(f"{var}={gw.replace('/mcp/itsm/', '/mcp/' + name + '/')}")


if __name__ == "__main__":
    main()
