"""The agent loop: read -> understand -> match -> rules -> reply -> guard -> approval gate."""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from typing import Any

from .config import INBOX, OUT
from .ledger import Book
from .perceive import perceive
from .reply import draft_reply
from .resolve import resolve
from .rules import apply_rules
from .sie import SIEClient
from .trace import Trace
from .understand import understand


def needs_approval(outcome, draft, book: Book) -> tuple[bool, str]:
    cfg = book.rules["approval"]
    if draft.guard_verdict != "safe":
        return True, "was flagged by the guard"
    if cfg["require_for_money_actions"] and any(a.money for a in outcome.actions):
        return True, "changes money in the books"
    internal = outcome.recipient.startswith("staff:")
    if internal and cfg["internal_staff_messages_auto_send"]:
        return False, "is an internal message to your staff"
    if cfg["require_for_replies_mentioning_amounts"] and draft.mentions_money:
        return True, "quotes amounts to a customer"
    return False, "involves no money"


def process(msg: dict[str, Any], book: Book, sie: SIEClient) -> dict[str, Any]:
    trace = Trace()
    calls_before = len(sie.calls)
    received = datetime.fromisoformat(msg["received_at"])

    perception = perceive(msg, book, sie, trace)
    und = understand(perception.text, msg["format"], received, sie, trace)
    sender = None if msg["format"] == "bank_csv" else msg["from"]
    match = resolve(perception.text, book, sie, trace, sender=sender, mentions=und.name_mentions)
    outcome = apply_rules(msg, und, match, perception, book, trace)

    from_customer = sender is not None and book.by_contact(sender) is not None
    if outcome.recipient.startswith("staff:") or from_customer:
        lang = und.language
    else:
        lang = book.customer(outcome.recipient)["language"]
    draft = draft_reply(outcome, lang, book, sie, trace)

    approve, why = needs_approval(outcome, draft, book)
    status = "awaiting_approval" if approve else "sent"
    trace.local("approval", "approval policy",
                ("Waits for your OK because it " if approve else "Sent without waiting because it ") + why + ".")

    customer = book.customer(match.customer_id) if match.customer_id else None
    return {
        "id": msg["id"], "title": msg["title"], "channel": msg["channel"], "from": msg["from"],
        "format": msg["format"], "received_at": msg["received_at"],
        "input_text": msg.get("text") or perception.text, "attachment": msg.get("attachment"),
        "attachment_text": perception.attachment_text,
        "language": und.language, "intent": und.intent, "intent_confidence": round(und.intent_confidence, 3),
        "fields": und.fields,
        "match": {"decision": match.decision, "method": match.method, "via": match.via,
                  "customer_id": match.customer_id, "customer": customer["name"] if customer else None,
                  "confidence": round(match.confidence, 3), "reason": match.reason, "query": match.query,
                  "alternatives": match.alternatives},
        "outcome": {"headline": outcome.headline, "template": outcome.template, "recipient": outcome.recipient,
                    "actions": [asdict(a) for a in outcome.actions], "flags": outcome.flags,
                    "internal_note": outcome.internal_note, "facts": outcome.facts},
        "reply": asdict(draft),
        "status": status, "approval_reason": why,
        "sie_calls": [asdict(c) for c in sie.calls[calls_before:]],
        "trace": trace.to_list(),
    }


def run_inbox(sie: SIEClient) -> dict[str, Any]:
    book = Book.load()
    messages = json.loads((INBOX / "messages.json").read_text(encoding="utf-8"))
    cases = [process(m, book, sie) for m in messages]
    run = {"generated_at": datetime.now().isoformat(timespec="seconds"), "firm": book.firm,
           "as_of": book.as_of.isoformat(), "mode": "live SIE" if sie.live else "offline fallback",
           "base_url": sie.settings.base_url if sie.live else None, "cases": cases}
    OUT.mkdir(exist_ok=True)
    (OUT / "run.json").write_text(json.dumps(run, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return run
