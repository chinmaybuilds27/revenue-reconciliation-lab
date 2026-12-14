-- Run after python reconcile.py, which materializes the invoice-grain mart.
-- First query: a portfolio bridge. Do not net overpayments against collectible cases.
SELECT SUM(billed) AS gross_billed_paise, SUM(credits) AS credit_paise,
       SUM(net_billed) AS billed_after_credits_paise, SUM(net_cash) AS net_cash_paise,
       SUM(MAX(balance,0)) AS positive_balances_paise,
       SUM(MAX(-balance,0)) AS overpayments_paise
FROM invoice_mart;

-- Second query: identify which segments explain the actionable backlog.
WITH totals AS (
 SELECT plan, channel, COUNT(*) AS invoice_count, SUM(balance) AS open_paise
 FROM invoice_mart
 WHERE status IN ('partial_payment','retry_failed','unpaid') AND days_past_due > 7
 GROUP BY plan, channel
)
SELECT *, ROUND(100.0*open_paise/NULLIF(SUM(open_paise) OVER (),0),1) AS share_pct,
  DENSE_RANK() OVER (ORDER BY open_paise DESC) AS priority
FROM totals ORDER BY priority, plan, channel;

-- Third query: matured collection KPI, showing the actual denominator.
-- A ratio of sums is a value-weighted KPI, not an average of invoice ratios.
SELECT SUBSTR(due_on,1,7) AS due_month, COUNT(*) AS invoice_count,
       SUM(net_billed) AS denominator_paise,
       SUM(MIN(MAX(net_cash,0),net_billed)) AS collected_paise,
       ROUND(100.0*SUM(MIN(MAX(net_cash,0),net_billed))/NULLIF(SUM(net_billed),0),2) AS pct
FROM invoice_mart
WHERE days_past_due >= 14 AND net_billed > 0 AND status <> 'ledger_review'
GROUP BY due_month ORDER BY due_month;
