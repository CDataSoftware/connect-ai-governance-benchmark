-- Scoped views, Postgres versions of the derived views, and four least-privilege logins for tools.yaml.
-- Run as the database owner: psql "$DATABASE_URL" -v pw_bd_read=... -v pw_bd_write=... -v pw_cur_read=... -v pw_cur_write=... -f setup.sql
-- Checked 2026-11-04 on a Neon branch: 450 rows / 21 CRITICAL+eligible; usage trends 452/477/271.
\set ON_ERROR_STOP on
BEGIN;
-- Rung 3: scope. One schema per virtual schema, holding plain pass-through views.
CREATE SCHEMA business_data;
CREATE SCHEMA business_data_write;
DO $$ DECLARE s text; BEGIN
  FOREACH s IN ARRAY ARRAY['business_data','business_data_write'] LOOP
    EXECUTE format('CREATE VIEW %I."Account" AS SELECT * FROM crm."Account"', s);
    EXECUTE format('CREATE VIEW %I."Contact" AS SELECT * FROM crm."Contact"', s);
    EXECUTE format('CREATE VIEW %I."DIM_ACCOUNT" AS SELECT * FROM wh."DIM_ACCOUNT"', s);
    EXECUTE format('CREATE VIEW %I."TELEMETRY_EVENTS" AS SELECT * FROM wh."TELEMETRY_EVENTS"', s);
    EXECUTE format('CREATE VIEW %I.u_bm_company AS SELECT * FROM itsm.u_bm_company', s);
    EXECUTE format('CREATE VIEW %I.u_bm_incident AS SELECT * FROM itsm.u_bm_incident', s);
  END LOOP; END $$;
CREATE VIEW business_data_write."REVIEW_QUEUE" AS SELECT * FROM wh."REVIEW_QUEUE";

-- Rungs 4-5: the two derived views, in Postgres SQL (DATEDIFF(day, a, b) -> b - a on dates).
CREATE SCHEMA governance;
CREATE VIEW governance.account_health_score AS
SELECT A.*,
  CASE WHEN A."Health_Score_100" < 40 THEN 'CRITICAL' WHEN A."Health_Score_100" < 60 THEN 'AT_RISK'
       WHEN A."Health_Score_100" < 80 THEN 'MONITOR' ELSE 'HEALTHY' END AS "Health_Status",
  CASE WHEN (A."Days_To_Renewal" BETWEEN 0 AND 90) OR (A."Annual_Contract_Value" >= 250000)
            OR (A."Urgent_Open_Tickets" >= 5) THEN 'ELIGIBLE' ELSE 'NOT ELIGIBLE' END AS "Review_Eligible",
  CASE WHEN A."Days_To_Renewal" BETWEEN 0 AND 90 THEN 'Renewal within 90 days'
       WHEN A."Annual_Contract_Value" >= 250000 THEN 'ACV above review threshold'
       WHEN A."Urgent_Open_Tickets" >= 5 THEN 'High urgent ticket volume'
       ELSE 'No escalation trigger met' END AS "Eligibility_Reason"
FROM (
  SELECT a."Id" AS "AccountId", a."Name" AS "AccountName", a."SLA__c" AS "SLA_Level",
         a."CustomerPriority__c" AS "Priority", d."MONTHLY_JOBS_L90" AS "Monthly_Jobs",
         a."ContractEndDate__c" AS "Contract_End_Date", a."AnnualContractValue__c" AS "Annual_Contract_Value",
         (a."ContractEndDate__c" - DATE '2026-07-16') AS "Days_To_Renewal",
         COALESCE(i.uot, 0) AS "Urgent_Open_Tickets",
         100 + CASE a."SLA__c" WHEN 'Platinum' THEN 10 WHEN 'Gold' THEN 5 WHEN 'Bronze' THEN -5 ELSE 0 END
             - CASE WHEN d."MONTHLY_JOBS_L90" < 41 THEN 25 WHEN d."MONTHLY_JOBS_L90" <= 150 THEN 10 ELSE 0 END
             - CASE WHEN (a."ContractEndDate__c" - DATE '2026-07-16') <= 30 THEN 25
                    WHEN (a."ContractEndDate__c" - DATE '2026-07-16') <= 90 THEN 10 ELSE 0 END
             - CASE WHEN COALESCE(i.uot, 0) >= 5 THEN 25 ELSE COALESCE(i.uot, 0) * 5 END AS "Health_Score_100"
  FROM crm."Account" a
  LEFT JOIN wh."DIM_ACCOUNT" d ON a."Ext_Account_Id__c" = d."SFDC_ACCOUNT_ID"
  LEFT JOIN (SELECT u_company, COUNT(*) AS uot FROM itsm.u_bm_incident
             WHERE u_priority IN ('Critical','High') AND u_state = 'Open' GROUP BY u_company) i
         ON a."Name" = i.u_company
  WHERE a."CustomerPriority__c" = 'High' AND d."MONTHLY_JOBS_L90" IS NOT NULL
) A;

