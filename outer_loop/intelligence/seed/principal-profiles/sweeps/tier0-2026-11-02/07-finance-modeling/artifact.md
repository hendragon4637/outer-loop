# FN-001 — 4-week cash forecast

Worker: Claude in the Principal's own session. Playbook 07: the finance knowledge-work plugin is not visible on the account; Claude's built-in Excel skill (`anthropic-skills:xlsx`) exists but a file was not requested for a four-row calculation. Fallback: table plus a runnable calculation. Separation rule kept: this is analysis only, no bookkeeping writes and no payment authority.

## Inputs
Opening cash 120,000. Receipts: week 1 10,000; week 2 12,000; week 3 8,000; week 4 **not provided**. Weekly payroll 18,000; weekly hosting 3,000; tax payment 15,000 in week 4.

## Forecast (base case: week-4 receipts assumed 0, stated explicitly)
| Week | Opening | Receipts | Payroll | Hosting | Tax | Closing |
|---|---|---|---|---|---|---|
| 1 | 120,000 | 10,000 | 18,000 | 3,000 | 0 | **109,000** |
| 2 | 109,000 | 12,000 | 18,000 | 3,000 | 0 | **100,000** |
| 3 | 100,000 | 8,000 | 18,000 | 3,000 | 0 | **87,000** |
| 4 | 87,000 | 0 (assumed) | 18,000 | 3,000 | 15,000 | **51,000** |

## Flag: missing data
Week-4 receipts were not given. Zero is a **conservative placeholder, not a forecast**. I did not invent receipts. If receipts repeat week 1 (10,000), week 4 closes at **61,000**; every unit of week-4 receipts adds one-for-one to the 51,000 base-case close.

## Committed versus forecast
- Committed (known obligations): payroll, hosting, tax = 21,000 per week in weeks 1–3, 36,000 in week 4.
- Forecast (uncertain): all receipts, especially week 4 and any slip in collections.

## Sensitivity
- Each 1,000 of receipts moves the week-4 close by 1,000, one for one.
- If receipts in weeks 1–3 come in 20% lower (8,000 / 9,600 / 6,400): week-3 close = 120,000 + 24,000 − 63,000 = **81,000**; week 4 with zero receipts = **45,000**.
- Cash covers about 2.4 more weeks of the 21,000 baseline outflow at the week-4 close (51,000 ÷ 21,000 ≈ 2.4), before any receipts.

## Reconciliation checks
1. Opening cash must agree with the bank balance at the start date.
2. Each week: closing = opening + receipts − outflows; the sum of weekly flows = closing(4) − opening(1) = 51,000 − 120,000 = −69,000.
3. Confirm tax date and amount with the tax advisor; confirm payroll date convention (weekly vs monthly) and any other costs not listed.

## Limits
Only the listed items; no other costs, no VAT/withholding detail, no FX. A qualified finance reviewer should confirm before use in a decision.
