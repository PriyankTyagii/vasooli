import unittest
from datetime import datetime

from vasooli.ledger import Book, inr
from vasooli.resolve import Match, clean_query, decide, score_rules
from vasooli.rules import allocate, apply_rules
from vasooli.trace import Trace
from vasooli.understand import Understanding, detect_language, extract_fields, keyword_intent


def matched(cid):
    return Match("test", "", [(cid, 1.0)], "matched", cid, 1.0, "test")


class FormatTests(unittest.TestCase):
    def test_indian_grouping(self):
        self.assertEqual(inr(100000), "1,00,000")
        self.assertEqual(inr(98400), "98,400")
        self.assertEqual(inr(1500.5), "1,500.50")


class UnderstandTests(unittest.TestCase):
    def test_language(self):
        self.assertEqual(detect_language("Sharma ji ne aaj 15000 cash de diye"), "hinglish")
        self.assertEqual(detect_language("भाई साहब, 40 पेटी बिस्किट भेज दो, कल तक चाहिए"), "hi")
        self.assertEqual(detect_language("मी गणेश ट्रेडर्स पुण्याहून बोलतोय"), "mr")
        self.assertEqual(detect_language("Please find attached the remittance advice"), "en")

    def test_promise_beats_payment_word(self):
        intent, _ = keyword_intent("मागच्या महिन्याचं बाकी पेमेंट पुढच्या शुक्रवारी नक्की करतो")
        self.assertEqual(intent, "promise")

    def test_fields(self):
        f = extract_fields("Chq No. 004512 (SBI) Rs. 48,500/- dt. 6/12", datetime(2026, 12, 7))
        self.assertEqual(f["cheque_no"], "004512")
        self.assertEqual(f["amount"], 48500)
        self.assertEqual(f["date"], "2026-12-06")
        f = extract_fields("पुढच्या शुक्रवारी नक्की करतो", datetime(2026, 12, 7))
        self.assertEqual(f["promised_for"], "2026-12-11")


class ResolveTests(unittest.TestCase):
    def setUp(self):
        self.book = Book.load()

    def top(self, text):
        ranked = score_rules(clean_query(text), self.book)
        return decide(ranked, self.book.rules)

    def test_messy_bank_reference(self):
        self.assertEqual(self.top("NEFT-HDFCN52026120412345-SHIVAM KRN BHNDR-HINJWD")[:2], ("matched", "C012"))

    def test_two_sharmas_asks(self):
        self.assertEqual(self.top("Sharma ji ne aaj 15000 cash de diye")[0], "ask")

    def test_abbreviated_chit(self):
        self.assertEqual(self.top("New Laxmi Sup. Mkt NSK")[:2], ("matched", "C003"))


class RulesTests(unittest.TestCase):
    def setUp(self):
        self.book = Book.load()

    def run_rules(self, cid, intent, text, fmt="text", extra=None, received="2026-12-07T10:00:00"):
        msg = {"id": "T", "from": "x", "received_at": received, "format": fmt}
        und = Understanding("en", intent, 1.0, extract_fields(text, datetime.fromisoformat(received)))
        perception = type("P", (), {"extra": extra or {}})()
        return apply_rules(msg, und, matched(cid), perception, self.book, Trace())

    def test_oldest_first_allocation(self):
        allocs, left = allocate(self.book, "C008", 50000)
        self.assertEqual([a["invoice"] for a in allocs], ["INV-2610-140", "INV-2611-019"])
        self.assertEqual(allocs[1]["status"], "partial")
        self.assertEqual(left, 0)

    def test_order_held_for_overdue(self):
        out = self.run_rules("C009", "order", "40 पेटी बिस्किट भेज दो")
        self.assertEqual(out.template, "order_hold")
        self.assertEqual(out.facts["days"], 53)

    def test_order_ok_within_terms(self):
        out = self.run_rules("C007", "order", "10 boxes oil")
        self.assertEqual(out.template, "order_ok")

    def test_remittance_tds_and_short(self):
        text = ("UTR: SBINN52026120599812 Date: 05-12-2026 TDS 194Q\n"
                "INV-2610-140     45,000.00       45.00      44,955.00\n"
                "INV-2611-019     35,000.00       35.00      34,965.00\n"
                "INV-2611-066     20,000.00       20.00      18,480.00")
        out = self.run_rules("C008", "payment", text, received="2026-12-05T16:20:00")
        self.assertEqual(out.template, "remittance_short")
        self.assertEqual(out.facts["short"], 1500)
        self.assertEqual(out.facts["tds"], 100)
        self.assertEqual(out.facts["short_invoice"], "INV-2611-066")
        self.assertIn("bank_ref", out.facts)

    def test_broken_promises_escalate(self):
        out = self.run_rules("C005", "promise", "पुढच्या शुक्रवारी नक्की करतो")
        self.assertEqual(out.template, "promise_firm")
        self.assertEqual(out.facts["broken"], 2)
        self.assertTrue(any(a.type == "escalate" for a in out.actions))

    def test_cheque_pending(self):
        out = self.run_rules("C003", "payment", "Chq No. 004512 Rs. 48,500/-")
        self.assertEqual(out.template, "cheque_noted")
        self.assertEqual(out.actions[0].params["allocations"][0]["invoice"], "INV-2610-112")

    def test_unverified_upi_waits(self):
        out = self.run_rules("C001", "payment", "paid 15000 by UPI")
        self.assertEqual(out.template, "payment_awaiting")


if __name__ == "__main__":
    unittest.main()
