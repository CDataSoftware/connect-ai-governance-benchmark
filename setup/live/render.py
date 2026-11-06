"""Render the Part 2 build files for the live systems from the Neon originals.

The live workspace runs the same ladder against the live CRM, ITSM and warehouse. Everything that
differs is a name: connection names, source schemas, and the derived views' names (derived views are
account-wide, so the live ones can't reuse the Neon names). This script substitutes those names into
the Neon SQL and context entries, so the two builds can't drift apart.

Names come from .env (see .env.example, "Part 2 on live systems"). Output goes to setup/live/build/,
which is gitignored because it contains the source systems' real names.

    python3 setup/live/render.py

Writes:
    build/derived_views.sql   the two derived views, with live table references and names
    build/context/*.md        the rung 2 context entries, with live table references and catalogs
    build/tools.sql           tool SQL 4.1 to 4.7 from setup/toolkits.md, with live virtual schema names
"""
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from core.envutil import load_env  # noqa: E402

load_env(str(ROOT / ".env"))


def env(name, default=None):
    v = os.environ.get(name, default)
    if not v:
        raise SystemExit(f"{name} is not set in .env (see .env.example, 'Part 2 on live systems')")
    return v


CONN = {"CRM": env("LIVE_CRM_CONN"), "Warehouse": env("LIVE_WH_CONN"), "ITSM": env("LIVE_ITSM_CONN")}
SCHEMA = {"crm": env("LIVE_CRM_SCHEMA", os.environ.get("CRM_SCHEMA")),
          "wh": env("LIVE_WH_SCHEMA", "GOVERNANCE"),
          "itsm": env("LIVE_ITSM_SCHEMA")}
DRIVER = {"CRM": env("LIVE_CRM_DRIVER"), "Warehouse": env("LIVE_WH_DRIVER"), "ITSM": env("LIVE_ITSM_DRIVER")}
DV_SUFFIX = os.environ.get("LIVE_DV_SUFFIX", "_live")
VS_SUFFIX = os.environ.get("LIVE_VS_SUFFIX", "")          # empty if the workspace accepts the Neon names
VIEWS = ["account_health_score", "account_usage_trend"]
VSCHEMAS = ["governance-curated-write", "governance-curated", "business-data-write", "business-data"]

# [CRM].[crm].[Account], CRM.crm.Account, [Warehouse].[wh].["REVIEW_QUEUE"] ...
QUALIFIED = re.compile(r'\[?\b(CRM|Warehouse|ITSM)\]?\.\[?(crm|wh|itsm)\]?\.\[?"?(\w+)"?\]?')


def live_tables(text):
    return QUALIFIED.sub(lambda m: f"[{CONN[m.group(1)]}].[{SCHEMA[m.group(2)]}].[{m.group(3)}]", text)


def render_views():
    sql = live_tables((HERE.parent / "derived_views.sql").read_text())
    for v in VIEWS:
        sql = re.sub(rf"(── ){v}\b", rf"\g<1>{v}{DV_SUFFIX}", sql)
    return sql


def render_context(text):
    text = live_tables(text)
    text = re.sub(r"^catalog: (CRM|Warehouse|ITSM)$", lambda m: f"catalog: {CONN[m.group(1)]}", text, flags=re.M)
    cat = re.search(r"^catalog: (.+)$", text, flags=re.M)
    by_conn = {CONN[k]: DRIVER[k] for k in CONN}
    if cat and cat.group(1) in by_conn:
        text = re.sub(r"^source: .+$", f"source: {by_conn[cat.group(1)]}", text, count=1, flags=re.M)
    # Prose that names the connections or the Neon database.
    names = f"{CONN['CRM']}, {CONN['Warehouse']} and {CONN['ITSM']}"
    text = text.replace("the CRM, Warehouse and ITSM connections together", f"the {names} connections together")
    text = text.replace("The connections are CRM, Warehouse and ITSM:", f"The connections are {names}:")
    text = text.replace(" (context_benchmark)", "")
    text = text.replace("inside an ITSM subquery", f"inside an {CONN['ITSM']} subquery")
    text = text.replace("inside a Warehouse subquery", f"inside a {CONN['Warehouse']} subquery")
    return text


def render_tools():
    guide = (HERE.parent / "toolkits.md").read_text()
    out = []
    for m in re.finditer(r"^### (4\.\d [^\n]+)\n(.*?)(?=^### |^---)", guide, flags=re.S | re.M):
        for sql in re.findall(r"```sql\n(.*?)```", m.group(2), flags=re.S):
            for vs in VSCHEMAS:
                sql = sql.replace(f"[{vs}]", f"[{vs}{VS_SUFFIX}]")
            out.append(f"-- {m.group(1)}\n{sql}")
    return "\n".join(out)


def main():
    build = HERE / "build"
    (build / "context").mkdir(parents=True, exist_ok=True)
    (build / "derived_views.sql").write_text(render_views())
    for f in sorted((HERE.parent / "context").glob("*.md")):
        (build / "context" / f.name).write_text(render_context(f.read_text()))
    (build / "tools.sql").write_text(render_tools())

    # Anything still pointing at the Neon names is a renderer gap: fail loudly rather than ship it.
    leftovers = []
    for f in build.rglob("*"):
        if f.is_file():
            for i, line in enumerate(f.read_text().splitlines(), 1):
                if re.search(r"\b(crm|wh|itsm)\.\"?\w|\[(crm|wh|itsm)\]|PostgreSQL|context_benchmark", line):
                    leftovers.append(f"{f.relative_to(HERE)}:{i}: {line.strip()[:120]}")
    print(f"wrote {build.relative_to(ROOT)}/")
    if leftovers:
        print("!! Neon names left in the output:")
        print("\n".join(leftovers))
        sys.exit(1)


if __name__ == "__main__":
    main()
