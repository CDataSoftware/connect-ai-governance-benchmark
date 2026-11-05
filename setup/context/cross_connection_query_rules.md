---
type: glossary
title: Connect AI cross-connection query rules
semanticType: query_guidance
synonyms:
  - how to query across the CRM, warehouse and ITSM connections
  - cross-connection join
  - federated query
  - join CRM to warehouse
  - join CRM to ITSM
  - SQL dialect
  - table names
  - date arithmetic
  - DATEDIFF
  - query failed
  - table does not exist
---

# Connect AI cross-connection query rules

How to write one SQL statement that reads the CRM, Warehouse and ITSM connections together.

- Name every table as [Connection].[Schema].[Table]. The connections are CRM, Warehouse and ITSM:
  - [CRM].[crm].[Account], [CRM].[crm].[Contact]
  - [Warehouse].[wh].[DIM_ACCOUNT], [Warehouse].[wh].[TELEMETRY_EVENTS], [Warehouse].[wh].[REVIEW_QUEUE]
  - [ITSM].[itsm].[u_bm_incident], [ITSM].[itsm].[u_bm_company]
- The first part is the Connect AI connection name. Do not use the underlying database name (context_benchmark), which can appear in error messages, and do not use a catalog named Global.
- One statement can join all three connections. Aggregate each connection in its own subquery first, then join the results: count incidents per u_company inside an ITSM subquery, and sum SESSION_COUNT per ACCOUNT_SK inside a Warehouse subquery.
- Join keys:
  - CRM to Warehouse: Account.Ext_Account_Id__c = DIM_ACCOUNT.SFDC_ACCOUNT_ID. Prefer this to matching names.
  - Warehouse usage to accounts: TELEMETRY_EVENTS.ACCOUNT_SK = DIM_ACCOUNT.ACCOUNT_SK.
  - CRM to ITSM: Account.Name = u_bm_incident.u_company.
- Dates: business rules use the fixed reference date 2026-07-16, never CURRENT_DATE. Days between dates: DATEDIFF(day, '2026-07-16', a.ContractEndDate__c). Date windows: EVENT_TIMESTAMP >= '2026-04-17'.
- Conditional totals: SUM(CASE WHEN ... THEN SESSION_COUNT ELSE 0 END), not FILTER (WHERE ...).
- CASE, COALESCE, LEAST, BETWEEN, WITH, subqueries in FROM, ORDER BY and LIMIT all work.
- Filter and aggregate in SQL rather than returning raw rows; tool results are size-limited.

## Related

- Account health score rules
- Account usage trend
