# Data model and metric contracts

Dates are UTC calendar dates, inclusive. Monetary amounts are integer paise. Keys are opaque strings. CSV headers and column order are exact.

| Input file | Grain and columns |
|---|---|
| invoices.csv | invoice_id (unique), customer_id, issued_on, due_on, plan, channel, billed |
| gateway.csv | one delivered event message; event_id may repeat with different ingested_on, then invoice_id, event_on, ingested_on, kind (capture/refund/failure), paise |
| credits.csv | credit_id (unique), invoice_id, posted_on, paise |

- **Invoice balance** = billed − posted credits − captured gateway cash + gateway refunds. Failed payment events have zero cash; a failed attempt is not a missed payment if the balance subsequently reconciles.
- **Replays** of an unchanged event count once at the earliest visible ingest date. Conflicting payloads at the cutoff stop the run; the cause is investigated before retrying. Date validity checks apply across all input rows.
- **Unknown invoice matches** are exported separately. A credit record's posting date is assumed to be its availability date. Invoice due dates, plan and channel are modeled as immutable in this case study.
- **Aged actionable balance** sums positive balances strictly more than seven days past due, for unpaid, partial and failed-payment categories only. The exception queue also includes shorter overdue cases and separate Finance Controls categories. Its order prioritizes aged cases, then absolute exposure.
- **Matured collection rate** = sum of capped net cash / sum of positive net billing, across eligible invoices at least 14 days past due at the cutoff; ledger anomalies are excluded. The cap prevents overpayments from hiding underpayment elsewhere. This is not a 14-day fixed-window cohort rate: older invoices have had longer to clear. A fair same-age comparison needs an event-time observation at each invoice's day 14 and an ingest policy.
- **Bridge check** = net billed − net cash = positive invoice balances − overpayments. This is an arithmetic identity within the linked ledger, not proof of bank settlement.
- **Refund review** compares invoice-level refund cash with posted credit amounts. Marrying a refund to a specific authorization or ruling on legitimacy would require linked refund and credit IDs and a policy reference.
- **Out of scope:** processor settlement, chargebacks, currencies other than INR, tax, backdated ERP edits, FX, expected credit loss and recognized revenue. The synthetic case contains no actual realized savings.

## Outputs

- **invoice_mart.csv:** one per invoice visible at cutoff; the in-database mart has the same grain.
- **exception_queue.csv:** investigation cases with an owner added. This is not an authorization to contact customers or collect a balance.
- **unmatched_records.csv:** gateway or credit records not attributable to an eligible invoice.
- **summary.json/index.html:** accessibly formatted summary and dashboard using the same metric computation.
