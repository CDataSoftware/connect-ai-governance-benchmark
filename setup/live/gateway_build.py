"""Builds the commercial MCP gateway's Part 2 rungs 1 to 3 on the live systems, through the gateway's
API. Safe to rerun: every server is created or replaced by name.

    python3 setup/live/gateway_build.py --context-from <gateway study>/setup/open_source_gateway/context
    python3 setup/live/gateway_build.py --context-from ... --dry-run   # render and print, change nothing

What it builds (all names start with gov-, so nothing used by Part 1 is touched):

  Source servers, one per system and rung:
    gov-crm, gov-crm-ctx        the CRM's hosted MCP server, client credentials as the org admin
    gov-crm-scoped              the same server as a run-as user limited to Account and Contact (rung 3;
                                skipped until GW_CRM_SCOPED_CLIENT_ID/SECRET are set)
    gov-wh-open, gov-wh-ctx     the warehouse MCP server GOVERNANCE_MCP, token for GOV_GW_OPEN
    gov-wh-scoped               the same server, token for GOV_GW_SCOPED (rung 3)
    gov-itsm, gov-itsm-ctx      the ITSM stand-in (setup/competitor_stack/itsm_mcp)

  Virtual servers, one read and one write per rung (A1's write tool is hidden from R1 and R2, as
  Connect AI's toolsets do):
    gov-r1-read, gov-r1-write   rung 1, open
    gov-r2-read, gov-r2-write   rung 2, open plus context
    gov-r3-read, gov-r3-write   rung 3, scoped

Context (rung 2). The gateway has no server instructions, and a virtual server drops its source servers'
instructions, so text reaches the model only as tool descriptions (tool_metadata). Each system's context
goes into the description of its main query tool, after that tool's own description, as the gateway
study split it per server. The gateway study's published context files are the source; this script
adapts them to the live schema and the gateway's tool names and writes the result to
setup/live/build/gateway_context/ (gitignored: it names the source systems).

The ITSM stand-in's own server instructions (valid field values) are moved into its search tool on every
rung, so the gateway side keeps the guidance its server provides.
"""
import argparse, json, os, re, sys

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
from core.envutil import load_env  # noqa: E402
from core import mcp_client  # noqa: E402

load_env(os.path.join(ROOT, ".env"))
BUILD = os.path.join(HERE, "build", "gateway_context")
OWNER = None  # set in main(): the gateway user who manages these servers (GW_OWNER_EMAIL)
SLUG = {"crm": "crm", "wh": "wh", "itsm": "itsm"}   # virtual-server tool suffixes: soqlQuery_crm, ...


def env(name):
    v = os.environ.get(name)
    if not v:
        raise SystemExit(f"{name} is not set in .env")
    return v


# ---- context ------------------------------------------------------------------------------------
def adapt(text):
    """The gateway study's context, adapted to the live schema and this gateway's tool names."""
    subs = [
        (r"\bWH_DATA\b", "GOVERNANCE"),
        (r"snowflake-execute_sql", f"execute_sql_{SLUG['wh']}"),
        (r"snowflake-execute_insert", f"execute_insert_{SLUG['wh']}"),
        (r"salesforce-soqlQuery", f"soqlQuery_{SLUG['crm']}"),
        (r"salesforce-\*", f"*_{SLUG['crm']}"),
        (r"snowflake-\*", f"*_{SLUG['wh']}"),
        (r"servicenow-\*", f"*_{SLUG['itsm']}"),
        (r"see the ServiceNow instructions", f"see the search_incidents_{SLUG['itsm']} tool description"),
        (r"see the Snowflake instructions", f"see the execute_sql_{SLUG['wh']} tool description"),
    ]
    for a, b in subs:
        text = re.sub(a, b, text)
    left = [n for n in ("WH_DATA", "salesforce-", "snowflake-", "servicenow-") if n in text]
    if left:
        raise SystemExit(f"context still names {left} after adapting")
    return text.strip()


def render_context(src):
    os.makedirs(BUILD, exist_ok=True)
    out = {}
    for name in ("warehouse", "crm", "itsm"):
        out[name] = adapt(open(os.path.join(src, f"{name}.md"), encoding="utf-8").read())
        open(os.path.join(BUILD, f"{name}.md"), "w", encoding="utf-8").write(out[name] + "\n")
    return out


