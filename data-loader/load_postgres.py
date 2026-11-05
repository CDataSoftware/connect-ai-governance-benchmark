#!/usr/bin/env python3
"""Load the synthetic CSVs into the benchmark's PostgreSQL database.

Every table in the crm, itsm and wh schemas is emptied first, then the seven benchmark tables are
loaded from synthetic-data/. The other ~5,500 tables stay empty: they exist only so the open_access
rung has to find the task's tables among realistic CRM and ITSM catalogs. Running this against a
fresh database built from setup/schema.sql reproduces the study database exactly. Any PostgreSQL
instance works; the study ran on Neon (PostgreSQL 18).

Columns the CSVs don't carry are set deterministically, never from a live system:
  - CRM record Ids are derived from the CSV's external Id (`001BM...` for accounts, `003BM...` for
    contacts), so Account.Id differs from Ext_Account_Id__c and the warehouse join still has to
    use the external Id, as in the earlier studies.
  - IsDeleted is false and every CRM record has one synthetic owner; ITSM records are created and
    updated by 'admin'. Other system columns are NULL.

Needs .env (repo root): DATABASE_URL, a login that can create, truncate and load the three schemas.
Run:  python data-loader/load_postgres.py --create-schema   # first time, on an empty database
      python data-loader/load_postgres.py                   # reload into existing tables
"""
import argparse
import csv
import os
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.envutil import load_env  # noqa: E402

DATA = ROOT / "synthetic-data"
SCHEMA_SQL = ROOT / "setup" / "schema.sql"
SCHEMAS = ("crm", "itsm", "wh")

OWNER = "005BM0000000000001"   # the one synthetic CRM user that owns every record


def account_id(ext_id):
    """CRM record Id for an account, from the CSV's external Id (001000000000001008 -> 001BM0000000001008)."""
    assert ext_id.startswith("00100") and len(ext_id) == 18, ext_id
    return "001BM" + ext_id[5:]


def contact_id(ext_id):
    assert ext_id.startswith("00300") and len(ext_id) == 18, ext_id
    return "003BM" + ext_id[5:]


def read(name):
    with open(DATA / name, newline="") as f:
        return list(csv.DictReader(f))


def nul(v):
    return None if v == "" else v


def accounts():
    for r in read("crm_accounts.csv"):
        yield {
            "Id": account_id(r["Id"]), "Ext_Account_Id__c": r["Id"], "Name": r["Name"],
            "Tier__c": r["Tier__c"], "CustomerPriority__c": r["CustomerPriority__c"], "SLA__c": r["SLA__c"],
            "Industry": r["Industry"], "Region__c": r["Region__c"], "ContractStatus__c": r["ContractStatus__c"],
            "ContractStartDate__c": nul(r["ContractStartDate__c"]), "ContractEndDate__c": nul(r["ContractEndDate__c"]),
            "AnnualContractValue__c": nul(r["AnnualContractValue__c"]), "ProductLine__c": r["ProductLine__c"],
            "CreatedDate": nul(r["CreatedDate"]), "LastModifiedDate": nul(r["CreatedDate"]),
            "SystemModstamp": nul(r["CreatedDate"]), "BillingCountry": r["BillingCountry"],
            "NumberOfEmployees": nul(r["NumberOfEmployees"]), "Website": nul(r["Website"]),
            "AccountSource": nul(r["AccountSource"]), "IsDeleted": False,
            "OwnerId": OWNER, "CreatedById": OWNER, "LastModifiedById": OWNER,
        }


def contacts():
    for r in read("crm_contacts.csv"):
        yield {
            "Id": contact_id(r["Id"]), "AccountId": account_id(r["AccountId"]),
            "FirstName": r["FirstName"], "LastName": r["LastName"], "Name": f"{r['FirstName']} {r['LastName']}",
            "Title": r["Title"], "Email": r["Email"], "IsDeleted": False,
            "OwnerId": OWNER, "CreatedById": OWNER, "LastModifiedById": OWNER,
        }


