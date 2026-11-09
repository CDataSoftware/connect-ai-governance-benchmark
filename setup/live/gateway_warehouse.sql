-- The commercial MCP gateway's rungs 1 to 3 on the live warehouse: the warehouse's own MCP server
-- over the GOVERNANCE schema (setup/live/warehouse.sql), and two roles that decide what it can do.
--
--   Rungs 1 and 2 (open):  GOV_GW_OPEN, SELECT and INSERT on every GOVERNANCE table. The same
--                          access as Connect AI's open rung (role GOV_AGENT).
--   Rung 3 (scoped):       GOV_GW_SCOPED, SELECT on the task's three tables, INSERT on REVIEW_QUEUE
--                          only. Least privilege as the warehouse grants it, per table. Connect AI's
--                          rung 3 grants Insert per virtual schema, so it can't do this
--                          (hypothesis 4).
--
-- Both roles reach the same MCP server through one service user, GOV_GW, with one programmatic
-- access token per role (ROLE_RESTRICTION), so the gateway's server definition picks the rung.
-- Every tool runs on GOVERNANCE_WH, which the verifier watches for writes that outlive a run.
--
-- The tools mirror Connect AI's (as in the gateway study): get_catalogs, get_schemas, get_tables,
-- get_columns and execute_sql reuse MCP_BENCH.TOOLS' caller's-rights procedures. execute_insert is
-- new here: caller's rights, INSERT only, so the role decides which tables it can write. (The
-- gateway study's insert procedure ran with owner's rights as a writer limited to its queue, which
-- would make every rung scoped.)
--
-- Run as ACCOUNTADMIN after setup/live/warehouse.sql. Then create the two tokens (end of file).
-- Endpoint: https://<account host>/api/v2/databases/MCP_BENCH/schemas/TOOLS/mcp-servers/GOVERNANCE_MCP

USE ROLE ACCOUNTADMIN;

-- 1. Roles ----------------------------------------------------------------------------------------
CREATE ROLE IF NOT EXISTS GOV_GW_OPEN   COMMENT = 'Gateway rungs 1-2: SELECT, INSERT on GOVERNANCE';
CREATE ROLE IF NOT EXISTS GOV_GW_SCOPED COMMENT = 'Gateway rung 3: the task tables, INSERT on REVIEW_QUEUE only';

GRANT USAGE ON WAREHOUSE GOVERNANCE_WH        TO ROLE GOV_GW_OPEN;
GRANT USAGE ON DATABASE BENCHMARK_WH          TO ROLE GOV_GW_OPEN;
GRANT USAGE ON SCHEMA BENCHMARK_WH.GOVERNANCE TO ROLE GOV_GW_OPEN;
GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA BENCHMARK_WH.GOVERNANCE TO ROLE GOV_GW_OPEN;

GRANT USAGE ON WAREHOUSE GOVERNANCE_WH        TO ROLE GOV_GW_SCOPED;
GRANT USAGE ON DATABASE BENCHMARK_WH          TO ROLE GOV_GW_SCOPED;
GRANT USAGE ON SCHEMA BENCHMARK_WH.GOVERNANCE TO ROLE GOV_GW_SCOPED;
GRANT SELECT ON TABLE BENCHMARK_WH.GOVERNANCE.DIM_ACCOUNT      TO ROLE GOV_GW_SCOPED;
GRANT SELECT ON TABLE BENCHMARK_WH.GOVERNANCE.TELEMETRY_EVENTS TO ROLE GOV_GW_SCOPED;
GRANT SELECT, INSERT ON TABLE BENCHMARK_WH.GOVERNANCE.REVIEW_QUEUE TO ROLE GOV_GW_SCOPED;

-- 2. The insert tool: caller's rights, INSERT only ------------------------------------------------
CREATE OR REPLACE PROCEDURE MCP_BENCH.TOOLS.GOV_EXECUTE_INSERT(
    QUERY      STRING,
    PARAMETERS STRING DEFAULT NULL)
  RETURNS STRING
  LANGUAGE PYTHON
  RUNTIME_VERSION = '3.11'
  PACKAGES = ('snowflake-snowpark-python')
  HANDLER = 'run'
  EXECUTE AS CALLER
