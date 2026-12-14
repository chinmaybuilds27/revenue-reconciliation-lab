# Revenue Reconciliation Lab

An end-to-end finance analytics case study: reconcile subscription invoices, gateway activity and credit notes, then turn the discrepancies into a prioritized investigation queue.

**Decision:** Which balances should Collections pursue, and which need a payment retry, a refund review, or ledger investigation instead?

**Data:** Fully synthetic INR transactions. No customer information, employer records, or credentials. Results illustrate the method, not actual revenue or job experience.

![Verified sample dashboard summary: 4,800 invoices, INR 261,023.50 in the aged collections queue, and a 94.36% matured collection rate](docs/dashboard-preview.svg)

## Run it

Use Python 3.10+ (standard library only; no accounts, API keys, or database server).

~~~bash
python reconcile.py
python -m unittest discover -s tests -v
~~~

On Windows use **py** in place of **python** if Python Launcher is installed. Open **output/index.html** in a browser. A checked-in [sample dashboard](docs/index.html) and [sample metrics](docs/summary.json) show the default run. The HTML file is downloadable and opens locally; GitHub does not render it as a hosted dashboard.

Reproduce a point-in-time snapshot or audit existing CSVs with matching schemas:

~~~bash
python reconcile.py --as-of 2026-10-01 --out october_snapshot
python reconcile.py --input output --as-of 2026-10-31 --out independent_rerun
~~~

Each run needs a fresh output directory. **output/audit.sqlite** contains the raw tables and **invoice_mart**. Use the [three portfolio SQL queries](sql/portfolio_queries.sql) in any SQLite client. For Power BI, import **invoice_mart.csv**, **exception_queue.csv** and **unmatched_records.csv** separately. Money columns are integer paise: divide totals by 100 to display INR. Share CSVs or exports only under the appropriate data policy.

## The result and the decision

All figures below come from the seeded sample as of **31 October 2026**.

| Question | Verified sample result |
|---|---:|
| How much was billed after credits? | ₹57,65,718.75 |
| How much gateway cash could we link to invoices, net of refunds? | ₹48,61,023.75 |
| What is actually in the aged collections queue? | **₹2,61,023.50 across 253 invoices** |
| What share of matured billed value was collected? | **94.36% across 3,713 eligible invoices** |
| What could be double-counted or misrouted? | 204 replay rows; ₹8,910 in unmatched receipts |

The two largest aged segments are Growth/Card and Growth/UPI: **₹99,683.50**, 38.2% of the aged queue. Pilot routing in those segments before expanding: retries to Payments Ops, unpaid cases to Collections, refund discrepancies to Finance Controls. Start with highest absolute exposure. Compare segment volume and overdue rate before calling either channel inherently riskier.

Do **not** call the difference between net billing and net cash “revenue lost.” It includes balances not yet due, timing differences, overpayments, refunds to investigate, and balances that might still be collected. The recovered amount is unknown.

## Why this is more than a dashboard

- **Grain control:** Roll gateway and credit-note records up independently before joining them to invoices. A direct many-to-many join can inflate both cash and credits.
- **Point-in-time correctness:** Enforce event date and ingest date so a payment that arrived after cutoff does not silently rewrite the earlier snapshot.
- **Auditability:** Reject conflicting duplicate IDs and impossible chronology. Isolate unlinked receipts rather than treating them as cash against a known invoice. Reconcile positive open balances separately from overpayments.
- **Operational output:** The queue gives each exception an investigation owner and a sort order. A deliberately conservative KPI includes only mature balances and caps attributed cash at the billed value per invoice.

[Data dictionary and metric definitions](docs/data-model.md) · [One-page decision memo and interview walkthrough](docs/decision-memo.md) · [SQL model](sql/reconcile.sql)
