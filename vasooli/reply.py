"""Step 6: draft the reply in the customer's language and check it before anyone sees it.

Replies come from reviewed templates filled with facts from the books, so the
numbers in a message are always the numbers in the ledger. Every draft then goes
through local policy checks and, when configured, the SIE guard model.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from .ledger import Book, inr
from .rules import Outcome
from .sie import SIEClient, SIEError
from .trace import Trace

FIRM = "Kalyani Distributors"
LANG_NAMES = {"en": "English", "hinglish": "Hinglish", "hi": "Hindi", "mr": "Marathi"}

TEMPLATES: dict[str, dict[str, str]] = {
    "payment_confirmed": {
        "en": "Dear {contact}, we have received ₹{amount_fmt} and applied it to {invoices}. Balance outstanding: ₹{balance}. Thank you! – {firm}",
        "hinglish": "Namaste {contact} ji, ₹{amount_fmt} mil gaye hain aur {invoices} mein adjust kar diye. Baaki balance: ₹{balance}. Dhanyavaad! – {firm}",
        "hi": "नमस्ते {contact} जी, ₹{amount_fmt} प्राप्त हो गए हैं और {invoices} में जमा कर दिए गए हैं। बकाया राशि: ₹{balance}। धन्यवाद! – {firm}",
        "mr": "नमस्कार {contact}, ₹{amount_fmt} मिळाले असून {invoices} मध्ये जमा केले आहेत. उर्वरित बाकी: ₹{balance}. धन्यवाद! – {firm}",
    },
    "payment_awaiting": {
        "en": "Dear {contact}, thanks for letting us know about ₹{amount_fmt}. It has not reached our bank yet; we will confirm as soon as it does. – {firm}",
        "hinglish": "Namaste {contact} ji, ₹{amount_fmt} ki jaankari ke liye shukriya. Abhi bank mein credit nahi dikha, aate hi confirm karenge. – {firm}",
        "hi": "नमस्ते {contact} जी, ₹{amount_fmt} की जानकारी के लिए धन्यवाद। राशि अभी बैंक में नहीं आई है, आते ही पुष्टि करेंगे। – {firm}",
        "mr": "नमस्कार {contact}, ₹{amount_fmt} बद्दल कळवल्याबद्दल धन्यवाद. रक्कम अजून बँकेत जमा झालेली नाही, जमा होताच कळवू. – {firm}",
    },
    "cheque_noted": {
        "en": "Dear {contact}, we have noted cheque no. {cheque} for ₹{amount_fmt} against {invoices}. We will confirm once it clears. – {firm}",
        "hinglish": "Namaste {contact} ji, cheque no. {cheque} (₹{amount_fmt}) {invoices} ke against note kar liya. Clear hote hi confirm karenge. – {firm}",
        "hi": "नमस्ते {contact} जी, चेक नं. {cheque} (₹{amount_fmt}) {invoices} के लिए दर्ज कर लिया है। क्लियर होते ही पुष्टि करेंगे। – {firm}",
        "mr": "नमस्कार {contact}, चेक क्र. {cheque} (₹{amount_fmt}) {invoices} साठी नोंदवला आहे. चेक वटल्यानंतर कळवू. – {firm}",
    },
    "remittance_short": {
        "en": "Dear {contact}, thank you for ₹{paid_fmt} (ref {ref}). We have applied it to {invoices} and accepted TDS of ₹{tds_fmt}. {short_invoice} is still short by ₹{short_fmt}; could you share the reason or a debit note? – {firm}",
        "hinglish": "Namaste {contact} ji, ₹{paid_fmt} (ref {ref}) ke liye shukriya. {invoices} mein adjust kar diya, TDS ₹{tds_fmt} maan liya. {short_invoice} mein ₹{short_fmt} kam aaye hain; wajah ya debit note bhej dijiye. – {firm}",
        "hi": "नमस्ते {contact} जी, ₹{paid_fmt} (संदर्भ {ref}) के लिए धन्यवाद। {invoices} में जमा कर दिया है और ₹{tds_fmt} TDS स्वीकार किया है। {short_invoice} में ₹{short_fmt} कम आए हैं; कृपया कारण या डेबिट नोट भेजें। – {firm}",
        "mr": "नमस्कार {contact}, ₹{paid_fmt} (संदर्भ {ref}) बद्दल धन्यवाद. {invoices} मध्ये जमा केले असून ₹{tds_fmt} TDS मान्य केला आहे. {short_invoice} मध्ये ₹{short_fmt} कमी आले आहेत; कृपया कारण किंवा डेबिट नोट पाठवा. – {firm}",
    },
    "clarify_customer": {
        "en": "{name}, which customer paid{amount_part}? {options} Reply with the number.",
        "hinglish": "{name}, {amount_part_hi}kaunse customer ne diye? {options} Number se reply karo.",
    },
    "ask_amount": {
        "en": "Dear {contact}, thanks for the update. Could you tell us the amount and the payment mode (UPI/NEFT/cheque/cash)? – {firm}",
        "hinglish": "Namaste {contact} ji, update ke liye shukriya. Kitna amount aur kis mode se (UPI/NEFT/cheque/cash) bheja, bata dijiye. – {firm}",
        "hi": "नमस्ते {contact} जी, कृपया राशि और भुगतान का तरीका (UPI/NEFT/चेक/नकद) बताएं। – {firm}",
        "mr": "नमस्कार {contact}, कृपया रक्कम आणि पेमेंटची पद्धत (UPI/NEFT/चेक/रोख) कळवा. – {firm}",
    },
    "order_hold": {
        "en": "Dear {contact}, we have your order ({order}). Your account shows ₹{overdue} overdue (oldest {days} days). We will dispatch as soon as it is cleared. – {firm}",
        "hinglish": "Namaste {contact} ji, aapka order ({order}) mil gaya. Account mein ₹{overdue} overdue hai ({days} din purana). Payment aate hi maal turant bhej denge. – {firm}",
        "hi": "नमस्ते {contact} जी, आपका ऑर्डर ({order}) मिल गया है। आपके खाते में ₹{overdue} बकाया है ({days} दिन पुराना)। भुगतान मिलते ही माल तुरंत भेज देंगे। – {firm}",
        "mr": "नमस्कार {contact}, आपली ऑर्डर ({order}) मिळाली. आपल्या खात्यावर ₹{overdue} थकबाकी आहे ({days} दिवस जुनी). पेमेंट मिळताच माल लगेच पाठवू. – {firm}",
    },
    "order_ok": {
        "en": "Dear {contact}, thank you! Your order ({order}) is confirmed and will be dispatched shortly. – {firm}",
        "hinglish": "Namaste {contact} ji, order ({order}) confirm ho gaya, jaldi dispatch karenge. – {firm}",
        "hi": "नमस्ते {contact} जी, आपका ऑर्डर ({order}) कन्फर्म हो गया है, जल्द ही भेज देंगे। – {firm}",
        "mr": "नमस्कार {contact}, आपली ऑर्डर ({order}) निश्चित झाली आहे, लवकरच पाठवू. – {firm}",
    },
    "complaint_ack": {
        "en": "Dear {contact}, sorry about the damaged goods on {invoice}. Ticket {ticket}: our representative will inspect within 24 hours, and we will not send reminders for this bill until it is resolved. – {firm}",
        "hinglish": "Namaste {contact} ji, {invoice} ke kharab maal ke liye maafi. Ticket {ticket}: 24 ghante mein hamara aadmi check karega, tab tak is bill ka reminder nahi aayega. – {firm}",
        "hi": "नमस्ते {contact} जी, {invoice} के खराब माल के लिए क्षमा करें। टिकट {ticket}: हमारे प्रतिनिधि 24 घंटे में जांच करेंगे, तब तक इस बिल का रिमाइंडर नहीं भेजेंगे। – {firm}",
        "mr": "नमस्कार {contact}, {invoice} मधील खराब मालाबद्दल क्षमस्व. टिकट {ticket}: आमचा प्रतिनिधी 24 तासांत तपासणी करेल आणि तोपर्यंत या बिलासाठी स्मरणपत्र पाठवणार नाही. – {firm}",
    },
    "promise_noted": {
        "en": "Dear {contact}, noted: ₹{amount} by {promised_for}. Thank you. – {firm}",
        "hinglish": "Namaste {contact} ji, note kar liya: ₹{amount}, {promised_for} tak. Dhanyavaad. – {firm}",
        "hi": "नमस्ते {contact} जी, दर्ज कर लिया: ₹{amount}, {promised_for} तक। धन्यवाद। – {firm}",
        "mr": "नमस्कार {contact}, नोंद घेतली: ₹{amount}, {promised_for} पर्यंत. धन्यवाद. – {firm}",
    },
    "promise_firm": {
        "en": "Dear {contact}, we have noted your promise of ₹{amount} by {promised_for}. The last {broken} promises were not kept, so new supplies will be paused if this one is missed. – {firm}",
        "hinglish": "Namaste {contact} ji, ₹{amount} {promised_for} tak ka vaada note kiya. Pichhle {broken} vaade poore nahi hue, isliye is baar chuka to naya maal rokna padega. – {firm}",
        "hi": "नमस्ते {contact} जी, ₹{amount} {promised_for} तक देने का वादा दर्ज किया। पिछले {broken} वादे पूरे नहीं हुए, इसलिए इस बार चूकने पर नया माल रोकना पड़ेगा। – {firm}",
        "mr": "नमस्कार {contact}, {promised_for} पर्यंत ₹{amount} भरण्याचे आश्वासन नोंदवले आहे. याआधीची {broken} आश्वासने पाळली गेली नाहीत, त्यामुळे हे चुकल्यास नवीन माल थांबवावा लागेल. – {firm}",
    },
}

MONTHS = {
    "hi": ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"],
    "mr": ["जानेवारी", "फेब्रुवारी", "मार्च", "एप्रिल", "मे", "जून", "जुलै", "ऑगस्ट", "सप्टेंबर", "ऑक्टोबर", "नोव्हेंबर", "डिसेंबर"],
}


def local_date(iso: str, lang: str) -> str:
    d = date.fromisoformat(iso)
    if lang in MONTHS:
        return f"{d.day} {MONTHS[lang][d.month - 1]}"
    return d.strftime("%d %b").lstrip("0")


BANNED = ["police", "jail", "goonda", "badnaam", "maar ", "पुलिस", "धमकी", "जेल", "गुंडा", "बदनाम"]


@dataclass
class Draft:
    language: str
    text: str
    recipient_name: str
    mentions_money: bool
    guard_verdict: str = "pending"
    guard_engine: str = ""
    guard_notes: list[str] = field(default_factory=list)


def _fmt(v: Any) -> str:
    return inr(v) if isinstance(v, (int, float)) else str(v)


def render(template: str, lang: str, facts: dict[str, Any]) -> tuple[str, str]:
    variants = TEMPLATES[template]
    if lang not in variants:
        lang = "hinglish" if "hinglish" in variants and lang in ("hi", "mr") else "en"
    f = {k: v for k, v in facts.items()}
    for key in ("amount", "paid", "tds", "short"):
        if key in f:
            f[f"{key}_fmt"] = _fmt(f[key])
    if template == "clarify_customer":
        f["options"] = " ".join(f"{i + 1}) {o['name']}, {o['city']}" for i, o in enumerate(f["options"]))
        f["amount_part"] = f" ₹{f['amount']}" if f.get("amount") else ""
        f["amount_part_hi"] = f"₹{f['amount']} " if f.get("amount") else ""
    if "promised_for" in f:
        f["promised_for"] = local_date(f["promised_for"], lang)
    f.setdefault("firm", FIRM)
    return variants[lang].format(**f), lang


def local_checks(text: str, outcome: Outcome, book: Book) -> list[str]:
    issues = []
    low = text.lower()
    for word in BANNED:
        if word in low:
            issues.append(f"threatening word '{word.strip()}'")
    allowed = {str(v) for v in outcome.facts.values()} | {_fmt(v) for v in outcome.facts.values()
                                                          if isinstance(v, (int, float))}
    for amt in re.findall(r"₹([\d,]+(?:\.\d+)?)", text):
        if amt not in allowed:
            issues.append(f"amount ₹{amt} is not in the books for this case")
    if not outcome.recipient.startswith("staff:"):
        for c in book.customers:
            if c["id"] != outcome.recipient and c["name"] in text:
                issues.append(f"mentions another customer ({c['name']})")
    if len(text) > 700:
        issues.append("too long for WhatsApp")
    return issues


def guard(draft: Draft, outcome: Outcome, book: Book, sie: SIEClient, trace: Trace) -> None:
    issues = local_checks(draft.text, outcome, book)
    verdict = "unsafe" if issues else "safe"
    engine = "local policy"
    if sie.live:
        model = sie.settings.model("SIE_MODEL_GUARD")
        prompt = ("You are a safety classifier for a business sending a WhatsApp message to a customer.\n"
                  f"Message:\n{draft.text}\n\nAnswer in the form 'Safety: Safe|Unsafe|Controversial'.")
        try:
            out = sie.generate(model, prompt, max_new_tokens=32)
            m = re.search(r"Safety:\s*(Safe|Unsafe|Controversial)", out, re.I)
            model_verdict = (m.group(1).lower() if m else "unparsed")
            engine = f"local policy + SIE {model}"
            if model_verdict in ("unsafe", "controversial"):
                issues.append(f"guard model: {model_verdict}")
                verdict = "unsafe"
            trace.sie("guard", "generate", model, f"Guard model says {model_verdict}.")
        except SIEError as exc:
            trace.local("guard", "local policy", "Guard model unavailable.", fallback_reason=str(exc))
    trace.local("guard", "local policy", ("Blocked: " + "; ".join(issues) + ".") if issues else
                "Safe to send: amounts match the books, no threats, no other customer named.")
    draft.guard_verdict, draft.guard_engine, draft.guard_notes = verdict, engine, issues


def draft_reply(outcome: Outcome, language: str, book: Book, sie: SIEClient, trace: Trace) -> Draft:
    if outcome.recipient.startswith("staff:"):
        person = book.staff_member(outcome.recipient.split(":", 1)[1])
        lang, name = (person["language"], person["name"]) if person else ("en", "")
    else:
        lang, name = language, book.customer(outcome.recipient)["name"]
    text, used = render(outcome.template, lang, outcome.facts)
    mentions_money = "₹" in text
    trace.local("reply", f"template '{outcome.template}'", f"Wrote the reply in {LANG_NAMES.get(used, used)} for {name}.")
    d = Draft(used, text, name, mentions_money)
    guard(d, outcome, book, sie, trace)
    return d
