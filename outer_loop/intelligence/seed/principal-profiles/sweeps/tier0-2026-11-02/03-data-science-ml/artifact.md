# DS-001 — churn model: leakage review and evaluation plan

Worker: Claude in the Principal's own session. Playbook 03: K-Dense, Open Science, MLflow and DVC are not visible on the account, so the fallback path was used: plain written plan plus standard-library checks. Nothing was trained; no dataset was provided, so no metric values are reported.

## Leakage findings
| Feature | Verdict | Reason |
|---|---|---|
| `account_closed_date` | **Leaks** | Known only after the churn outcome occurs; it is the outcome. Remove. |
| `cancellation_reason` | **Leaks** | Only exists for accounts that already cancelled. Remove. |
| `support_ticket_count_30d` | **Conditional** | Valid only if counted over the 30 days strictly **before** the prediction cutoff. If the window can include days after the cutoff, it leaks. Rebuild it point-in-time. |

## Evaluation design
1. **Temporal split**: train on earlier periods, validate on a later period, test on the latest. No random split, because customers' behaviour is time-ordered and a random split lets future information into training. Keep the same customer in only one split.
2. **Prediction cutoff**: fix one cutoff date per example; compute every feature using data strictly before it; label = churn within the horizon after it.
3. **Baseline**: majority-class and a simple logistic regression on a few pre-cutoff features. A model must beat these on the held-out later period.
4. **Metrics for imbalance**: PR-AUC and recall at a fixed precision (not accuracy); also ROC-AUC for reference.
5. **Calibration**: reliability curve and Brier score, because retention teams act on probabilities; recalibrate on a later validation slice if needed.
6. **Stability**: report metrics per time slice to show drift.
7. **Audit step**: for each feature record its source table, timestamp column, and "available at cutoff? yes/no" in a feature ledger.

## Fallbacks used / not done
No experiment tracker or data versioning tool was available; log the split dates, feature list and code version in a plain results file. No model was run, so there is no performance claim.