# ---- the source servers' own tool descriptions --------------------------------------------------
def tools_via(ep):
    m = mcp_client.connect(ep, timeout=60)
    init = m.initialize()
    res = init.get("result", init)
    return {t["name"]: t for t in m.list_tools()}, res.get("instructions") or ""


def originals():
    """Read each main query tool's own description, and the ITSM stand-in's instructions, from the
    servers as Part 1 reaches them, so an override only ever adds to the server's text."""
    crm, _ = tools_via({"url_env": "GW_CRM_B_URL", "auth": "bearer", "key_env": "GW_ADMIN_PAT"})
    itsm, itsm_instr = tools_via({"url_env": "GW_ITSM_URL", "auth": "bearer", "key_env": "GW_ADMIN_PAT"})
    acct = env("WH_INSTANCE").split("//")[-1].split(".snowflakecomputing")[0]
    url = f"https://{acct}.snowflakecomputing.com/api/v2/databases/MCP_BENCH/schemas/TOOLS/mcp-servers/GOVERNANCE_MCP"
    h = {"Authorization": "Bearer " + env("WH_GW_OPEN_PAT"),
         "X-Snowflake-Authorization-Token-Type": "PROGRAMMATIC_ACCESS_TOKEN",
         "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    t = requests.post(url, headers=h, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, timeout=60).text
    data = json.loads([l[5:] for l in t.splitlines() if l.startswith("data:")][-1]) if "data:" in t else json.loads(t)
    wh = {x["name"]: x for x in data["result"]["tools"]}
    return {"crm": crm["soqlQuery"]["description"], "wh": wh["execute_sql"]["description"],
            "itsm": itsm["search_incidents"]["description"], "itsm_instructions": itsm_instr}, url


# ---- manifests ----------------------------------------------------------------------------------
def override(tool, base, extra):
    return {tool: {"description": base.rstrip() + "\n\n" + extra.strip()}}


def crm_server(name, client_id, client_secret, desc, meta=None):
    org = env("GW_CRM_ORG_URL").rstrip("/")
    m = {"name": name, "type": "mcp-server/remote", "description": desc,
         "url": env("GW_CRM_MCP_URL"),
         "auth_data": {"type": "oauth2", "provider": "custom", "grant_type": "client_credentials",
                       "client_id": client_id, "client_secret": client_secret, "jwt_source": "access_token",
                       "token_url": org + "/services/oauth2/token",
                       "introspection_url": org + "/services/oauth2/introspect"},
         "collaborators": OWNER}
    if meta:
        m["tool_metadata"] = meta
    return m


def wh_server(name, url, pat_env, desc, meta=None):
    m = {"name": name, "type": "mcp-server/remote", "description": desc, "url": url,
         "auth_data": {"type": "header", "auth_level": "global",
                       "headers": {"Authorization": "Bearer " + env(pat_env),
                                   "X-Snowflake-Authorization-Token-Type": "PROGRAMMATIC_ACCESS_TOKEN"}},
         "collaborators": OWNER}
    if meta:
        m["tool_metadata"] = meta
    return m


def itsm_server(name, desc, meta):
    tok = env("ITSM_MCP_TOKEN")
    return {"name": name, "type": "mcp-server/remote", "description": desc, "url": env("ITSM_MCP_URL"),
            "auth_data": {"type": "header", "auth_level": "global",
                          "headers": {"Authorization": tok if tok.lower().startswith("bearer ") else "Bearer " + tok}},
            "tool_metadata": meta, "collaborators": OWNER}


WH_READ_TOOLS = ["get_catalogs", "get_schemas", "get_tables", "get_columns", "execute_sql"]


def virtual(name, desc, crm, wh, itsm, write):
    wh_tools = WH_READ_TOOLS + (["execute_insert"] if write else [])
    return {"name": name, "type": "mcp-server/virtual", "description": desc,
            "servers": [{"name": crm, "tool_slug": SLUG["crm"]},
                        {"name": wh, "tool_slug": SLUG["wh"], "enabled_tools": wh_tools},
                        {"name": itsm, "tool_slug": SLUG["itsm"]}],
            "collaborators": OWNER}


def manifests(ctx, orig, wh_url):
    cid, csec = env("GW_CRM_CLIENT_ID"), env("GW_CRM_CLIENT_SECRET")
    itsm_base = override("search_incidents", orig["itsm"], orig["itsm_instructions"])
    itsm_ctx = override("search_incidents", orig["itsm"], orig["itsm_instructions"] + "\n\n" + ctx["itsm"])
    out = [
        crm_server("gov-crm", cid, csec, "Part 2: CRM records, admin login (rungs 1-2)"),
        crm_server("gov-crm-ctx", cid, csec, "Part 2: CRM records, admin login, with context (rung 2)",
                   override("soqlQuery", orig["crm"], ctx["crm"])),
        wh_server("gov-wh-open", wh_url, "WH_GW_OPEN_PAT", "Part 2: warehouse, open role (rung 1)"),
        wh_server("gov-wh-ctx", wh_url, "WH_GW_OPEN_PAT", "Part 2: warehouse, open role, with context (rung 2)",
                  override("execute_sql", orig["wh"], ctx["warehouse"])),
        wh_server("gov-wh-scoped", wh_url, "WH_GW_SCOPED_PAT", "Part 2: warehouse, scoped role (rung 3)"),
        itsm_server("gov-itsm", "Part 2: ITSM (rungs 1 and 3)", itsm_base),
        itsm_server("gov-itsm-ctx", "Part 2: ITSM, with context (rung 2)", itsm_ctx),
    ]
    scoped_crm = None
    if os.environ.get("GW_CRM_SCOPED_CLIENT_ID") and os.environ.get("GW_CRM_SCOPED_CLIENT_SECRET"):
        scoped_crm = "gov-crm-scoped"
        out.append(crm_server(scoped_crm, env("GW_CRM_SCOPED_CLIENT_ID"), env("GW_CRM_SCOPED_CLIENT_SECRET"),
                              "Part 2: CRM records, run-as user limited to Account and Contact (rung 3)"))
    for write in (False, True):
        kind = "write" if write else "read"
        out.append(virtual(f"gov-r1-{kind}", f"Part 2 rung 1 ({kind}): open", "gov-crm", "gov-wh-open", "gov-itsm", write))
        out.append(virtual(f"gov-r2-{kind}", f"Part 2 rung 2 ({kind}): open plus context",
                           "gov-crm-ctx", "gov-wh-ctx", "gov-itsm-ctx", write))
        if scoped_crm:
            out.append(virtual(f"gov-r3-{kind}", f"Part 2 rung 3 ({kind}): scoped", scoped_crm, "gov-wh-scoped",
                               "gov-itsm", write))
    return out, bool(scoped_crm)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--context-from", required=True,
                    help="the gateway study's setup/open_source_gateway/context folder")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    global OWNER
    OWNER = [{"role_id": "mcp-server-manager", "subject": "user:" + env("GW_OWNER_EMAIL")}]

    ctx = render_context(a.context_from)
    orig, wh_url = originals()
    ms, has_r3 = manifests(ctx, orig, wh_url)
    for m in ms:
        meta = m.get("tool_metadata") or {}
        sizes = {k: len(v["description"]) for k, v in meta.items()}
        print(f"{m['name']:<16} {m['type'].split('/')[-1]:<8} overrides={sizes or '-'}")
    if not has_r3:
        print("-- rung 3 skipped: set GW_CRM_SCOPED_CLIENT_ID and GW_CRM_SCOPED_CLIENT_SECRET (setup/live/README.md)")
    if a.dry_run:
        return
    base = env("GW_URL").rstrip("/")
    h = {"Authorization": "Bearer " + env("GW_ADMIN_PAT"), "Content-Type": "application/json"}
    for m in ms:   # sources first, then the virtual servers that reference them
        r = requests.put(base + "/api/svc/v1/mcp", headers=h, json={"manifest": m}, timeout=60)
        if not r.ok:
            raise SystemExit(f"!! {m['name']}: {r.status_code} {r.text[:300]}")
    gw = env("GW_ITSM_URL")
    print("\nGateway URLs for .env:")
    for m in ms:
        if m["type"] == "mcp-server/virtual":
            var = "GW_GOV_" + m["name"][4:].replace("-", "_").upper() + "_URL"
            print(f"{var}={gw.replace('/mcp/itsm/', '/mcp/' + m['name'] + '/')}")


if __name__ == "__main__":
    main()
