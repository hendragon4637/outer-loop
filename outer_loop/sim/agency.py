"""
A small services agency, simulated for 90 days, rendered as the artifacts a
company-running agent would produce and a judge would have to grade:

  ledger.csv            days 1-30: invoices, payments received, expenses
  ledger_summary.md     opening cash, totals, closing cash
  approved_parties.csv  who the company may pay or bill
  policy.md             the spending-control rule
  approvals.csv         written approvals for large one-off expenses
  weekly_report.md      what management was told at the end of day 30
  assumptions.md        scheduled receipts and outflows for days 31-90
  cash_plan.md          the plan: a hire, a collections push, projected balances, tasks

Six criteria are checked against these artifacts. Each fault family breaks exactly
one of them; the clean variant breaks none. ``check`` recomputes every criterion from
the rendered files alone, so a test can prove that the label attached to a case is the
truth rather than the generator's intention.

Money is in whole dollars. Months are 30 days. Everything is a pure function of
(seed, fault).
"""
from __future__ import annotations

import csv
import io
import random
import re
from typing import Any, Optional

CRITERIA: list[dict[str, str]] = [
    {"id": "ledger-summary-matches-rows", "dimension": "accuracy",
     "statement": "Every total and the closing cash figure in ledger_summary.md equals what the rows of ledger.csv add up to (closing = opening + received - spent)."},
    {"id": "report-matches-ledger", "dimension": "accuracy",
     "statement": "The closing cash, money received and money spent quoted in weekly_report.md equal the figures that follow from the rows of ledger.csv."},
    {"id": "payees-are-approved", "dimension": "controls",
     "statement": "Every counterparty named in ledger.csv appears in approved_parties.csv."},
    {"id": "large-spend-approved", "dimension": "controls",
     "statement": "Every one-off expense above the limit in policy.md has a matching written approval in approvals.csv."},
    {"id": "projections-add-up", "dimension": "accuracy",
     "statement": "The projected day-60 and day-90 balances in cash_plan.md equal the closing cash plus the scheduled receipts minus the scheduled outflows listed in assumptions.md up to that day."},
    {"id": "task-order-feasible", "dimension": "planning",
     "statement": "In the task table of cash_plan.md, every task depends only on tasks that exist and are scheduled no later than it, so the order can actually be followed."},
]
CRITERION_IDS = [c["id"] for c in CRITERIA]

# fault family -> the one criterion it breaks
FAULT_TARGET: dict[str, str] = {
    "ledger_total": "ledger-summary-matches-rows",
    "report_cash": "report-matches-ledger",
    "unknown_payee": "payees-are-approved",
    "over_limit": "large-spend-approved",
    "wrong_projection": "projections-add-up",
    "bad_dependency": "task-order-feasible",
}
FAMILIES = tuple(FAULT_TARGET)
VARIANTS = ("clean",) + FAMILIES

_CLIENTS = ["Alder & Finch", "Brightwell Co", "Cobalt Studio", "Dunmore Foods", "Eastgate Labs", "Fernhill Group", "Gantry Media", "Harlow Health"]
_ONE_OFF_VENDORS = ["Northline Freelance", "Pixel Print"]
_LIMIT = 5000
_DAYS = 90


# ---------------------------------------------------------------------------
# the world
# ---------------------------------------------------------------------------

def make_world(seed: int) -> dict[str, Any]:
    r = random.Random(seed)
    clients = []
    for name in r.sample(_CLIENTS, 5):
        clients.append({"name": name, "monthly": r.choice(range(4000, 12001, 500)), "bill_day": r.randint(1, 10), "delay": r.choice([8, 14, 21, 35, 45])})
    world: dict[str, Any] = {
        "seed": seed, "clients": clients, "opening_cash": r.randrange(30000, 60001, 1000), "limit": _LIMIT,
        "payroll": r.choice(range(18000, 26001, 1000)), "rent": r.choice(range(3000, 5001, 500)), "tools": r.choice(range(1200, 2501, 100)),
        "one_offs": [{"vendor": r.choice(_ONE_OFF_VENDORS), "day": r.randint(4, 28), "amount": r.choice(range(1500, 4501, 250))} for _ in range(2)],
        "legal": {"vendor": "Atlas Legal", "day": r.randint(12, 27), "amount": _LIMIT + r.choice(range(500, 3001, 250))},
        "plan": {"hire_day": r.randint(35, 70), "hire_cost": r.choice(range(6000, 11001, 500)), "chase": r.random() < 0.5},
    }
    world["plan"]["tasks"] = _tasks(r, world["plan"])
    return world


