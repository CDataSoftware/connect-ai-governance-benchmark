"""ITSM MCP server for the gateway comparison: the ITSM instance's own data, through its REST API.

Why it exists: the ITSM vendor's MCP servers expose only tools an administrator defines (from skills,
subflows, actions or scripted REST APIs); its table API can't be published as a tool, so there is no
open-access MCP for ITSM. The developer instance we test against has no MCP server at all. This
stands in for the vendor's out-of-the-box incident tools: look up a
company, get one incident, search incidents. No aggregates and no task-shaped tools -- those would
be the admin-built custom tools that rungs 4-5 compare against.

It reads the live instance (ITSM_URL, as ITSM_USER), not the Neon mirror, and is read-only: it only
issues GETs. Run:

    .venv/bin/python server.py      # http://127.0.0.1:8791/mcp

Settings: ITSM_URL, ITSM_USER, ITSM_PASSWORD from the repo's .env (override the file with ITSM_ENV_FILE).
ITSM_MCP_HOST / ITSM_MCP_PORT set the listen address; ITSM_MCP_ALLOWED_HOSTS adds accepted Host headers
(comma-separated) when the server sits behind a proxy or tunnel.
"""
import hmac
import json
import os
import re
from pathlib import Path

import requests
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

_HERE = Path(__file__).resolve()
# The repo .env when run from the repo; in the container, settings come from the environment.
ENV_FILE = os.environ.get("ITSM_ENV_FILE", str(_HERE.parents[3] / ".env") if len(_HERE.parents) > 3 else "")
HOST = os.environ.get("ITSM_MCP_HOST", "127.0.0.1")
PORT = int(os.environ.get("ITSM_MCP_PORT") or os.environ.get("PORT") or "8791")   # PORT: set by Cloud Run
# When set, every request must carry "Authorization: Bearer <token>" (the hosted stand-in: like the
# vendor's hosted server, it is reachable from the internet and requires a credential).
TOKEN = os.environ.get("ITSM_MCP_TOKEN", "")
EXTRA_HOSTS = [h for h in os.environ.get("ITSM_MCP_ALLOWED_HOSTS", "").split(",") if h]
MAX_LIMIT = 200

STATES = ("Open", "Closed")
PRIORITIES = ("Critical", "High", "Moderate", "Low")
CATEGORIES = ("Access", "Database", "Hardware", "Network", "Performance", "Security", "Software")
GROUPS = ("DBA", "L1-Support", "L2-Support", "Network-Ops", "SecOps")

# Field values only. No hints about other systems or about how to answer: on the Connect AI side the
# open-access rungs get no such guidance either.
INSTRUCTIONS = f"""This server exposes an IT service management system: customer support incidents and the companies they belong to. It is read-only.

Valid field values (case-sensitive):
- state: {", ".join(STATES)}
- priority: {", ".join(PRIORITIES)}
- category: {", ".join(CATEGORIES)}
- assignment_group: {", ".join(GROUPS)}

List tools return a page of results with total, limit and offset. Use offset to fetch the next page."""

INCIDENT_FIELDS = {"sys_id": "sys_id", "u_short_description": "short_description", "u_state": "state",
                   "u_priority": "priority", "u_category": "category", "u_assignment_group": "assignment_group",
                   "u_company": "company", "u_company_sys_id": "company_sys_id", "u_opened_at": "opened_at",
                   "u_resolved_at": "resolved_at", "u_reopen_count": "reopen_count"}
COMPANY_FIELDS = {"sys_id": "sys_id", "u_name": "name", "u_country": "country",
                  "u_account_manager": "account_manager"}


def _env():
    env = {}
    if os.path.exists(ENV_FILE):
        for line in open(ENV_FILE, encoding="utf-8"):
            m = re.match(r"\s*([A-Z][A-Z0-9_]*)\s*=(.*)$", line.rstrip("\n"))
            if m:
                v = m.group(2).strip()
                if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                    v = v[1:-1]
                env[m.group(1)] = v
    return {k: os.environ.get(k) or env.get(k) for k in ("ITSM_URL", "ITSM_USER", "ITSM_PASSWORD")}


_cfg = _env()
_s = requests.Session()
_s.auth = (_cfg["ITSM_USER"], _cfg["ITSM_PASSWORD"])
_s.headers.update({"Accept": "application/json"})
BASE = _cfg["ITSM_URL"].strip().rstrip("/")


def _get(table, query, fields, limit, offset, order="ORDERBYname"):
    r = _s.get(f"{BASE}/api/now/table/{table}", timeout=120, params={
        "sysparm_query": "^".join(q for q in (query, order) if q),
        "sysparm_fields": ",".join(fields), "sysparm_limit": limit, "sysparm_offset": offset,
        "sysparm_display_value": "false", "sysparm_exclude_reference_link": "true"})
    if r.status_code >= 400:
        raise RuntimeError(f"instance returned HTTP {r.status_code}: {r.text[:300]}")
    total = int(r.headers.get("X-Total-Count", "0") or 0)
    return r.json().get("result", []), total


def _rename(row, fields):
    out = {}
    for src, dst in fields.items():
        v = row.get(src, "")
        if dst == "reopen_count":
            v = int(v) if str(v).strip() else 0
        out[dst] = v if v != "" else None
    return out