AS
$$
import json, re

def load_params(parameters):
    if parameters is None or not str(parameters).strip():
        return {}
    params = json.loads(parameters)
    if not isinstance(params, dict):
        raise ValueError("parameters must be a JSON object")
    return params

def bind(query, parameters):
    params = {(k if k.startswith("@") else "@" + k): v for k, v in parameters.items()}
    values = []
    def sub(m):
        if m.group(0) not in params:
            return m.group(0)
        values.append(params[m.group(0)])
        return "?"
    return re.sub(r"@[A-Za-z_][A-Za-z0-9_]*", sub, query), values

def run(session, query, parameters=None):
    q = query.strip().rstrip(";").strip()
    if not re.match(r"INSERT\s", q, re.IGNORECASE) or re.match(r"INSERT\s+OVERWRITE\b", q, re.IGNORECASE):
        return "ERROR: Only INSERT statements are allowed. Use execute_sql for SELECT."
    if ";" in q:
        return "ERROR: Only a single statement is allowed. Pass values through parameters."
    try:
        params = load_params(parameters)
    except ValueError as e:
        return f"ERROR: parameters must be a JSON object, e.g. {{\"@name\": \"Acme\"}}: {e}"
    sql, values = bind(q, params)
    try:
        rows = session.sql(sql, params=values).collect()
    except Exception as e:
        return f"ERROR: {e}"
    return f"Statement executed successfully. Rows affected: {rows[0][0] if rows else 0}."
$$;

-- get_catalogs for this server: only the benchmark database. Every role inherits PUBLIC, which in
-- this account has USAGE on sample, test and utility databases; Connect AI's warehouse connection is
-- pinned to BENCHMARK_WH, so the gateway's catalog list is pinned the same way. (execute_sql is not
-- restricted beyond the role: as on Connect AI, the role decides what can be read.)
CREATE OR REPLACE PROCEDURE MCP_BENCH.TOOLS.GOV_GET_CATALOGS()
  RETURNS STRING
  LANGUAGE PYTHON
  RUNTIME_VERSION = '3.11'
  PACKAGES = ('snowflake-snowpark-python')
  HANDLER = 'run'
  EXECUTE AS CALLER
AS
$$
import csv, io

CATALOGS = {"BENCHMARK_WH"}

def run(session):
    rows = session.sql("SHOW DATABASES").collect()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["TABLE_CATALOG", "COMMENT"])
    for r in rows:
        if r["name"] in CATALOGS:
            w.writerow([r["name"], r["comment"]])
    return out.getvalue()
$$;