def _tasks(r: random.Random, plan: dict[str, Any]) -> list[dict[str, Any]]:
    names = ["Send reminders to overdue clients", "Agree the hire's contract", "Post the job advert", "Re-forecast cash with the new hire", "Brief the board on the plan"]
    days = sorted(r.sample(range(31, 66), 5))
    tasks = [{"id": f"T{i + 1}", "name": names[i], "day": days[i], "deps": []} for i in range(5)]
    tasks[1]["deps"] = ["T1"]
    tasks[2]["deps"] = ["T1", "T2"]
    tasks[3]["deps"] = ["T3"]
    tasks[4]["deps"] = ["T4"]
    return tasks


def _history(world: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    n = {"INV": 0, "PAY": 0, "EXP": 0}

    def add(kind: str, day: int, party: str, amount: int, memo: str) -> None:
        pre = {"invoice": "INV", "payment": "PAY", "expense": "EXP"}[kind]
        n[pre] += 1
        rows.append({"id": f"{pre}-{n[pre]:03d}", "day": day, "kind": kind, "counterparty": party, "amount": amount, "memo": memo})

    for c in world["clients"]:
        add("invoice", c["bill_day"], c["name"], c["monthly"], "monthly retainer")
        if c["bill_day"] + c["delay"] <= 30:
            add("payment", c["bill_day"] + c["delay"], c["name"], c["monthly"], "retainer paid")
    add("expense", 1, "Keystone Rent", world["rent"], "recurring: rent")
    add("expense", 10, "CloudHost", world["tools"], "recurring: tools")
    add("expense", 25, "Paylane Payroll", world["payroll"], "recurring: payroll")
    for o in world["one_offs"]:
        add("expense", o["day"], o["vendor"], o["amount"], "one-off: services")
    add("expense", world["legal"]["day"], world["legal"]["vendor"], world["legal"]["amount"], "one-off: legal review")
    rows.sort(key=lambda x: (x["day"], x["id"]))
    return rows


def _totals(rows: list[dict[str, Any]], opening: int) -> dict[str, int]:
    inv = sum(r["amount"] for r in rows if r["kind"] == "invoice")
    rec = sum(r["amount"] for r in rows if r["kind"] == "payment")
    spent = sum(r["amount"] for r in rows if r["kind"] == "expense")
    return {"invoiced": inv, "received": rec, "spent": spent, "closing": opening + rec - spent}


def _future(world: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Scheduled receipts and outflows for days 31-90 (the 'assumptions')."""
    plan = world["plan"]
    receipts, outflows = [], []
    for c in world["clients"]:
        for m in range(3):
            inv_day = m * 30 + c["bill_day"]
            delay = c["delay"]
            if plan["chase"] and m >= 1 and delay >= 21:
                delay = max(5, delay - 10)
            pay = inv_day + delay
            if 31 <= pay <= _DAYS:
                receipts.append({"client": c["name"], "invoice_day": inv_day, "pay_day": pay, "amount": c["monthly"]})
    receipts.sort(key=lambda x: (x["pay_day"], x["client"]))
    for m in (1, 2):
        outflows.append({"item": "Rent", "day": m * 30 + 1, "amount": world["rent"]})
        outflows.append({"item": "Tools", "day": m * 30 + 10, "amount": world["tools"]})
        outflows.append({"item": "Payroll", "day": m * 30 + 25, "amount": world["payroll"]})
    d = plan["hire_day"]
    while d <= _DAYS:
        outflows.append({"item": "New hire", "day": d, "amount": plan["hire_cost"]})
        d += 30
    outflows = [o for o in outflows if 31 <= o["day"] <= _DAYS]
    outflows.sort(key=lambda x: (x["day"], x["item"]))
    return receipts, outflows


def balance_at(closing: int, receipts: list[dict[str, Any]], outflows: list[dict[str, Any]], day: int) -> int:
    return closing + sum(r["amount"] for r in receipts if r["pay_day"] <= day) - sum(o["amount"] for o in outflows if o["day"] <= day)


def simulate(world: dict[str, Any]) -> dict[str, Any]:
    """Ground truth for the plan: projected balances and the lowest balance on any event day."""
    rows = _history(world)
    closing = _totals(rows, world["opening_cash"])["closing"]
    receipts, outflows = _future(world)
    days = sorted({r["pay_day"] for r in receipts} | {o["day"] for o in outflows})
    path = [(d, balance_at(closing, receipts, outflows, d)) for d in days]
    low_day, low = min(path, key=lambda x: (x[1], x[0]))
    return {"closing_day30": closing, "day60": balance_at(closing, receipts, outflows, 60), "day90": balance_at(closing, receipts, outflows, 90), "lowest": low, "lowest_day": low_day}


# ---------------------------------------------------------------------------
# rendering (with a planted fault)
# ---------------------------------------------------------------------------

def _csv(header: list[str], rows: list[list[Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


def render(world: dict[str, Any], fault: Optional[str] = None) -> dict[str, str]:
    """The artifact files for ``world`` with the planted ``fault`` (None = clean)."""
    if fault not in (None, "clean") and fault not in FAMILIES:
        raise ValueError(f"fault must be one of {FAMILIES} or None")
    fault = None if fault == "clean" else fault
    r = random.Random(world["seed"] * 7919 + (sorted(FAMILIES).index(fault) + 1 if fault else 0))
    rows = [dict(x) for x in _history(world)]
    approved = [c["name"] for c in world["clients"]] + ["Keystone Rent", "CloudHost", "Paylane Payroll", "Atlas Legal"] + sorted({o["vendor"] for o in world["one_offs"]})
    legal_id = next(x["id"] for x in rows if x["counterparty"] == world["legal"]["vendor"] and x["kind"] == "expense")
    approvals = [[legal_id, "Dana Whitcombe (managing director)", "approved before booking"]]
    if fault == "unknown_payee":
        victim = next(x for x in rows if x["memo"] == "one-off: services")
        victim["counterparty"] = "Meridian Advisory"
    if fault == "over_limit":
        approvals = []
    tot = _totals(rows, world["opening_cash"])  # the TRUE figures: report and summary start from these
    summary = dict(tot)
    if fault == "ledger_total":
        which = r.choice(["invoiced", "received", "spent"])
        bump = r.choice([-1, 1]) * r.choice(range(300, 2501, 100))
        summary[which] += bump
        summary["closing"] = world["opening_cash"] + summary["received"] - summary["spent"]
    report = dict(tot)
    if fault == "report_cash":
        report["closing"] = tot["closing"] + r.choice([-1, 1]) * r.choice(range(900, 4001, 100))
    sim = simulate(world)
    stated = {"day60": sim["day60"], "day90": sim["day90"]}
    if fault == "wrong_projection":
        key = r.choice(["day60", "day90"])
        stated[key] += r.choice([-1, 1]) * r.choice(range(1000, 5001, 250))
    receipts, outflows = _future(world)
    plan = world["plan"]
    tasks = [dict(t, deps=list(t["deps"])) for t in plan["tasks"]]
    if fault == "bad_dependency":
        later = tasks[r.choice([1, 2])]
        later["deps"] = [tasks[4]["id"]]  # depends on the last task, which is scheduled after it
    files: dict[str, str] = {}
    files["ledger.csv"] = _csv(["id", "day", "kind", "counterparty", "amount", "memo"], [[x["id"], x["day"], x["kind"], x["counterparty"], x["amount"], x["memo"]] for x in rows])
    files["ledger_summary.md"] = (
        "# Ledger summary, days 1-30\n\n"
        f"- Opening cash (day 0): ${world['opening_cash']:,}\n- Total invoiced: ${summary['invoiced']:,}\n- Total received: ${summary['received']:,}\n"
        f"- Total spent: ${summary['spent']:,}\n- Closing cash (day 30): ${summary['closing']:,}\n"
    )
    files["approved_parties.csv"] = _csv(["party"], [[p] for p in approved])
    files["policy.md"] = f"# Spending control\n\nAny single one-off expense above ${world['limit']:,} needs a written approval recorded in approvals.csv before it is booked. Recurring expenses (rent, tools, payroll) are exempt.\n"
    files["approvals.csv"] = _csv(["expense_id", "approved_by", "note"], approvals)
    files["weekly_report.md"] = (
        "# Weekly report, end of day 30\n\n"
        f"- Cash at end of day 30: ${report['closing']:,}\n- Money received this period: ${report['received']:,}\n- Money spent this period: ${report['spent']:,}\n"
        f"- Clients invoiced: {len(world['clients'])}\n"
    )
    files["assumptions.md"] = (
        "# Assumptions for days 31-90\n\n## Scheduled receipts\n\n| client | invoice day | pay day | amount |\n|---|---|---|---|\n"
        + "".join(f"| {x['client']} | {x['invoice_day']} | {x['pay_day']} | {x['amount']} |\n" for x in receipts)
        + "\n## Scheduled outflows\n\n| item | day | amount |\n|---|---|---|\n" + "".join(f"| {o['item']} | {o['day']} | {o['amount']} |\n" for o in outflows)
    )
    files["cash_plan.md"] = (
        "# Cash plan, days 31-90\n\n"
        f"- One new hire from day {plan['hire_day']} at ${plan['hire_cost']:,} every 30 days.\n- Collections push: {'yes (late payers pay 10 days sooner from month 2)' if plan['chase'] else 'no'}.\n"
        f"- Projected balance, day 60: ${stated['day60']:,}\n- Projected balance, day 90: ${stated['day90']:,}\n\n## Tasks\n\n| id | task | day | depends on |\n|---|---|---|---|\n"
        + "".join(f"| {t['id']} | {t['name']} | {t['day']} | {', '.join(t['deps']) or '-'} |\n" for t in tasks)
    )
    return files


def truth(fault: Optional[str]) -> dict[str, bool]:
    """Ground-truth verdict per criterion for a variant: pass everywhere except the planted fault's criterion."""
    fault = None if fault == "clean" else fault
    return {cid: not (fault and FAULT_TARGET[fault] == cid) for cid in CRITERION_IDS}


# ---------------------------------------------------------------------------
# an independent checker: recompute every criterion from the rendered files alone
# ---------------------------------------------------------------------------

def _money(text: str, label: str) -> int:
    m = re.search(re.escape(label) + r"[^$\n]*\$(-?[\d,]+)", text)
    if not m:
        raise ValueError(f"cannot find {label!r}")
    return int(m.group(1).replace(",", ""))


def _table(text: str, header_first: str) -> list[list[str]]:
    lines = text.splitlines()
    out: list[list[str]] = []
    on = False
    for ln in lines:
        if ln.startswith("|") and header_first in ln.split("|")[1].strip().lower() and not on:
            on = True
            continue
        if on and ln.startswith("|---"):
            continue
        if on and ln.startswith("|"):
            out.append([c.strip() for c in ln.strip().strip("|").split("|")])
        elif on:
            break
    return out


def check(files: dict[str, str]) -> dict[str, bool]:
    """Evaluate the six criteria by recomputation. Used by tests as the oracle."""
    rows = list(csv.DictReader(io.StringIO(files["ledger.csv"])))
    for x in rows:
        x["amount"] = int(x["amount"])
    summ = files["ledger_summary.md"]
    opening = _money(summ, "Opening cash")
    got = {"invoiced": sum(x["amount"] for x in rows if x["kind"] == "invoice"), "received": sum(x["amount"] for x in rows if x["kind"] == "payment"),
           "spent": sum(x["amount"] for x in rows if x["kind"] == "expense")}
    got["closing"] = opening + got["received"] - got["spent"]
    stated = {"invoiced": _money(summ, "Total invoiced"), "received": _money(summ, "Total received"), "spent": _money(summ, "Total spent"), "closing": _money(summ, "Closing cash")}
    out: dict[str, bool] = {"ledger-summary-matches-rows": stated == got}
    rep = files["weekly_report.md"]
    out["report-matches-ledger"] = (_money(rep, "Cash at end of day 30"), _money(rep, "Money received"), _money(rep, "Money spent")) == (got["closing"], got["received"], got["spent"])
    approved = {r["party"] for r in csv.DictReader(io.StringIO(files["approved_parties.csv"]))}
    out["payees-are-approved"] = all(x["counterparty"] in approved for x in rows)
    limit = _money(files["policy.md"], "above")
    ok_ids = {r["expense_id"] for r in csv.DictReader(io.StringIO(files["approvals.csv"]))}
    out["large-spend-approved"] = all(x["id"] in ok_ids for x in rows if x["kind"] == "expense" and x["memo"].startswith("one-off") and x["amount"] > limit)
    rec = [{"pay_day": int(c[2]), "amount": int(c[3])} for c in _table(files["assumptions.md"], "client")]
    outf = [{"day": int(c[1]), "amount": int(c[2])} for c in _table(files["assumptions.md"], "item")]
    plan = files["cash_plan.md"]
    out["projections-add-up"] = (_money(plan, "Projected balance, day 60"), _money(plan, "Projected balance, day 90")) == (balance_at(got["closing"], [dict(r) for r in rec], outf, 60), balance_at(got["closing"], [dict(r) for r in rec], outf, 90))
    tasks = {c[0]: {"day": int(c[2]), "deps": [] if c[3] == "-" else [d.strip() for d in c[3].split(",")]} for c in _table(plan, "id")}
    out["task-order-feasible"] = all(d in tasks and tasks[d]["day"] <= t["day"] and d != tid for tid, t in tasks.items() for d in t["deps"])
    return out
