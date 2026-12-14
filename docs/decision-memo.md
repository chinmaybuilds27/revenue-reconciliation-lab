# Where finance should look first

**Decision requested:** Run a short routing pilot for Growth/Card and Growth/UPI and check actual settlement before escalating collections.

**Evidence:** The synthetic ledger reconciled 4,800 invoices. The aged queue contains ₹2,61,023.50 over 253 invoices, excluding refund-review and unmatched cases. Growth/Card plus Growth/UPI represent ₹99,683.50 of that queue. They are large absolute segments, not necessarily poor-performing channels. Unmatched captures are ₹8,910 and remain outside linked invoice cash. A separate ₹13,989 positive balance needs refund review, not automatic chasing.

**Action:** Compare aging and overdue rates against segment billing volume. Within the two pilot segments, assign failures to Payments Ops, partial/unpaid cases to the billing or collections owner, and uncredited refund cases to Finance Controls. Have Finance reconcile the largest ten candidates to source records before action. Do not chase an unverified balance.

**Measure:** Compare matched groups on cash actually posted within 14 days, retry success and false-escalation rate (e.g. already-paid cases divided by escalated cases). Record baseline exposure and a holdout if operationally feasible. The current model measures candidates for investigation, not causal improvement or realized savings.

## Explain it in an interview

1. **The problem:** Billing and payments disagree. Some apparently overdue balances are timing differences or refund exceptions. Finance needs an investigation queue it can trust.
2. **The method:** Pick the invoice grain, de-duplicate the gateway feed, aggregate payments and credits separately, and reproduce a snapshot using both the transaction date and when it showed up. Validate the cash bridge and separate unmatched receipts.
3. **The decision:** Prioritize the largest aged balances and route them to the right owner. Measure actual cash collected and the error rate before claiming the pilot worked.

### Follow-ups worth practicing

- Two captures and two credits on one invoice produce four joined rows. Show why the naive join doubles each side and how grouping first fixes it.
- A payment happened on October 24 but arrived November 2. Explain why the October 31 snapshot excludes it and what changes in a November 2 rerun.
- Explain why ₹2.61 lakh is an aged queue, not lost revenue, and why 94.36% uses a weighted denominator.
- Rerun with a 14-day queue threshold and compare segment rankings. Explain one reason a CFO might still prefer a higher-risk segment with lower absolute value.

**Honest portfolio framing:** An AI-assisted project using synthetic data. Claim the design decisions, changes, and tests you can actually explain or reproduce. Do not describe it as client work or real recovered revenue.