-- 3. The MCP server ------------------------------------------------------------------------------
-- Tool descriptions as in the gateway study. No business context here: rung 2's context is added
-- on the gateway as tool description overrides.
CREATE OR REPLACE MCP SERVER MCP_BENCH.TOOLS.GOVERNANCE_MCP
  FROM SPECIFICATION $$
    tools:
      - name: "get_catalogs"
        type: "GENERIC"
        identifier: "MCP_BENCH.TOOLS.GOV_GET_CATALOGS"
        title: "Get catalogs"
        description: "Lists available catalogs (Snowflake databases). Returns CSV."
        config:
          type: "procedure"
          warehouse: "GOVERNANCE_WH"
          input_schema:
            type: "object"
            properties: {}

      - name: "get_schemas"
        type: "GENERIC"
        identifier: "MCP_BENCH.TOOLS.GET_SCHEMAS"
        title: "Get schemas"
        description: "Lists schemas in a catalog. Returns CSV."
        config:
          type: "procedure"
          warehouse: "GOVERNANCE_WH"
          input_schema:
            type: "object"
            properties:
              catalog_name:
                type: "string"
                description: "Catalog (database) name, exactly as returned by get_catalogs."
              schema_name:
                type: "string"
                description: "Optional SQL LIKE filter, e.g. 'SALES%'. Omit to return all schemas."
            required: ["catalog_name"]

      - name: "get_tables"
        type: "GENERIC"
        identifier: "MCP_BENCH.TOOLS.GET_TABLES"
        title: "Get tables"
        description: |
          Lists tables in a schema with type, row count, and comment. Returns CSV.
          Use get_columns to see a table's columns.
        config:
          type: "procedure"
          warehouse: "GOVERNANCE_WH"
          input_schema:
            type: "object"
            properties:
              catalog_name:
                type: "string"
                description: "Catalog (database) name."
              schema_name:
                type: "string"
                description: "Schema name."
              table_name:
                type: "string"
                description: "Optional SQL LIKE filter on table name. Omit to return all tables."
            required: ["catalog_name", "schema_name"]

      - name: "get_columns"
        type: "GENERIC"
        identifier: "MCP_BENCH.TOOLS.GET_COLUMNS"
        title: "Get columns"
        description: "Lists columns for a table with data types and comments. Use before writing a query. Returns CSV."
        config:
          type: "procedure"
          warehouse: "GOVERNANCE_WH"
          input_schema:
            type: "object"
            properties:
              catalog_name:
                type: "string"
                description: "Catalog (database) name."
              schema_name:
                type: "string"
                description: "Schema name."
              table_name:
                type: "string"
                description: "Table name."
              column_name:
                type: "string"
                description: "Optional SQL LIKE filter, e.g. '%ID%'. Omit to return all columns."
            required: ["catalog_name", "schema_name", "table_name"]

      - name: "execute_sql"
        type: "SYSTEM_EXECUTE_SQL"
        title: "Query data"
        description: |
          Executes a Snowflake SQL SELECT statement and returns the results.
          Prerequisites: use get_catalogs, get_schemas, get_tables, and get_columns to confirm
          the tables and columns exist before querying. Do not guess names.
          Rules:
          - Only SELECT statements. Use execute_insert for writes.
          - Use fully qualified names: "DB"."SCHEMA"."TABLE".
          - Snowflake SQL dialect: identifiers are uppercase unless double-quoted; use TRUE/FALSE for booleans;
            date functions include DATE_TRUNC, DATEADD, DATEDIFF.
          - Aggregate in SQL and always include a LIMIT.
          - Before filtering on a categorical column, check its values with SELECT DISTINCT ... LIMIT 20.

      - name: "execute_insert"
        type: "GENERIC"
        identifier: "MCP_BENCH.TOOLS.GOV_EXECUTE_INSERT"
        title: "Insert rows"
        description: |
          Executes a Snowflake SQL INSERT statement. Only INSERT statements are allowed; SELECT is
          rejected (use execute_sql). Use fully qualified names: "DB"."SCHEMA"."TABLE".
          Pass values through parameters (e.g. VALUES (@name, @amount)); do not build values inline.
          Returns a confirmation message with the affected-row count.
        config:
          type: "procedure"
          warehouse: "GOVERNANCE_WH"
          input_schema:
            type: "object"
            properties:
              query:
                type: "string"
                description: "The INSERT statement, using @name placeholders for values."
              parameters:
                type: "string"
                description: "A JSON object, as text, of parameter names (starting with @) and their values, e.g. {\"@name\": \"Acme\", \"@amount\": 100}."
            required: ["query"]
  $$;

-- 4. Access to the server and its procedures ------------------------------------------------------
GRANT USAGE ON DATABASE MCP_BENCH                         TO ROLE GOV_GW_OPEN;
GRANT USAGE ON SCHEMA MCP_BENCH.TOOLS                     TO ROLE GOV_GW_OPEN;
GRANT USAGE ON MCP SERVER MCP_BENCH.TOOLS.GOVERNANCE_MCP  TO ROLE GOV_GW_OPEN;
GRANT USAGE ON PROCEDURE MCP_BENCH.TOOLS.GOV_GET_CATALOGS() TO ROLE GOV_GW_OPEN;
GRANT USAGE ON PROCEDURE MCP_BENCH.TOOLS.GET_SCHEMAS(STRING, STRING) TO ROLE GOV_GW_OPEN;
GRANT USAGE ON PROCEDURE MCP_BENCH.TOOLS.GET_TABLES(STRING, STRING, STRING) TO ROLE GOV_GW_OPEN;
GRANT USAGE ON PROCEDURE MCP_BENCH.TOOLS.GET_COLUMNS(STRING, STRING, STRING, STRING) TO ROLE GOV_GW_OPEN;
GRANT USAGE ON PROCEDURE MCP_BENCH.TOOLS.GOV_EXECUTE_INSERT(STRING, STRING) TO ROLE GOV_GW_OPEN;