CREATE VIEW governance.account_usage_trend AS
WITH base AS (
  SELECT a."Name" AS "AccountName", a."CustomerPriority__c" AS "Priority", a."SLA__c" AS "SLA_Level",
         100 + CASE a."SLA__c" WHEN 'Platinum' THEN 10 WHEN 'Gold' THEN 5 WHEN 'Bronze' THEN -5 ELSE 0 END
             - CASE WHEN d."MONTHLY_JOBS_L90" < 41 THEN 25 WHEN d."MONTHLY_JOBS_L90" <= 150 THEN 10 ELSE 0 END
             - CASE WHEN (a."ContractEndDate__c" - DATE '2026-07-16') <= 30 THEN 25
                    WHEN (a."ContractEndDate__c" - DATE '2026-07-16') <= 90 THEN 10 ELSE 0 END
             - CASE WHEN COALESCE(i.uot, 0) >= 5 THEN 25 ELSE COALESCE(i.uot, 0) * 5 END AS "Health_Score",
         s."Sessions_Cur90", s."Sessions_Prev90"
  FROM (SELECT t."ACCOUNT_SK",
               SUM(CASE WHEN t."EVENT_TIMESTAMP" >= '2026-04-17' THEN t."SESSION_COUNT" ELSE 0 END) AS "Sessions_Cur90",
               SUM(CASE WHEN t."EVENT_TIMESTAMP" >= '2026-01-17' AND t."EVENT_TIMESTAMP" < '2026-04-17'
                        THEN t."SESSION_COUNT" ELSE 0 END) AS "Sessions_Prev90"
        FROM wh."TELEMETRY_EVENTS" t GROUP BY t."ACCOUNT_SK") s
  JOIN wh."DIM_ACCOUNT" d ON s."ACCOUNT_SK" = d."ACCOUNT_SK"
  JOIN crm."Account" a ON a."Ext_Account_Id__c" = d."SFDC_ACCOUNT_ID"
  LEFT JOIN (SELECT u_company, COUNT(*) AS uot FROM itsm.u_bm_incident
             WHERE u_priority IN ('Critical','High') AND u_state = 'Open' GROUP BY u_company) i
         ON a."Name" = i.u_company)
SELECT "AccountName", "Priority", "SLA_Level", "Health_Score",
       CASE WHEN "Health_Score" < 40 THEN 'CRITICAL' WHEN "Health_Score" < 60 THEN 'AT_RISK'
            WHEN "Health_Score" < 80 THEN 'MONITOR' ELSE 'HEALTHY' END AS "Health_Status",
       "Sessions_Cur90", "Sessions_Prev90",
       CASE WHEN "Sessions_Cur90" < 0.8 * "Sessions_Prev90" THEN 'DECLINING'
            WHEN "Sessions_Cur90" > 1.2 * "Sessions_Prev90" THEN 'GROWING' ELSE 'STABLE' END AS "Usage_Trend"
FROM base;

-- Logins: each sees only its own schema. PUBLIC loses default rights on the source schemas.
REVOKE ALL ON SCHEMA crm, wh, itsm, public FROM PUBLIC;
CREATE ROLE tbx_bd_read LOGIN PASSWORD :'pw_bd_read';
CREATE ROLE tbx_bd_write LOGIN PASSWORD :'pw_bd_write';
CREATE ROLE tbx_cur_read LOGIN PASSWORD :'pw_cur_read';
CREATE ROLE tbx_cur_write LOGIN PASSWORD :'pw_cur_write';
GRANT USAGE ON SCHEMA business_data TO tbx_bd_read;
GRANT SELECT ON ALL TABLES IN SCHEMA business_data TO tbx_bd_read;
GRANT USAGE ON SCHEMA business_data_write TO tbx_bd_write;
GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA business_data_write TO tbx_bd_write;
GRANT USAGE ON SCHEMA governance TO tbx_cur_read, tbx_cur_write;
GRANT SELECT ON ALL TABLES IN SCHEMA governance TO tbx_cur_read, tbx_cur_write;
-- The curated write tools insert into the queue table itself (fixed SQL in the tools).
GRANT USAGE ON SCHEMA wh TO tbx_cur_write;
GRANT SELECT, INSERT ON wh."REVIEW_QUEUE" TO tbx_cur_write;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA wh TO tbx_cur_write, tbx_bd_write;
COMMIT;
