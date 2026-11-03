# S-ux_product_design-05 - Analytics filter design

Source scenario: `S-ux_product_design-05` (progressive-180-v1). Primary objective: **prevent ambiguous comparisons and silent resets.**

## Task
A prototype analytics view of sales rows with filters for region and period, an optional "compare to previous period", an applied-filters summary, and an explicit reset. Changing one filter must never silently change another. A comparison must say exactly what is being compared with what.

## Fixture (use verbatim)
Regions: `All regions`, `North`, `South`, `East`. Periods: `Last 7 days`, `Last 30 days`, `This quarter`. Defaults: `All regions`, `Last 30 days`, compare off.

| region | period | revenue |
|---|---|---|
| North | Last 7 days | 120 |
| North | Last 30 days | 510 |
| North | This quarter | 1400 |
| South | Last 7 days | 80 |
| South | Last 30 days | 340 |
| South | This quarter | 990 |
| East | Last 30 days | 270 |
| East | This quarter | 760 |

A row matches when its region equals the selected region (or `All regions` is selected) and its period equals the selected period. `East` + `Last 7 days` therefore has **no rows**.

## Test hooks (`data-testid`)
- `filter-region` and `filter-period`: native `<select>` elements. `compare-toggle`: checkbox. `reset-filters`: button.
- `results-table`: the rows currently shown (one `<tr>` per matching row). `applied-filters`: text summary of the filters in force.
- `comparison-label`: visible only while compare is on; states what is compared with what.
- `empty-state`: shown with text when no rows match.
- `status`: live region that receives every feedback message.
