"""The distributor's books: customers, invoices, promises, bank lines. Loaded from data/."""
from __future__ import annotations

import copy
import csv
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from .config import DATA


def parse_date(s: str) -> date:
    return date.fromisoformat(s[:10])


def inr(amount: float) -> str:
    """Format a rupee amount the Indian way: 1,00,000 not 100,000."""
    neg = amount < 0
    amount = abs(round(amount, 2))
    whole = int(amount)
    paise = round((amount - whole) * 100)
    s = str(whole)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups + [tail])
    if paise:
        s += f".{paise:02d}"
    return ("-" if neg else "") + s


@dataclass
class Book:
    firm: str
    as_of: date
    customers: list[dict[str, Any]]
    staff: list[dict[str, Any]]
    invoices: list[dict[str, Any]]
    promises: list[dict[str, Any]]
    bank: list[dict[str, Any]]
    rules: dict[str, Any]

    @classmethod
    def load(cls, root: Path = DATA) -> "Book":
        cust = json.loads((root / "customers.json").read_text(encoding="utf-8"))
        with (root / "bank_statement.csv").open(encoding="utf-8") as f:
            bank = []
            for i, row in enumerate(csv.DictReader(f)):
                bank.append({
                    "line": i + 1, "date": row["date"], "narration": row["narration"], "ref": row["ref"],
                    "debit": float(row["debit"] or 0), "credit": float(row["credit"] or 0),
                })
        return cls(
            firm=cust["firm"],
            as_of=parse_date(cust["as_of"]),
            customers=cust["customers"],
            staff=cust["staff"],
            invoices=json.loads((root / "invoices.json").read_text(encoding="utf-8")),
            promises=json.loads((root / "promises.json").read_text(encoding="utf-8")),
            bank=bank,
            rules=json.loads((root / "rules.json").read_text(encoding="utf-8")),
        )

    def clone(self) -> "Book":
        return copy.deepcopy(self)

    # ---- lookups -----------------------------------------------------------
    def customer(self, cid: str) -> dict[str, Any]:
        return next(c for c in self.customers if c["id"] == cid)

    def by_contact(self, sender: str) -> dict[str, Any] | None:
        s = sender.strip().lower()
        for c in self.customers:
            if c["phone"] == sender or (c.get("email") or "").lower() == s:
                return c
        return None

    def staff_member(self, sender: str) -> dict[str, Any] | None:
        return next((p for p in self.staff if p["phone"] == sender), None)

    def invoice(self, no: str) -> dict[str, Any] | None:
        return next((i for i in self.invoices if i["no"].upper() == no.upper()), None)

    def open_invoices(self, cid: str) -> list[dict[str, Any]]:
        inv = [i for i in self.invoices if i["customer"] == cid and i["amount"] - i["paid"] > 0.5]
        return sorted(inv, key=lambda i: (i["due"], i["no"]))

    def outstanding(self, cid: str) -> float:
        return sum(i["amount"] - i["paid"] for i in self.open_invoices(cid))

    def overdue(self, cid: str) -> list[tuple[dict[str, Any], int]]:
        out = []
        for inv in self.open_invoices(cid):
            days = (self.as_of - parse_date(inv["due"])).days
            if days > 0:
                out.append((inv, days))
        return out

    def bank_line(self, ref: str) -> dict[str, Any] | None:
        return next((b for b in self.bank if b["ref"] == ref), None)
