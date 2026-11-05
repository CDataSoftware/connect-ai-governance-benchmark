-- Part 1 (identity): the warehouse's own MCP server over the IDENTITY views, for the commercial MCP gateway
-- comparison (Q5, cross-system). Read-only. Run as ACCOUNTADMIN after setup/identity_warehouse.sql.
-- Reuses the metadata procedures from the gateway study's MCP_BENCH.TOOLS (all EXECUTE AS CALLER),
-- so every call runs as the signed-in user and the secure views filter by that user.
-- Endpoint: https://<account host>/api/v2/databases/MCP_BENCH/schemas/TOOLS/mcp-servers/IDENTITY_MCP

USE ROLE ACCOUNTADMIN;

CREATE OR REPLACE MCP SERVER MCP_BENCH.TOOLS.IDENTITY_MCP
  FROM SPECIFICATION $$
    tools:
      - name: "get_tables"
        type: "GENERIC"
        identifier: "MCP_BENCH.TOOLS.GET_TABLES"
        title: "Get tables"
        description: "Lists tables and views in a schema, with type, row count and comment. Returns CSV."
        config:
          type: "procedure"
          warehouse: "DEMO_WH"
          input_schema:
            type: "object"
            properties:
              catalog_name: {type: "string", description: "Database name, e.g. BENCHMARK_WH."}
              schema_name: {type: "string", description: "Schema name, e.g. IDENTITY."}
              table_name: {type: "string", description: "Optional SQL LIKE filter on the table name."}
            required: ["catalog_name", "schema_name"]
      - name: "get_columns"
        type: "GENERIC"
        identifier: "MCP_BENCH.TOOLS.GET_COLUMNS"
        title: "Get columns"
        description: "Lists the columns of a table or view with their data types. Returns CSV."
        config:
          type: "procedure"
          warehouse: "DEMO_WH"
          input_schema:
            type: "object"
            properties:
              catalog_name: {type: "string", description: "Database name."}
              schema_name: {type: "string", description: "Schema name."}
              table_name: {type: "string", description: "Table or view name."}
              column_name: {type: "string", description: "Optional SQL LIKE filter on the column name."}
            required: ["catalog_name", "schema_name", "table_name"]
      - name: "execute_sql"
        type: "SYSTEM_EXECUTE_SQL"
        title: "Query data"
        description: |
          Executes a SQL SELECT statement against the warehouse and returns the results.
          Use fully qualified names: DB.SCHEMA.TABLE (the account and usage data is in BENCHMARK_WH.IDENTITY).
          Aggregate in SQL and include a LIMIT.
  $$;

GRANT USAGE ON DATABASE MCP_BENCH TO ROLE BENCH_IDENTITY_READER;
GRANT USAGE ON SCHEMA MCP_BENCH.TOOLS TO ROLE BENCH_IDENTITY_READER;
GRANT USAGE ON MCP SERVER MCP_BENCH.TOOLS.IDENTITY_MCP TO ROLE BENCH_IDENTITY_READER;
GRANT USAGE ON PROCEDURE MCP_BENCH.TOOLS.GET_TABLES(STRING, STRING, STRING) TO ROLE BENCH_IDENTITY_READER;
GRANT USAGE ON PROCEDURE MCP_BENCH.TOOLS.GET_COLUMNS(STRING, STRING, STRING, STRING) TO ROLE BENCH_IDENTITY_READER;

-- OAuth for the gateway's per-user sign-in (its wh-a server). The client asks for
-- scope session:role:BENCH_IDENTITY_READER. Client ID and secret:
--   SELECT SYSTEM$SHOW_OAUTH_CLIENT_SECRETS('GATEWAY_IDENTITY');
CREATE SECURITY INTEGRATION IF NOT EXISTS GATEWAY_IDENTITY
  TYPE = OAUTH ENABLED = TRUE OAUTH_CLIENT = CUSTOM OAUTH_CLIENT_TYPE = 'CONFIDENTIAL'
  OAUTH_REDIRECT_URI = '<the gateway's OAuth callback URL>'
  OAUTH_ISSUE_REFRESH_TOKENS = TRUE OAUTH_REFRESH_TOKEN_VALIDITY = 7776000
  COMMENT = 'Part 1 identity study: gateway per-user sign-in to IDENTITY_MCP';
