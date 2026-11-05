#!/usr/bin/env python3
"""Load the synthetic ITSM CSVs into a live ITSM instance (u_bm_company, u_bm_incident).

For the open-source comparison, which needs the ITSM data in a real ITSM system rather than in
Postgres. Everything goes through the instance's own REST APIs, not through Connect AI:

  1. Schema: creates the two custom tables and their columns through the table-metadata API
     (sys_db_object, sys_dictionary), if they don't exist yet.
  2. Rows: inserts every CSV row through the Table API, keeping the CSV's sys_id so incidents
     still point at their companies. Rows whose sys_id already exists are skipped, so a re-run
     after a partial load fills in only what's missing.
  3. Verify: row counts, and a spot check that timestamps came back unshifted (UTC).

Needs .env: ITSM_URL (https://<instance>), ITSM_USER, ITSM_PASSWORD -- an admin, since
step 1 creates tables.

Run:  python3 data-loader/load_itsm_instance.py
"""
import csv
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.envutil import load_env  # noqa: E402

DATA = ROOT / "synthetic-data"
H = {"Accept": "application/json", "Content-Type": "application/json"}

COMPANY_COLS = [("u_name", "string", 100, "Name"), ("u_country", "string", 40, "Country"),
                ("u_account_manager", "string", 100, "Account Manager")]
INCIDENT_COLS = [("u_company_sys_id", "string", 40, "Company Sys ID"), ("u_company", "string", 100, "Company"),
                 ("u_state", "string", 40, "State"), ("u_priority", "string", 40, "Priority"),
                 ("u_category", "string", 40, "Category"), ("u_short_description", "string", 255, "Short Description"),
                 ("u_opened_at", "glide_date_time", None, "Opened At"),
                 ("u_resolved_at", "glide_date_time", None, "Resolved At"),
                 ("u_assignment_group", "string", 40, "Assignment Group"),
                 ("u_reopen_count", "integer", None, "Reopen Count")]


class Instance:
    def __init__(self):
        self.url = os.environ["ITSM_URL"].strip().rstrip("/")
        self.s = requests.Session()
        self.s.auth = (os.environ["ITSM_USER"], os.environ["ITSM_PASSWORD"])
        self.s.headers.update(H)

    def get(self, table, query, fields, limit=10000, offset=0):
        r = self.s.get(f"{self.url}/api/now/table/{table}", timeout=120, params={
            "sysparm_query": query, "sysparm_fields": fields, "sysparm_limit": limit,
            "sysparm_offset": offset, "sysparm_display_value": "false"})
        r.raise_for_status()
        return r.json()["result"]

    def post(self, table, body):
        # input_display_value=false: date-times are read as UTC, not in the user's time zone
        for attempt in range(5):
            r = self.s.post(f"{self.url}/api/now/table/{table}", json=body, timeout=120,
                            params={"sysparm_input_display_value": "false", "sysparm_fields": "sys_id"})
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(2 ** attempt)
                continue
            r.raise_for_status()
            return r.json()["result"]
        r.raise_for_status()

    def count(self, table):
        r = self.s.get(f"{self.url}/api/now/stats/{table}", params={"sysparm_count": "true"}, timeout=120)
        r.raise_for_status()
        return int(r.json()["result"]["stats"]["count"])

    def all_ids(self, table):
        ids, off = set(), 0
        while True:
            page = self.get(table, "", "sys_id", limit=10000, offset=off)
            ids |= {x["sys_id"] for x in page}
            if len(page) < 10000:
                return ids
            off += 10000


def ensure_schema(sn):
    for table, label, cols in (("u_bm_company", "BM Company", COMPANY_COLS),
                               ("u_bm_incident", "BM Incident", INCIDENT_COLS)):
        if not sn.get("sys_db_object", f"name={table}", "sys_id"):
            sn.post("sys_db_object", {"name": table, "label": label})
            print(f"table {table}: created")
        have = {x["element"] for x in sn.get("sys_dictionary", f"name={table}^elementISNOTEMPTY", "element")}
        missing = [c for c in cols if c[0] not in have]
        for el, typ, ml, lbl in missing:
            body = {"name": table, "element": el, "internal_type": typ, "column_label": lbl}
            if ml:
                body["max_length"] = ml
            sn.post("sys_dictionary", body)
        print(f"table {table}: {len(missing)} columns added, {len(cols)} expected")
    time.sleep(3)  # let the new metadata settle before inserting rows


def read(name):
    with open(DATA / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def load(sn, table, rows):
    have = sn.all_ids(table)
    todo = [r for r in rows if r["sys_id"] not in have]
    print(f"{table}: {len(have)} present, {len(todo)} to insert")
    errors = []

    def one(body):
        try:
            got = sn.post(table, body)["sys_id"]
            if got != body["sys_id"]:
                errors.append(f"{body['sys_id']}: stored as {got}")
        except Exception as e:  # keep going; the summary reports every failure
            errors.append(f"{body['sys_id']}: {str(e)[:150]}")

    with ThreadPoolExecutor(8) as ex:
        for i, _ in enumerate(ex.map(one, todo), 1):
            if i % 500 == 0:
                print(f"  {i}/{len(todo)}")
    if errors:
        print(f"  {len(errors)} errors, first: {errors[:3]}")
    return errors


def main():
    load_env(str(ROOT / ".env"))
    sn = Instance()
    ensure_schema(sn)
    comps = [{"sys_id": r["sys_id"], "u_name": r["name"], "u_country": r["country"],
              "u_account_manager": r["account_manager"]} for r in read("itsm_companies.csv")]
    incs = []
    for r in read("itsm_incidents.csv"):
        b = {"sys_id": r["sys_id"], "u_company_sys_id": r["company_sys_id"], "u_company": r["company_name"],
             "u_state": r["state"], "u_priority": r["priority"], "u_category": r["category"],
             "u_short_description": r["short_description"], "u_opened_at": r["opened_at"],
             "u_assignment_group": r["assignment_group"], "u_reopen_count": int(r["reopen_count"])}
        if r["resolved_at"]:
            b["u_resolved_at"] = r["resolved_at"]
        incs.append(b)
    errs = load(sn, "u_bm_company", comps) + load(sn, "u_bm_incident", incs)

    print("\n=== VERIFY ===")
    nc, ni = sn.count("u_bm_company"), sn.count("u_bm_incident")
    print(f"u_bm_company:  {nc} (CSV {len(comps)})")
    print(f"u_bm_incident: {ni} (CSV {len(incs)})")
    sample = incs[0]
    got = sn.get("u_bm_incident", f"sys_id={sample['sys_id']}", "u_opened_at,u_company,u_reopen_count")[0]
    ok_ts = got["u_opened_at"] == sample["u_opened_at"]
    print(f"timestamp check: CSV {sample['u_opened_at']} -> stored {got['u_opened_at']} ({'ok' if ok_ts else 'SHIFTED'})")
    sys.exit(0 if (nc, ni) == (len(comps), len(incs)) and ok_ts and not errs else 1)


if __name__ == "__main__":
    main()