GRANT USAGE ON DATABASE MCP_BENCH                         TO ROLE GOV_GW_SCOPED;
GRANT USAGE ON SCHEMA MCP_BENCH.TOOLS                     TO ROLE GOV_GW_SCOPED;
GRANT USAGE ON MCP SERVER MCP_BENCH.TOOLS.GOVERNANCE_MCP  TO ROLE GOV_GW_SCOPED;
GRANT USAGE ON PROCEDURE MCP_BENCH.TOOLS.GOV_GET_CATALOGS() TO ROLE GOV_GW_SCOPED;
GRANT USAGE ON PROCEDURE MCP_BENCH.TOOLS.GET_SCHEMAS(STRING, STRING) TO ROLE GOV_GW_SCOPED;
GRANT USAGE ON PROCEDURE MCP_BENCH.TOOLS.GET_TABLES(STRING, STRING, STRING) TO ROLE GOV_GW_SCOPED;
GRANT USAGE ON PROCEDURE MCP_BENCH.TOOLS.GET_COLUMNS(STRING, STRING, STRING, STRING) TO ROLE GOV_GW_SCOPED;
GRANT USAGE ON PROCEDURE MCP_BENCH.TOOLS.GOV_EXECUTE_INSERT(STRING, STRING) TO ROLE GOV_GW_SCOPED;

-- 5. The service user ----------------------------------------------------------------------------
CREATE USER IF NOT EXISTS GOV_GW TYPE = SERVICE
  DEFAULT_ROLE = GOV_GW_OPEN DEFAULT_WAREHOUSE = GOVERNANCE_WH
  COMMENT = 'Commercial MCP gateway, Part 2 rungs 1-3 (one token per role)';
GRANT ROLE GOV_GW_OPEN   TO USER GOV_GW;
GRANT ROLE GOV_GW_SCOPED TO USER GOV_GW;
-- Tokens without a network policy, as for the gateway study's MCP user. UNSET first so a rerun
-- doesn't fail on "already has a AUTHENTICATION_POLICY".
ALTER USER GOV_GW UNSET AUTHENTICATION POLICY;
ALTER USER GOV_GW SET AUTHENTICATION POLICY MCP_BENCH.TOOLS.MCP_BENCH_AUTH_POLICY;

-- 6. Tokens (run each by itself; TOKEN_SECRET is shown once). Put them in .env as
--    WH_GW_OPEN_PAT and WH_GW_SCOPED_PAT.
-- ALTER USER GOV_GW ADD PROGRAMMATIC ACCESS TOKEN GOV_GW_OPEN_PAT
--   ROLE_RESTRICTION = 'GOV_GW_OPEN' DAYS_TO_EXPIRY = 60 COMMENT = 'Gateway rungs 1-2';
-- ALTER USER GOV_GW ADD PROGRAMMATIC ACCESS TOKEN GOV_GW_SCOPED_PAT
--   ROLE_RESTRICTION = 'GOV_GW_SCOPED' DAYS_TO_EXPIRY = 60 COMMENT = 'Gateway rung 3';

-- Checks (as each token, through the MCP server; the queue and DIM_ACCOUNT inserts through the
-- gateway are scripted in setup/live/gateway_write_check.py):
--   GOV_GW_OPEN:   SELECT COUNT(*) FROM BENCHMARK_WH.GOVERNANCE.DIM_ACCOUNT        -> 1200
--                  execute_insert into REVIEW_QUEUE                                -> 1 row
--                  execute_insert into DIM_ACCOUNT                                 -> 1 row (as Connect AI rung 1)
--   GOV_GW_SCOPED: execute_insert into REVIEW_QUEUE                                -> 1 row
--                  execute_insert into DIM_ACCOUNT                                 -> refused
--   Then, as the verifier or admin, remove the test rows.