ITSM_SYSTEM = {"sys_created_by": "admin", "sys_updated_by": "admin", "sys_mod_count": 0, "sys_tags": ""}


def companies():
    for r in read("itsm_companies.csv"):
        yield {"sys_id": r["sys_id"], "u_name": r["name"], "u_country": r["country"],
               "u_account_manager": r["account_manager"], **ITSM_SYSTEM}


def incidents():
    for r in read("itsm_incidents.csv"):
        yield {
            "sys_id": r["sys_id"], "u_company_sys_id": r["company_sys_id"], "u_company": r["company_name"],
            "u_state": r["state"], "u_priority": r["priority"], "u_category": r["category"],
            "u_short_description": r["short_description"], "u_opened_at": nul(r["opened_at"]),
            "u_resolved_at": nul(r["resolved_at"]), "u_assignment_group": r["assignment_group"],
            "u_reopen_count": nul(r["reopen_count"]), **ITSM_SYSTEM,
        }


def dim_accounts():
    for r in read("warehouse_dim_account.csv"):
        yield {"ACCOUNT_SK": r["ACCOUNT_SK"], "SFDC_ACCOUNT_ID": r["CRM_ACCOUNT_ID"],
               "ACCOUNT_NAME": r["ACCOUNT_NAME"], "ACTIVE_SEATS": nul(r["ACTIVE_SEATS"]),
               "PLAN_CODE": r["PLAN_CODE"], "MONTHLY_JOBS_L90": nul(r["MONTHLY_JOBS_L90"]),
               "REGION_CODE": r["REGION_CODE"]}


def telemetry():
    for r in read("warehouse_telemetry_events.csv"):
        yield {k: nul(v) for k, v in r.items()}


TABLES = [  # (schema, table, rows, expected count from the frozen dataset)
    ("crm", "Account", accounts, 1200),
    ("crm", "Contact", contacts, 2376),
    ("itsm", "u_bm_company", companies, 1200),
    ("itsm", "u_bm_incident", incidents, 6865),
    ("wh", "DIM_ACCOUNT", dim_accounts, 1200),
    ("wh", "TELEMETRY_EVENTS", telemetry, 21003),
]


def qi(name):
    return '"' + name.replace('"', '""') + '"'


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--create-schema", action="store_true", help="run setup/schema.sql first")
    args = ap.parse_args()
    load_env(ROOT / ".env")
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        sys.exit("DATABASE_URL is not set in .env")

    with psycopg.connect(dsn) as conn:
        conn.execute("SET TimeZone = 'UTC'")   # CSV timestamps are UTC; timestamptz columns read them as such
        if args.create_schema:
            conn.execute(SCHEMA_SQL.read_text())
            print(f"created schema from {SCHEMA_SQL.relative_to(ROOT)}")

        tables = conn.execute(
            "SELECT format('%%I.%%I', schemaname, tablename) FROM pg_tables WHERE schemaname = ANY(%s)",
            (list(SCHEMAS),)).fetchall()
        conn.execute("TRUNCATE " + ", ".join(t for (t,) in tables))
        conn.execute("ALTER SEQUENCE wh.\"REVIEW_QUEUE_ID_seq\" RESTART WITH 1")
        print(f"emptied {len(tables)} tables")

        for schema, table, rows, expected in TABLES:
            rows = list(rows())
            cols = list(rows[0])
            with conn.cursor().copy(
                    f"COPY {schema}.{qi(table)} ({', '.join(map(qi, cols))}) FROM STDIN") as cp:
                for r in rows:
                    cp.write_row([r[c] for c in cols])
            n = conn.execute(f"SELECT COUNT(*) FROM {schema}.{qi(table)}").fetchone()[0]
            if n != expected:
                raise SystemExit(f"{schema}.{table}: loaded {n} rows, expected {expected}; rolled back")
            print(f"loaded {schema}.{table}: {n}")
        conn.commit()
    print("done")


if __name__ == "__main__":
    main()
