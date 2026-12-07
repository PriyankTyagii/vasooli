"""Customer-matching accuracy, with and without SIE, on eval/references.csv.

gold = a customer id, or ASK when the reference is genuinely ambiguous and the
right behaviour is to ask a person. Metrics:
  top1            best-ranked customer is the right one (ASK rows excluded)
  auto_precision  of the references the method auto-matched, how many were right
  wrong_auto      auto-matched to the wrong customer: the costly mistake
  asked           how often it asked a person instead

python3 -m vasooli eval            # all methods (SIE when SIE_API_KEY is set)
python3 -m vasooli eval --offline  # naive and rules only
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from vasooli.config import OUT, get_settings
from vasooli.ledger import Book
from vasooli.resolve import clean_query, decide, rank
from vasooli.sie import SIEClient, SIEError

HERE = Path(__file__).resolve().parent
LABELS = {
    "naive": "No SIE: plain fuzzy string match (difflib)",
    "rules": "No SIE: hand-written abbreviations + fuzzy tokens",
    "sie": "SIE reranker",
}


def evaluate(method: str, rows: list[dict[str, str]], book: Book, sie: SIEClient) -> dict:
    top1 = scored = auto = right_auto = wrong_auto = asked = 0
    misses = []
    for row in rows:
        ranked = rank(clean_query(row["reference"]), book, method, sie)
        decision, cid, _ = decide(ranked, book.rules)
        gold = row["gold"]
        if gold != "ASK":
            scored += 1
            top1 += ranked[0][0] == gold
        if decision == "matched":
            auto += 1
            if cid == gold:
                right_auto += 1
            else:
                wrong_auto += 1
                misses.append({"reference": row["reference"], "gold": gold, "got": cid})
        else:
            asked += 1
    return {"label": LABELS[method], "top1": top1 / scored, "auto_precision": right_auto / auto if auto else 0.0,
            "wrong_auto": wrong_auto, "asked": asked, "auto": auto, "wrong_examples": misses}


def main(offline: bool = False) -> dict:
    book = Book.load()
    with (HERE / "references.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    sie = SIEClient(get_settings(offline=offline))
    results = {}
    for method in ("naive", "rules", "sie"):
        if method == "sie" and not sie.live:
            results[method] = {"label": LABELS[method], "skipped": "SIE_API_KEY not set" if not offline else "--offline"}
            continue
        try:
            results[method] = evaluate(method, rows, book, sie)
        except SIEError as exc:
            results[method] = {"label": LABELS[method], "skipped": str(exc)[:200]}
    note = ("The rules baseline uses an abbreviation table written for this dataset, so it is an optimistic "
            "baseline; the SIE reranker gets no such table.")
    out = {"n": len(rows), "methods": results, "note": note,
           "sie_calls": len(sie.calls)}
    OUT.mkdir(exist_ok=True)
    (OUT / "eval.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Customer matching on {len(rows)} labelled references ({sum(r['gold'] == 'ASK' for r in rows)} ambiguous)\n")
    print(f"{'method':52} {'top-1':>6} {'auto-prec':>9} {'wrong':>6} {'asked':>6}")
    for r in results.values():
        if r.get("skipped"):
            print(f"{r['label']:52} skipped ({r['skipped']})")
        else:
            print(f"{r['label']:52} {str(int(r['top1'] * 100 + 0.5)) + '%':>6} {r['auto_precision']:>9.0%} {r['wrong_auto']:>6} {r['asked']:>6}")
    print(f"\n{note}\nSIE calls made: {len(sie.calls)}. Results saved to {OUT / 'eval.json'}")
    return out


if __name__ == "__main__":
    main()
