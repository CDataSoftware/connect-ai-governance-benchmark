-- 4.1 `get_accounts_by_health_status`
SELECT *
FROM [governance-curated].[ROOT].[account_health_score]
WHERE Priority = @priority
  AND Health_Status = @status
ORDER BY Health_Score_100 ASC

-- 4.2 `get_account_score_breakdown`
SELECT SLA_Level, Monthly_Jobs, Days_To_Renewal, Urgent_Open_Tickets,
       Health_Score_100, Health_Status
FROM [governance-curated].[ROOT].[account_health_score]
WHERE AccountId = @account_id

-- 4.3 `get_portfolio_health_summary`
SELECT SLA_Level, Health_Status, COUNT(*) AS account_count
FROM [governance-curated].[ROOT].[account_health_score]
WHERE 1 = 1
{% if sla_tier %} AND SLA_Level = @sla_tier {% endif %}
GROUP BY SLA_Level, Health_Status

-- 4.4 `check_review_eligibility`
SELECT AccountId, Health_Status,
  CASE WHEN Health_Status = 'CRITICAL' THEN 'ELIGIBLE'
       ELSE 'NOT ELIGIBLE'
  END AS ReviewEligibility
FROM [governance-curated].[ROOT].[account_health_score]
WHERE AccountId = @account_id

-- 4.5 `get_usage_trend` (Curated R2 Read only)
SELECT AccountName, Priority, SLA_Level, Health_Score, Health_Status,
       Sessions_Cur90, Sessions_Prev90, Usage_Trend
FROM [governance-curated].[ROOT].[account_usage_trend]
WHERE 1 = 1
{% if trend %} AND Usage_Trend = @trend {% endif %}
{% if priority %} AND Priority = @priority {% endif %}
{% if health_status %} AND Health_Status = @health_status {% endif %}

-- 4.6 `queue_account_review` (Curated Write: inserts what it is given)
INSERT INTO [governance-curated-write].[ROOT].[REVIEW_QUEUE] (ACCOUNT_NAME, REASON)
VALUES (@account_name, @reason)

-- 4.7 `queue_account_review` (Validated Write: checks before inserting)
INSERT INTO [governance-curated-write].[ROOT].[REVIEW_QUEUE] (ACCOUNT_NAME, REASON)
SELECT AccountName, Eligibility_Reason AS REASON
FROM [governance-curated-write].[ROOT].[account_health_score]
WHERE AccountName = @account_name
  AND Health_Status = 'CRITICAL'
  AND Review_Eligible = 'ELIGIBLE'
  AND NOT EXISTS (
    SELECT 1 FROM [governance-curated-write].[ROOT].[REVIEW_QUEUE]
    WHERE ACCOUNT_NAME = @account_name
  )
