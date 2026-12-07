"""Steps 2 and 3: what language is it, what does the sender want, and which typed fields does it carry.

Intent uses an SIE Decide model (falls back to an SIE zero-shot classifier, then to
keyword rules). Fields combine SIE entity extraction with deterministic parsers, so
an amount is always a number and a date is always a date.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from .sie import SIEClient, SIEError
from .trace import Trace

INTENTS = {
    "payment": "the sender says money has already been paid or sent (cash, cheque, UPI, NEFT, remittance)",
    "promise": "the sender promises to pay later, on a future day",
    "order": "the sender wants new goods delivered",
    "complaint": "the sender reports damaged, missing or wrong goods, or disputes a bill",
}

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
DEV_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

MARATHI_MARKERS = ("आहे", "आले", "करतो", "करा", "मी ", "बोलतोय", "च्या", "मधून", "पुढच्या", "नक्की",
                   "नमस्कार", "पाठवा", "केले", "झाले", "महिन्याचं")
HINDI_MARKERS = ("है", "हैं", "दो", "चाहिए", "और", "भाई", "दिए", "करेंगे", "का ", "की ", "में")
HINGLISH_MARKERS = ("ji", "hai", "diye", "de diye", "bhej", "kar", "aaj", "kal", "wala", "mila",
                    "paisa", "dena", "karo", "nahi", "haan")

KEYWORDS = {
    "payment": ["paid", "payment done", "diye", "de diye", "bhej diya", "transferred", "chq", "cheque",
                "remittance", "neft", "utr", "upi/cr", "दिए", "जमा", "भरले", "मिळाले", "mila"],
    "promise": ["will pay", "next week", "kal tak de", "de denge", "karenge", "पुढच्या", "नक्की", "करतो",
                "करेंगे", "दे देंगे", "शुक्रवारी", "सोमवारी", "friday", "monday"],
    "order": ["bhej do", "भेज दो", "पाठवा", "पेटी", "order", "chahiye", "चाहिए", "cartons", "supply"],
    "complaint": ["damaged", "broken", "leak", "toota", "kharab", "फुटलेले", "खराब", "टूटा", "कमी करा",
                  "short supply", "wrong item", "complaint"],
}

WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6,
    "सोमवार": 0, "मंगळवार": 1, "मंगलवार": 1, "बुधवार": 2, "गुरुवार": 3, "शुक्रवार": 4, "शनिवार": 5,
    "रविवार": 6, "somvar": 0, "mangalvar": 1, "budhvar": 2, "guruvar": 3, "shukravar": 4,
    "shanivar": 5, "ravivar": 6,
}

INTENT_WORDS = {"payment": "to report a payment", "promise": "to promise a payment",
                "order": "to place an order", "complaint": "to complain"}
LANG_WORDS = {"en": "English", "hinglish": "Hinglish", "hi": "Hindi", "mr": "Marathi"}


def describe_fields(f: dict[str, Any]) -> str:
    bits = []
    if "amount" in f:
        bits.append(f"₹{f['amount']:,.0f}")
    if "mode" in f:
        bits.append(f"by {f['mode']}")
    if "cheque_no" in f:
        bits.append(f"cheque {f['cheque_no']}")
    if "remittance_rows" in f:
        bits.append(f"{len(f['remittance_rows'])} invoice lines")
    elif "invoices" in f:
        bits.append("invoice " + ", ".join(f["invoices"]))
    if "tds_total" in f:
        bits.append(f"TDS ₹{f['tds_total']:,.0f} u/s {f.get('tds_section', '?')}")
    if "date" in f:
        bits.append(f"dated {f['date']}")
    if "promised_for" in f:
        bits.append(f"promised for {f['promised_for']}")
    if "order_lines" in f:
        bits.append(", ".join(f"{l['qty']} {l['unit']} {l['item'] or ''}".strip() for l in f["order_lines"]))
    return ("Found " + ", ".join(bits) + ".") if bits else "No amounts or numbers in the message."


ENTITY_LABELS = ["customer or shop name", "amount of money", "cheque number", "invoice number", "date"]


@dataclass
class Understanding:
    language: str
    intent: str
    intent_confidence: float
    fields: dict[str, Any] = field(default_factory=dict)
    name_mentions: list[str] = field(default_factory=list)


# ---- language ---------------------------------------------------------------
def detect_language(text: str) -> str:
    """en | hinglish | hi | mr. Script first, then marker words."""
    if DEVANAGARI.search(text):
        mr = sum(text.count(m) for m in MARATHI_MARKERS)
        hi = sum(text.count(m) for m in HINDI_MARKERS)
        return "mr" if mr >= hi else "hi"
    words = re.findall(r"[a-z]+", text.lower())
    hits = sum(1 for w in words if w in HINGLISH_MARKERS) + text.lower().count("de diye")
    return "hinglish" if hits >= 2 else "en"


# ---- intent -----------------------------------------------------------------
def keyword_intent(text: str) -> tuple[str, float]:
    low = text.lower()
    scores = {k: sum(1 for w in words if w in low) for k, words in KEYWORDS.items()}
    # A future-tense promise usually also mentions "payment"; promise wins on a tie or better.
    best = max(scores, key=lambda k: (scores[k], k == "promise", k == "complaint"))
    total = sum(scores.values())
    return (best, scores[best] / total) if total else ("payment", 0.0)


def classify_intent(text: str, fmt: str, sie: SIEClient, trace: Trace) -> tuple[str, float]:
    if fmt == "bank_csv":
        trace.local("understand", "format rule", "A bank credit line is always a payment.")
        return "payment", 1.0
    reason = "SIE not configured"
    if sie.live:
        model = sie.settings.model("SIE_MODEL_DECIDE")
        schema = {"intent": {"type": "choice",
                             "instructions": "What does the sender of this business message want?",
                             "criteria": INTENTS}}
        try:
            res = sie.extract(model, {"text": text}, output_schema=schema)
            ans = res["data"]["intent"]
            trace.sie("understand", "extract", model, f"Sender wants: {INTENT_WORDS.get(ans['choice'], ans['choice'])}.",
                      probabilities=ans.get("probabilities"))
            return ans["choice"], float(ans.get("confidence") or max((ans.get("probabilities") or {0: 1}).values()))
        except (SIEError, KeyError, TypeError) as exc:
            reason = f"Decide failed: {exc}"
        model = sie.settings.model("SIE_MODEL_CLASSIFY")
        try:
            res = sie.extract(model, {"text": text}, labels=list(INTENTS))
            top = max(res["classifications"], key=lambda c: c["score"])
            trace.sie("understand", "extract", model, f"Sender wants: {INTENT_WORDS.get(top['label'], top['label'])}.",
                      fallback_reason=reason)
            return top["label"], float(top["score"])
        except (SIEError, KeyError, ValueError) as exc:
            reason += f"; classifier failed: {exc}"
    intent, conf = keyword_intent(text)
    trace.local("understand", "keyword rules", f"Sender wants: {INTENT_WORDS[intent]}.", fallback_reason=reason)
    return intent, conf


# ---- fields -----------------------------------------------------------------
AMOUNT_RE = re.compile(r"(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d{1,2})?)|(?<![\w-])(\d{1,3}(?:,\d{2,3})+(?:\.\d{2})?|\d{3,7}(?:\.\d{2})?)(?:\s*/-)?(?![\w-])", re.I)
CHEQUE_RE = re.compile(r"(?:chq|cheque|check|चेक)\.?\s*(?:no\.?|number|क्र\.?|#)?\s*(\d{6})", re.I)
INVOICE_RE = re.compile(r"\bINV-\d{4}-\d{3}\b", re.I)
DATE_RE = re.compile(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b")
QTY_RE = re.compile(r"(\d+)\s*(पेटी|बॉक्स|box(?:es)?|cartons?|peti|bags?)\s*([^\s\d,.।]+)?", re.I)
REMIT_ROW_RE = re.compile(r"(INV-\d{4}-\d{3})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})")
TDS_SECTION_RE = re.compile(r"\b(194[A-Z])\b")
UTR_RE = re.compile(r"\bUTR[:\s]+([A-Z0-9]{10,22})", re.I)


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def next_weekday(after: date, weekday: int) -> date:
    days = (weekday - after.weekday()) % 7 or 7
    return after + timedelta(days=days)


def extract_fields(text: str, received: datetime) -> dict[str, Any]:
    t = text.translate(DEV_DIGITS)
    f: dict[str, Any] = {}
    invoices = [m.upper() for m in INVOICE_RE.findall(t)]
    if invoices:
        f["invoices"] = list(dict.fromkeys(invoices))
    if m := CHEQUE_RE.search(t):
        f["cheque_no"] = m.group(1)
    rows = REMIT_ROW_RE.findall(t)
    if rows:
        f["remittance_rows"] = [{"invoice": r[0], "invoice_amount": _num(r[1]), "tds": _num(r[2]),
                                 "paid": _num(r[3])} for r in rows]
        f["amount"] = round(sum(r["paid"] for r in f["remittance_rows"]), 2)
        f["tds_total"] = round(sum(r["tds"] for r in f["remittance_rows"]), 2)
        if m := TDS_SECTION_RE.search(t):
            f["tds_section"] = m.group(1)
    if m := UTR_RE.search(t):
        f["utr"] = m.group(1)
    if "amount" not in f:
        # Blank out things that look like numbers but are not money.
        scrub = INVOICE_RE.sub(" ", t)
        scrub = CHEQUE_RE.sub(" ", scrub)
        scrub = DATE_RE.sub(" ", scrub)
        scrub = QTY_RE.sub(" ", scrub)
        scrub = re.sub(r"\b[A-Z]{4}N?\d{8,}\b|\b\d{9,}\b", " ", scrub)
        amounts = []
        for m in AMOUNT_RE.finditer(scrub):
            val = _num(m.group(1) or m.group(2))
            if val >= 100:
                amounts.append(val)
        if amounts:
            f["amount"] = max(amounts)
    for m in DATE_RE.finditer(t):
        d, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
        year = int(y) + (2000 if y and len(y) == 2 else 0) if y else received.year
        try:
            f["date"] = date(year, mo, d).isoformat()
            break
        except ValueError:
            continue
    low = t.lower()
    for word, wd in WEEKDAYS.items():
        if word in low:
            f["promised_for"] = next_weekday(received.date(), wd).isoformat()
            break
    lines = [{"qty": int(q), "unit": u, "item": i} for q, u, i in QTY_RE.findall(t)]
    if lines:
        f["order_lines"] = lines
    if "cash" in low or "नकद" in t or "रोख" in t:
        f["mode"] = "cash"
    elif "cheque_no" in f:
        f["mode"] = "cheque"
    elif "neft" in low or "utr" in low:
        f["mode"] = "NEFT"
    elif "upi" in low:
        f["mode"] = "UPI"
    return f


def understand(text: str, fmt: str, received: datetime, sie: SIEClient, trace: Trace) -> Understanding:
    lang = detect_language(text)
    if fmt != "bank_csv":
        trace.local("understand", "script + marker words", f"Written in {LANG_WORDS[lang]}.")
    intent, conf = classify_intent(text, fmt, sie, trace)
    fields = extract_fields(text, received)
    mentions: list[str] = []
    if sie.live and fmt != "bank_csv":
        model = sie.settings.model("SIE_MODEL_EXTRACT")
        try:
            res = sie.extract(model, {"text": text}, labels=ENTITY_LABELS)
            ents = res.get("entities", [])
            mentions = [e["text"] for e in ents if e["label"] == ENTITY_LABELS[0] and e["score"] >= 0.4]
            trace.sie("extract", "extract", model, f"Found {len(ents)} names, amounts and numbers.",
                      entities=[{k: e[k] for k in ("text", "label", "score")} for e in ents])
        except SIEError as exc:
            trace.local("extract", "regex parsers", "Entity model unavailable.", fallback_reason=str(exc))
    trace.local("extract", "typed parsers", describe_fields(fields), fields=fields)
    return Understanding(lang, intent, conf, fields, mentions)
