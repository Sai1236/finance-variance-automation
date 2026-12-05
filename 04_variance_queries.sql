-- 04_variance_queries.sql  (DuckDB)
-- Run from the project folder AFTER 03_month_end.py:
--     duckdb finance.duckdb < 04_variance_queries.sql
-- or in Python:  duckdb.sql(open('04_variance_queries.sql').read())

-- 1. Load cleaned outputs from Python
CREATE OR REPLACE TABLE clean_ledger    AS SELECT * FROM read_csv_auto('outputs/clean_ledger.csv');
CREATE OR REPLACE TABLE monthly_budget  AS SELECT * FROM read_csv_auto('outputs/monthly_budget.csv', types={'month':'VARCHAR'});
CREATE OR REPLACE TABLE exceptions      AS SELECT * FROM read_csv_auto('outputs/exceptions_all.csv');

-- 2. Independent actuals aggregation (rebuilt in SQL, not copied from Python)
CREATE OR REPLACE TABLE monthly_actuals AS
SELECT CAST(month AS VARCHAR) AS month,
       cost_center_code       AS cost_center,
       expense_category       AS category,
       ROUND(SUM(amount), 2)  AS actual_amount,
       COUNT(*)               AS txn_count
FROM clean_ledger
GROUP BY ALL;

-- 3. Budget vs actual: FULL OUTER JOIN keeps unmatched groups on both sides
CREATE OR REPLACE VIEW variance AS
SELECT COALESCE(a.month, b.month)               AS month,
       COALESCE(a.cost_center, b.cost_center)   AS cost_center,
       COALESCE(a.category, b.category)         AS category,
       COALESCE(a.actual_amount, 0)             AS actual_amount,
       COALESCE(b.budget_amount, 0)             AS budget_amount,
       COALESCE(a.actual_amount, 0) - COALESCE(b.budget_amount, 0) AS variance_amount,
       CASE WHEN COALESCE(b.budget_amount, 0) = 0 THEN NULL          -- N/A, no divide-by-zero
            ELSE (COALESCE(a.actual_amount, 0) - b.budget_amount) / b.budget_amount END AS variance_pct,
       CASE WHEN a.month IS NULL THEN 'Budget - no actual'
            WHEN b.month IS NULL THEN 'Actual - no budget'
            ELSE 'Matched' END                  AS match_status
FROM monthly_actuals a
FULL OUTER JOIN (SELECT month, cost_center_code AS cost_center,
                        expense_category AS category, budget_amount
                 FROM monthly_budget) b
  ON a.month = b.month AND a.cost_center = b.cost_center AND a.category = b.category;

-- 4. Reconciliation totals by month (compare with Python log + Excel pivot)
SELECT month,
       ROUND(SUM(actual_amount), 2)   AS total_actual,
       ROUND(SUM(budget_amount), 2)   AS total_budget,
       ROUND(SUM(variance_amount), 2) AS total_variance
FROM variance GROUP BY month ORDER BY month;

-- 5. Unmatched groups (should show HR with no budget, Legal with no actuals)
SELECT match_status, cost_center, COUNT(*) AS line_count, ROUND(SUM(actual_amount),2) AS actual, ROUND(SUM(budget_amount),2) AS budget
FROM variance WHERE match_status <> 'Matched'
GROUP BY ALL ORDER BY match_status, cost_center;

-- 6. Top 3 overspend drivers for a month (change the month)
SELECT cost_center, category, actual_amount, budget_amount,
       ROUND(variance_amount, 2) AS variance_amount,
       ROUND(variance_pct * 100, 1) AS variance_pct
FROM variance
WHERE month = '2026-03'
ORDER BY variance_amount DESC
LIMIT 3;

-- 7. Vendor ranking within each cost center for a month
SELECT * FROM (
    SELECT month, cost_center_code, vendor, ROUND(SUM(amount), 2) AS spend,
           RANK() OVER (PARTITION BY month, cost_center_code ORDER BY SUM(amount) DESC) AS vendor_rank
    FROM clean_ledger
    WHERE CAST(month AS VARCHAR) = '2026-03'
    GROUP BY month, cost_center_code, vendor
) WHERE vendor_rank <= 3
ORDER BY cost_center_code, vendor_rank;

-- 8. Exception summary
SELECT exception_reason, COUNT(*) AS row_count, ROUND(SUM(amount), 2) AS amount
FROM exceptions GROUP BY ALL ORDER BY row_count DESC;