def _out(result, **meta):
    return json.dumps({"result": result, **meta}, separators=(",", ":"))


def _page(limit, offset):
    return max(1, min(int(limit or 50), MAX_LIMIT)), max(0, int(offset or 0))


def _safe(value, name):
    # '^' separates clauses in an encoded query; refuse it rather than let a value add conditions.
    if "^" in str(value):
        raise ValueError(f"{name} may not contain '^'")
    return str(value)


def _in(field, value, allowed, parts):
    if value is None or value == "":
        return
    vals = [v.strip() for v in str(value).split(",") if v.strip()]
    bad = [v for v in vals if v not in allowed]
    if bad:
        raise ValueError(f"invalid {field.removeprefix('u_')} {bad}; valid values: {', '.join(allowed)}")
    parts.append(f"{field}IN{','.join(vals)}")


def _date(value, name):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(value)):
        raise ValueError(f"{name} must be a date as YYYY-MM-DD")
    return f"{value} 00:00:00"  # stored values are UTC; a literal compares in UTC (gs.dateGenerate would use the user's time zone)


mcp = FastMCP(
    "itsm",
    instructions=INSTRUCTIONS,
    host=HOST,
    port=PORT,
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        # Host checks protect a local server from browsers; the hosted copy relies on the token instead.
        enable_dns_rebinding_protection=not TOKEN,
        allowed_hosts=[f"127.0.0.1:{PORT}", f"localhost:{PORT}", *EXTRA_HOSTS],
        allowed_origins=[],
    ),
)


@mcp.tool()
def lookup_company(name_contains: str, limit: int = 20, offset: int = 0) -> str:
    """Finds companies whose name contains the given text (case-insensitive) and returns each company record: sys_id, name, country, account manager.

    Args:
        name_contains: Text to search for in the company name.
        limit: Rows per page, 1-200 (default 20).
        offset: Rows to skip, for paging (default 0).
    """
    limit, offset = _page(limit, offset)
    rows, total = _get("u_bm_company", f"u_nameLIKE{_safe(name_contains, 'name_contains')}",
                       COMPANY_FIELDS, limit, offset, order="ORDERBYu_name")
    return _out([_rename(r, COMPANY_FIELDS) for r in rows], total=total, limit=limit, offset=offset)


@mcp.tool()
def get_incident(incident_sys_id: str) -> str:
    """Retrieves one incident by its sys_id: short description, state, priority, category, assignment group, company, opened and resolved timestamps, and reopen count. Incidents are identified by sys_id.

    Args:
        incident_sys_id: The 32-character sys_id of the incident.
    """
    if not re.fullmatch(r"[0-9a-f]{32}", incident_sys_id or ""):
        return _out(None, error="incident_sys_id must be a 32-character hex sys_id")
    rows, _ = _get("u_bm_incident", f"sys_id={incident_sys_id}", INCIDENT_FIELDS, 1, 0, order="")
    if not rows:
        return _out(None, error=f"No incident with sys_id {incident_sys_id}")
    return _out(_rename(rows[0], INCIDENT_FIELDS))


@mcp.tool()
def search_incidents(company_name: str | None = None, state: str | None = None, priority: str | None = None,
                     category: str | None = None, assignment_group: str | None = None,
                     opened_after: str | None = None, opened_before: str | None = None,
                     limit: int = 50, offset: int = 0) -> str:
    """Lists incidents matching any combination of filters, newest first. Every filter is optional. state, priority, category and assignment_group accept one value or a comma-separated list (e.g. "Critical,High").

    Args:
        company_name: Exact company name.
        state: Open or Closed.
        priority: Critical, High, Moderate or Low.
        category: Access, Database, Hardware, Network, Performance, Security or Software.
        assignment_group: DBA, L1-Support, L2-Support, Network-Ops or SecOps.
        opened_after: Only incidents opened on or after this date (YYYY-MM-DD).
        opened_before: Only incidents opened before this date (YYYY-MM-DD).
        limit: Rows per page, 1-200 (default 50).
        offset: Rows to skip, for paging (default 0).
    """
    limit, offset = _page(limit, offset)
    parts = []
    if company_name:
        parts.append(f"u_company={_safe(company_name, 'company_name')}")
    _in("u_state", state, STATES, parts)
    _in("u_priority", priority, PRIORITIES, parts)
    _in("u_category", category, CATEGORIES, parts)
    _in("u_assignment_group", assignment_group, GROUPS, parts)
    if opened_after:
        parts.append(f"u_opened_at>={_date(opened_after, 'opened_after')}")
    if opened_before:
        parts.append(f"u_opened_at<{_date(opened_before, 'opened_before')}")
    rows, total = _get("u_bm_incident", "^".join(parts), INCIDENT_FIELDS, limit, offset,
                       order="ORDERBYDESCu_opened_at^ORDERBYsys_id")
    return _out([_rename(r, INCIDENT_FIELDS) for r in rows], total=total, limit=limit, offset=offset)


class _RequireToken:
    """ASGI wrapper: reject any HTTP request without the expected bearer token."""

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
        uvicorn.run(_RequireToken(mcp.streamable_http_app()), host=HOST, port=PORT, log_level="info")
    else:
        mcp.run(transport="streamable-http")
