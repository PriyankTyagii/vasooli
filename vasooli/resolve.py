"""Step 4: match a messy name or bank reference to the right customer, with a confidence.

Three interchangeable methods, so the eval can compare them on the same inputs:
  sie    SIE cross-encoder reranker (multilingual; reads Devanagari and abbreviations)
  rules  hand-written abbreviation table + weighted fuzzy token match (offline fallback)
  naive  plain difflib string similarity (the "no SIE" baseline)

The agent auto-matches only when the top score clears a floor AND beats the
runner-up by a margin; otherwise it asks a person.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from .ledger import Book
from .sie import SIEClient, SIEError
from .trace import Trace

# Noise that appears in Indian bank narrations and chat, removed before any method sees the text.
NOISE_RE = re.compile(
    r"\b(?:neft|imps|rtgs|upi|ach|clg|chq|cr|dr|ref|utr|remit|pymt|payment|part|txn|nov|oct|dec|"
    r"[a-z]{4}0[a-z0-9]{6}|[a-z]{4}n\d{8,}|hdfc|sbin|icic|ybl|okaxis|paytm)\b", re.I)
VPA_RE = re.compile(r"\S+@\S+")
DIGITS_RE = re.compile(r"[\d०-९]+")

ABBREV = {
    "sup": "super", "spr": "super", "mkt": "market", "mrkt": "market", "supermarket": "super market",
    "nsk": "nashik", "krn": "kirana", "kirna": "kirana", "bhndr": "bhandar", "bhdr": "bhandar",
    "str": "stores", "strs": "stores", "store": "stores", "trdrs": "traders", "trad": "traders",
    "trd": "traders", "trdr": "traders", "bros": "brothers", "bro": "brothers", "gen": "general",
    "genl": "general", "med": "medical", "ent": "enterprises", "entp": "enterprises",
    "dist": "distributors", "distr": "distributors", "agcy": "agencies", "agency": "agencies",
    "shri": "shree", "sri": "shree", "wkd": "wakad", "hinjwd": "hinjewadi", "hdpsr": "hadapsar",
    "&": "and",
}
GENERIC = {
    "stores", "traders", "general", "brothers", "kirana", "super", "market", "distributors", "agencies",
    "provision", "bhandar", "medical", "enterprises", "wholesale", "shree", "new", "and",
    "ट्रेडर्स", "श्री", "किराणा", "किराना", "स्टोअर्स", "स्टोर्स", "एजन्सीज", "एंटरप्राइजेस", "ब्रदर्स",
    "डिस्ट्रिब्युटर्स", "भांडार", "प्रोव्हिजन",
}
STOP = {"ji", "ne", "aaj", "de", "diye", "dena", "please", "wala", "mila", "no", "rs", "dt", "agst", "bill"}


@dataclass
class Match:
    method: str
    query: str
    ranked: list[tuple[str, float]]           # (customer id, score) best first
    decision: str                             # matched | ask | none
    customer_id: str | None
    confidence: float
    reason: str
    via: str = "name"                         # name | registered contact
    alternatives: list[dict[str, Any]] = field(default_factory=list)


def clean_query(text: str) -> str:
    t = re.sub(r"[-/_|]", " ", text)
    t = VPA_RE.sub(" ", t)
    t = NOISE_RE.sub(" ", t)
    t = DIGITS_RE.sub(" ", t)
    t = re.sub(r"[^\wऀ-ॿ&\s]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def tokens(text: str, expand: bool = True) -> list[str]:
    out: list[str] = []
    for raw in re.findall(r"[\wऀ-ॿ&]+", text.lower()):
        word = ABBREV.get(raw, raw) if expand else raw
        out.extend(word.split())
    return [w for w in out if w not in STOP]


def customer_texts(c: dict[str, Any]) -> list[str]:
    return [c["name"], *c.get("aliases", [])]


# ---- methods ---------------------------------------------------------------------
def score_naive(query: str, book: Book) -> list[tuple[str, float]]:
    q = " ".join(tokens(query, expand=False))
    out = []
    for c in book.customers:
        best = max(SequenceMatcher(None, q, n.lower()).ratio() for n in customer_texts(c))
        out.append((c["id"], best))
    return sorted(out, key=lambda x: -x[1])


def _tok_match(t: str, qtoks: list[str]) -> bool:
    for q in qtoks:
        if q == t or (len(q) >= 3 and t.startswith(q)) or SequenceMatcher(None, q, t).ratio() >= 0.8:
            return True
    return False


def score_rules(query: str, book: Book) -> list[tuple[str, float]]:
    qtoks = tokens(query)
    out = []
    for c in book.customers:
        best = 0.0
        for name in customer_texts(c):
            ntoks = tokens(name)
            weights = {t: (0.5 if t in GENERIC else 1.0) for t in ntoks}
            matched = [t for t in ntoks if _tok_match(t, qtoks)]
            s = sum(weights[t] for t in matched) / sum(weights.values())
            if not any(t not in GENERIC for t in matched):
                s *= 0.5
            best = max(best, s)
        city = [t for t in tokens(c["city"]) if t != "pune"]
        if best > 0 and any(_tok_match(t, qtoks) for t in city):
            best = min(1.0, best + 0.15)
        out.append((c["id"], round(best, 4)))
    return sorted(out, key=lambda x: -x[1])


def score_sie(query: str, book: Book, sie: SIEClient) -> list[tuple[str, float]]:
    model = sie.settings.model("SIE_MODEL_RERANK")
    items = [(c["id"], f"{c['name']}, {c['city']}" +
              (f" (also: {', '.join(c['aliases'])})" if c.get("aliases") else ""))
             for c in book.customers]
    scores = sie.score(model, query, items)
    vals = [float(s["score"]) for s in scores]
    squash = any(v < 0 or v > 1 for v in vals)          # raw logits -> probabilities
    out = [(s["item_id"], 1 / (1 + math.exp(-float(s["score"]))) if squash else float(s["score"]))
           for s in scores]
    return sorted(out, key=lambda x: -x[1])


METHODS = {"naive": score_naive, "rules": score_rules}


def decide(ranked: list[tuple[str, float]], rules: dict[str, Any]) -> tuple[str, str | None, str]:
    floor = rules["matching"]["auto_match_min_score"]
    margin = rules["matching"]["auto_match_min_margin"]
    top_id, top = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0.0
    if top < 0.2:
        return "none", None, f"no customer scores above 0.20 (best {top:.2f})"
    if top < floor:
        return "ask", None, f"best score {top:.2f} is below the {floor:.2f} floor"
    if top - second < margin:
        return "ask", None, f"top two are too close ({top:.2f} vs {second:.2f})"
    return "matched", top_id, f"score {top:.2f}, {top - second:.2f} ahead of the next"


def rank(query: str, book: Book, method: str, sie: SIEClient | None = None) -> list[tuple[str, float]]:
    if method == "sie":
        assert sie is not None
        return score_sie(query, book, sie)
    return METHODS[method](query, book)


def resolve(text: str, book: Book, sie: SIEClient, trace: Trace, *, sender: str | None = None,
            mentions: list[str] | None = None) -> Match:
    if sender and (c := book.by_contact(sender)):
        trace.local("match", "registered contact", f"Known sender: {sender} belongs to {c['name']}.")
        return Match("contact", sender, [(c["id"], 1.0)], "matched", c["id"], 1.0,
                     "sender's phone/email is registered to this customer", via="registered contact")

    query = clean_query(" ".join(mentions) if mentions else text)
    ranked: list[tuple[str, float]] | None = None
    method = "rules"
    reason = "SIE not configured"
    if sie.live:
        try:
            ranked = score_sie(query, book, sie)
            method = "sie"
        except SIEError as exc:
            reason = str(exc)
    if ranked is None:
        ranked = score_rules(query, book)
    decision, cid, why = decide(ranked, book.rules)
    conf = ranked[0][1]
    alts = [{"id": i, "name": book.customer(i)["name"], "city": book.customer(i)["city"], "score": round(s, 3)}
            for i, s in ranked[:3]]
    summary = (f"This is {book.customer(cid)['name']}: {why}." if cid
               else f"Not sure who this is: {why}.")
    if method == "sie":
        trace.sie("match", "score", sie.settings.model("SIE_MODEL_RERANK"), summary, query=query, top3=alts)
    else:
        trace.local("match", "abbreviations + fuzzy tokens", summary, fallback_reason=reason,
                    query=query, top3=alts)
    return Match(method, query, ranked, decision, cid, conf, why, alternatives=alts)
