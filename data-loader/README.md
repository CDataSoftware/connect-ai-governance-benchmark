# Data loader

Loads the frozen synthetic dataset (`synthetic-data/*.csv`) into the benchmark's Postgres
database. Any PostgreSQL instance works: local, self-hosted or managed. The study ran on
Neon's managed PostgreSQL 18, and the schema and loader have been tested on 18 only.

The database has three schemas, one per system the agent sees through Connect AI:

| Schema | Connect AI connection | Benchmark tables |
|---|---|---|
| `crm` | `CRM` | `Account`, `Contact` |
| `itsm` | `ITSM` | `u_bm_company`, `u_bm_incident` |
| `wh` | `Warehouse` | `DIM_ACCOUNT`, `TELEMETRY_EVENTS`, `REVIEW_QUEUE` |

`setup/schema.sql` also creates about 5,500 other, empty tables in `crm` and `itsm`, mirroring
real CRM and ITSM catalogs. They hold no data; they're there so the `open_access` rung has to
find the task's tables among thousands, as an agent would against real systems.

## Running it

1. Copy `.env.example` (repo root) to `.env` and set `DATABASE_URL` to a login that can create
   schemas and tables.
2. First time, on an empty database:

   ```bash
   pip install -r requirements.txt
   python data-loader/load_postgres.py --create-schema
   ```

   To reload later, drop `--create-schema`. Every run empties all tables in the three schemas
   first, so it always leaves the same state.

The loader checks each table's row count against the frozen dataset and rolls back on a
mismatch.

## How CSV columns map to tables

Most columns load as named. The exceptions:

| CSV | Table column | Why |
|---|---|---|
| `crm_accounts.csv` `Id` | `Account.Ext_Account_Id__c` | The CSV Id is the external Id the warehouse joins on |
| (derived) | `Account.Id` | `001BM` + the external Id's last 13 characters, so the CRM record Id differs from the join key |
| `crm_contacts.csv` `Id`, `AccountId` | `Contact.Id`, `Contact.AccountId` | Derived the same way (`003BM...`, `001BM...`) |
| `itsm_companies.csv` `name`, `country`, `account_manager` | `u_name`, `u_country`, `u_account_manager` | ITSM custom fields carry a `u_` prefix |
| `itsm_incidents.csv` `company_sys_id`, `company_name`, ... | `u_company_sys_id`, `u_company`, ... | Same |
| `warehouse_dim_account.csv` `CRM_ACCOUNT_ID` | `DIM_ACCOUNT.SFDC_ACCOUNT_ID` | The column name the context entries use |

System columns the CSVs don't carry are set to constants (`IsDeleted` false, one synthetic
owner, ITSM records created by `admin`) or left NULL. Nothing comes from a live system.
