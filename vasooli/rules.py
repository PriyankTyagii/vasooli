"""Step 5: apply the distributor's business rules. Proposes actions; changes nothing.

Actions are applied to the books only after approval (see approvals.py), so a
wrong guess never silently moves money.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from .ledger import Book, inr, parse_date
from .resolve import Match, clean_query, score_rules
from .trace import Trace
from .understand import Understanding


@dataclass
class Action:
    type: str
    description: str
    money: bool
    params: dict[str, Any] = field(default_factory=dict)


@dataclass
class Outcome:
    headline: str
    template: str
    recipient: str                    # customer id, or "staff:<phone>", or "owner"
    facts: dict[str, Any] = field(default_factory=dict)
    actions: list[Action] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    internal_note: str | None = None


# ---- payments ----------------------------------------------------------------------
def find_bank_credit(book: Book, cid: str, amount: float, around: datetime) -> dict[str, Any] | None:
    cfg = book.rules["bank_verification"]
    window = timedelta(days=cfg["date_window_days"])
    name = book.customer(cid)["name"]
    for line in book.bank:
        if line["credit"] <= 0 or abs(line["credit"] - amount) > cfg["amount_tolerance"]:
            continue
        if abs(parse_date(line["date"]) - around.date()) > window:
            continue
        ranked = score_rules(clean_query(line["narration"]), book)
        if ranked[0][0] == cid or name.split()[0].lower() in line["narration"].lower():
            return line
    return None


def allocate(book: Book, cid: str, amount: float, named: list[str] | None = None) -> tuple[list[dict], float]:
    """Settle invoices named in the message first, then the oldest due. Returns (allocations, unapplied)."""
    open_inv = book.open_invoices(cid)
    order = [i for n in (named or []) for i in open_inv if i["no"] == n]
    order += [i for i in open_inv if i not in order]
    left, allocs = amount, []
    for inv in order:
        if left <= 0.5:
            break
        due = inv["amount"] - inv["paid"]
        take = min(due, left)
        allocs.append({"invoice": inv["no"], "applied": round(take, 2), "open_before": due,
                       "status": "settled" if take >= due - 0.5 else "partial"})
        left -= take
    return allocs, round(max(left, 0), 2)


def check_remittance(book: Book, und: Understanding, trace: Trace) -> tuple[list[dict], list[str], float]:
    """Per-line check of a remittance advice: TDS rate and any unexplained short payment."""
    rules = book.rules
    rates = rules["tds"]["accepted_sections"]
    section = und.fields.get("tds_section")
    tol = rules["allocation"]["short_payment_tolerance"]
    allocs, flags, short_total = [], [], 0.0
    for row in und.fields["remittance_rows"]:
        inv = book.invoice(row["invoice"])
        open_amt = inv["amount"] - inv["paid"] if inv else 0
        rate = row["tds"] / row["invoice_amount"] if row["invoice_amount"] else 0
        tds_ok = section in rates and abs(rate - rates[section]) <= rules["tds"]["rate_tolerance"]
        short = round(open_amt - row["paid"] - (row["tds"] if tds_ok else 0), 2)
        status = "settled" if short <= tol else "short"
        allocs.append({"invoice": row["invoice"], "applied": row["paid"], "tds": row["tds"] if tds_ok else 0,
                       "open_before": open_amt, "short": max(short, 0), "status": status})
        if not tds_ok and row["tds"]:
            flags.append(f"{row['invoice']}: TDS ₹{inr(row['tds'])} does not match section {section}")
        if short > tol:
            short_total += short
            flags.append(f"{row['invoice']}: short by ₹{inr(short)} with no reason given")
    trace.local("rules", "remittance check",
                f"{len(allocs)} invoices; TDS u/s {section} checked; unexplained short ₹{inr(short_total)}.",
                allocations=allocs)
    return allocs, flags, short_total


def payment_rules(msg, und: Understanding, match: Match, perception, book: Book, trace: Trace) -> Outcome:
    received = datetime.fromisoformat(msg["received_at"])
    cid = match.customer_id
    c = book.customer(cid)
    f = und.fields
    bank_line = perception.extra.get("bank_line")
    amount = bank_line["credit"] if bank_line else f.get("amount")
    facts: dict[str, Any] = {"contact": c["contact"], "customer": c["name"], "amount": amount,
                             "date": received.strftime("%d %b")}
    if amount is None:
        return Outcome("Payment mentioned without an amount: asking", "ask_amount", cid, facts)

    # Cheques: nothing has reached the bank yet.
    if f.get("mode") == "cheque":
        allocs, _ = allocate(book, cid, amount, f.get("invoices"))
        inv_list = ", ".join(a["invoice"] for a in allocs)
        facts.update(cheque=f.get("cheque_no", "?"), invoices=inv_list)
        trace.local("rules", "cheque rule", f"Cheque {facts['cheque']} recorded as pending clearance; "
                    f"provisionally against {inv_list}.")
        return Outcome(f"Cheque ₹{inr(amount)} from {c['name']} recorded, pending clearance",
                       "cheque_noted", cid, facts,
                       [Action("record_cheque", f"Record cheque {facts['cheque']} for ₹{inr(amount)}, "
                               f"pending clearance, against {inv_list}", True,
                               {"customer": cid, "amount": amount, "cheque": facts["cheque"], "allocations": allocs})])

    line = bank_line or find_bank_credit(book, cid, amount, received)
    if line is None and f.get("mode") != "cash":
        trace.local("rules", "bank verification", f"No matching ₹{inr(amount)} credit in the statement yet.")
        return Outcome(f"₹{inr(amount)} claimed by {c['name']}, not yet in the bank", "payment_awaiting",
                       cid, facts, flags=["claimed payment not found in bank statement"])
    if line:
        trace.local("rules", "bank verification",
                    f"Verified against bank line {line['line']} ({line['date']}, ₹{inr(line['credit'])}).")
        facts["bank_ref"] = line["ref"]

    actions: list[Action] = []
    flags: list[str] = []
    if "remittance_rows" in f:
        allocs, flags, short = check_remittance(book, und, trace)
        tds = sum(a["tds"] for a in allocs)
        facts.update(paid=amount, tds=tds, ref=f.get("utr") or facts.get("bank_ref", ""),
                     invoices=", ".join(a["invoice"] for a in allocs))
        actions.append(Action("apply_payment", f"Apply ₹{inr(amount)} across {len(allocs)} invoices", True,
                              {"customer": cid, "amount": amount, "allocations": allocs}))
        if tds:
            actions.append(Action("record_tds", f"Book TDS receivable ₹{inr(tds)} u/s {f.get('tds_section')}",
                                  True, {"customer": cid, "amount": tds, "section": f.get("tds_section")}))
        shorts = [a for a in allocs if a["status"] == "short"]
        if shorts:
            facts.update(short_invoice=shorts[0]["invoice"], short=short)
            actions.append(Action("flag_short", f"Raise query for ₹{inr(short)} short on {shorts[0]['invoice']}",
                                  False, {"invoice": shorts[0]["invoice"], "amount": short}))
            template = "remittance_short"
        else:
            template = "payment_confirmed"
    else:
        allocs, unapplied = allocate(book, cid, amount, f.get("invoices"))
        facts["invoices"] = ", ".join(a["invoice"] for a in allocs) or "your account"
        trace.local("rules", "allocation (named invoices, then oldest due)",
                    "; ".join(f"{a['invoice']} ₹{inr(a['applied'])} {a['status']}" for a in allocs) +
                    (f"; ₹{inr(unapplied)} on account" if unapplied else ""), allocations=allocs)
        actions.append(Action("apply_payment", f"Apply ₹{inr(amount)} to {facts['invoices']}", True,
                              {"customer": cid, "amount": amount, "allocations": allocs, "on_account": unapplied}))
        template = "payment_confirmed"
    applied = sum(a["applied"] + a.get("tds", 0) for a in allocs)
    facts["balance"] = inr(max(book.outstanding(cid) - applied, 0))
    return Outcome(f"₹{inr(amount)} from {c['name']} matched and allocated", template, cid, facts, actions, flags)


# ---- orders ------------------------------------------------------------------------
def order_rules(msg, und, match, book: Book, trace: Trace) -> Outcome:
    cid = match.customer_id
    c = book.customer(cid)
    cfg = book.rules["credit_hold"]
    overdue = book.overdue(cid)
    outstanding = book.outstanding(cid)
    oldest = max((d for _, d in overdue), default=0)
    overdue_amt = sum(i["amount"] - i["paid"] for i, _ in overdue)
    order = ", ".join(f"{l['qty']} {l['unit']} {l['item']}" for l in und.fields.get("order_lines", [])) or "new order"
    facts = {"contact": c["contact"], "order": order, "overdue": inr(overdue_amt), "days": oldest,
             "outstanding": inr(outstanding), "limit": inr(c["credit_limit"])}
    reasons = []
    if oldest > cfg["max_days_overdue"]:
        reasons.append(f"oldest bill {oldest} days overdue (limit {cfg['max_days_overdue']})")
    if cfg["use_credit_limit"] and outstanding >= c["credit_limit"]:
        reasons.append(f"outstanding ₹{inr(outstanding)} ≥ credit limit ₹{inr(c['credit_limit'])}")
    if reasons:
        trace.local("rules", "credit hold", "Hold the order: " + "; ".join(reasons) + ".")
        return Outcome(f"Order from {c['name']} held: {reasons[0]}", "order_hold", cid, facts,
                       [Action("hold_order", f"Hold order ({order}) until ₹{inr(overdue_amt)} overdue is cleared",
                               False, {"customer": cid, "order": order, "reasons": reasons})],
                       flags=reasons)
    trace.local("rules", "credit hold", "Within credit terms, so the order can go out.")
    return Outcome(f"Order from {c['name']} accepted", "order_ok", cid, facts,
                   [Action("create_order", f"Create sales order: {order}", False, {"customer": cid, "order": order})])


# ---- complaints --------------------------------------------------------------------
def complaint_rules(msg, und, match, book: Book, trace: Trace) -> Outcome:
    cid = match.customer_id
    c = book.customer(cid)
    named = und.fields.get("invoices") or []
    inv = book.invoice(named[0]) if named else (book.open_invoices(cid) or [None])[-1]
    no = inv["no"] if inv else "latest invoice"
    issue = ", ".join(f"{l['qty']} {l['unit']} {l['item']}" for l in und.fields.get("order_lines", [])) or "goods"
    ticket = f"T-{msg['id']}-{no[-3:]}"
    facts = {"contact": c["contact"], "invoice": no, "ticket": ticket, "issue": issue}
    trace.local("rules", "dispute rule", f"{no} marked disputed; reminders paused; ticket {ticket} for {issue}.")
    return Outcome(f"Damage complaint on {no}: ticket raised, reminders paused", "complaint_ack", cid, facts,
                   [Action("mark_disputed", f"Mark {no} disputed and pause reminders", False, {"invoice": no}),
                    Action("raise_ticket", f"Ticket {ticket}: inspect {issue} within 24 h", False,
                           {"ticket": ticket, "invoice": no, "issue": issue})])


# ---- promises ----------------------------------------------------------------------
def promise_rules(msg, und, match, book: Book, trace: Trace) -> Outcome:
    cid = match.customer_id
    c = book.customer(cid)
    cfg = book.rules["promises"]
    since = book.as_of - timedelta(days=cfg["lookback_days"])
    broken = [p for p in book.promises if p["customer"] == cid and not p["kept"]
              and since <= parse_date(p["promised_for"]) < book.as_of]
    amount = und.fields.get("amount") or sum(i["amount"] - i["paid"] for i, _ in book.overdue(cid)) or book.outstanding(cid)
    when = und.fields.get("promised_for") or (book.as_of + timedelta(days=7)).isoformat()
    facts = {"contact": c["contact"], "amount": inr(amount), "promised_for": when,
             "broken": len(broken)}
    nice = parse_date(when).strftime("%d %b")
    actions = [Action("record_promise", f"Record promise: ₹{inr(amount)} by {nice}", False,
                      {"customer": cid, "amount": amount, "promised_for": when})]
    if len(broken) >= cfg["escalate_after_broken"]:
        dates = ", ".join(parse_date(p["promised_for"]).strftime("%d %b") for p in broken)
        trace.local("rules", "broken-promise rule", f"Escalate to you: {len(broken)} earlier promises were broken ({dates}).")
        actions.append(Action("escalate", f"Escalate {c['name']} to owner; stop new credit after "
                              f"{nice} if unpaid", False, {"customer": cid}))
        return Outcome(f"{c['name']} promised again after {len(broken)} broken promises: escalated",
                       "promise_firm", cid, facts, actions, flags=[f"{len(broken)} broken promises: {dates}"],
                       internal_note=f"{c['name']} has broken {len(broken)} promises ({dates}). New promise: "
                                     f"₹{inr(amount)} by {nice}. Recommend a call from you and "
                                     f"stopping credit if this one slips.")
    trace.local("rules", "broken-promise rule", f"{len(broken)} broken promises, so a normal follow-up.")
    return Outcome(f"Promise from {c['name']} recorded", "promise_noted", cid, facts, actions)


# ---- entry point -------------------------------------------------------------------
def clarification(msg, match: Match, und: Understanding, book: Book, trace: Trace) -> Outcome:
    staff = book.staff_member(msg["from"])
    options = match.alternatives[:2] if match.decision == "ask" else []
    facts = {"name": staff["name"] if staff else "", "amount": inr(und.fields["amount"]) if und.fields.get("amount") else "",
             "options": options}
    trace.local("rules", "ask-don't-guess", f"Customer unclear ({match.reason}); asking the sender.")
    return Outcome("Customer is ambiguous: asking instead of guessing", "clarify_customer",
                   f"staff:{msg['from']}" if staff else msg["from"], facts,
                   flags=[f"ambiguous: {', '.join(o['name'] for o in options)}"] if options else [])


def apply_rules(msg, und: Understanding, match: Match, perception, book: Book, trace: Trace) -> Outcome:
    if match.decision != "matched":
        return clarification(msg, match, und, book, trace)
    if und.intent == "payment":
        return payment_rules(msg, und, match, perception, book, trace)
    if und.intent == "order":
        return order_rules(msg, und, match, book, trace)
    if und.intent == "complaint":
        return complaint_rules(msg, und, match, book, trace)
    return promise_rules(msg, und, match, book, trace)


# ---- applying approved actions -----------------------------------------------------
def apply_action(action: Action | dict[str, Any], book: Book) -> None:
    a = action if isinstance(action, dict) else action.__dict__
    p = a["params"]
    if a["type"] == "apply_payment":
        for al in p["allocations"]:
            inv = book.invoice(al["invoice"])
            inv["paid"] = round(inv["paid"] + al["applied"] + al.get("tds", 0), 2)
    elif a["type"] == "record_promise":
        book.promises.append({"customer": p["customer"], "made_on": book.as_of.isoformat(),
                              "promised_for": p["promised_for"], "amount": p["amount"], "kept": False,
                              "channel": "whatsapp"})
    elif a["type"] == "mark_disputed":
        if inv := book.invoice(p["invoice"]):
            inv["disputed"] = True
    # record_cheque, record_tds, hold_order, flag_short, raise_ticket, escalate, create_order
    # are recorded in the approvals log; they do not change invoice balances.
