-- One output row per invoice, as known at the end of :as_of (UTC).
-- Event and ingest timestamps are independently bounded for reproducible backtests.
WITH visible AS (
  SELECT *, ROW_NUMBER() OVER (
    PARTITION BY event_id ORDER BY ingested_on, rowid
  ) AS replay_order
  FROM gateway
  WHERE event_on <= :as_of AND ingested_on <= :as_of
),
payment_rollup AS (
  SELECT invoice_id,
    SUM(CASE WHEN kind = 'capture' THEN paise ELSE 0 END) AS captured,
    SUM(CASE WHEN kind = 'refund' THEN paise ELSE 0 END) AS refunded,
    SUM(CASE WHEN kind = 'failure' THEN 1 ELSE 0 END) AS failed_attempts,
    MAX(CASE WHEN kind = 'capture' THEN event_on END) AS last_capture_on
  FROM visible WHERE replay_order = 1 GROUP BY invoice_id
),
credit_rollup AS (
  SELECT invoice_id, SUM(paise) AS credits
  FROM credits WHERE posted_on <= :as_of GROUP BY invoice_id
),
amounts AS (
  SELECT i.*, COALESCE(c.credits,0) AS credits,
    COALESCE(p.captured,0) AS captured, COALESCE(p.refunded,0) AS refunded,
    COALESCE(p.failed_attempts,0) AS failed_attempts, p.last_capture_on,
    CAST(JULIANDAY(:as_of)-JULIANDAY(i.due_on) AS INTEGER) AS days_past_due
  FROM invoices i
  LEFT JOIN payment_rollup p USING(invoice_id)
  LEFT JOIN credit_rollup c USING(invoice_id)
  WHERE i.issued_on <= :as_of
),
balances AS (
  SELECT *, billed-credits AS net_billed, captured-refunded AS net_cash,
         billed-credits-captured+refunded AS balance
  FROM amounts
)
SELECT *, CASE
  WHEN net_billed < 0 OR net_cash < 0 THEN 'ledger_review'
  WHEN balance < 0 THEN 'overpayment'
  WHEN refunded > credits AND balance > 0 THEN 'refund_review'
  WHEN balance = 0 THEN 'reconciled'
  WHEN days_past_due <= 0 THEN 'not_due'
  WHEN captured > 0 THEN 'partial_payment'
  WHEN failed_attempts > 0 THEN 'retry_failed'
  ELSE 'unpaid'
END AS status,
CASE
  WHEN days_past_due <= 0 THEN 'not_due'
  WHEN days_past_due <= 7 THEN '01-07'
  WHEN days_past_due <= 30 THEN '08-30'
  ELSE '31+'
END AS aging_bucket
FROM balances ORDER BY invoice_id;
