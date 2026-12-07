# Vasooli (वसूली)

**A receivables agent for Indian distributors, built on SIE.**
Infer-a-Thon · Track 1: Agentic Businesses in India.

A distributor's accountant in Pune spends hours a day working out who paid what. Payments arrive as bank lines like `NEFT-HDFCN5…-SHIVAM KRN BHNDR-HINJWD`. Customers send Hinglish WhatsApp texts, Marathi voice notes, photos of handwritten cheque chits and PDF remittance advices. Meanwhile they keep ordering on credit while old bills are overdue.

Vasooli reads every one of those messages, works out who it is from and what they want, applies the firm's credit rules, and drafts a reply in the customer's own language. **Nothing that moves money goes out until a person approves it.**

## What it does with each message

| Step | What happens | SIE model |
|---|---|---|
| 1. Read | 5 formats: text, voice, photo, PDF, bank CSV | `openai/whisper-large-v3-turbo` (voice), `zai-org/GLM-OCR` (photos), `docling` (PDFs) |
| 2. Understand | Payment made, promise to pay, new order or complaint | Decide: `convaiinnovations/laya-multilingual` (fallback `knowledgator/gliclass-multilang-mini`) |
| 3. Extract | Amount, cheque no., invoice nos., dates, TDS rows, order lines | `urchade/gliner_multi-v2.1` + typed parsers |
| 4. Match | Messy name or bank reference → customer, with a confidence. **Asks instead of guessing** when the top two are close | Reranker: `BAAI/bge-reranker-v2-m3` |
| 5. Rules | Verify against the bank statement, allocate across invoices (named first, then oldest), check TDS u/s 194Q, flag unexplained short payments, hold orders for overdue accounts, escalate repeat promise-breakers, mark disputed bills | deterministic, from `data/rules.json` |
| 6. Reply | Drafted in English, Hinglish, Hindi or Marathi from reviewed templates, so every number comes from the books | — |
| 7. Guard | Every draft is checked: amounts must match the ledger, no threats, no other customer named | `Qwen/Qwen3Guard-Gen-4B` + local policy |
| 8. Approve | Anything touching money, or quoting amounts to a customer, waits for a person | — |
| 9. Measure | Matching accuracy with SIE vs without SIE | see below |

Every step is written to a trace showing which engine handled it. When SIE is not configured or a call fails, the step falls back to a local method and the report says so.

## The 7 demo cases

| # | Input | What the agent does |
|---|---|---|
| M1 | Bank line `SHIVAM KRN BHNDR-HINJWD`, ₹12,750 | Matches Shivam Kirana Bhandar, settles INV-2611-029, drafts a Hindi receipt |
| M2 | Sales rep: *"Sharma ji ne aaj 15000 cash de diye"* | Two Sharmas with ₹15,000 bills: **asks the rep which one** instead of guessing |
| M3 | Hindi order: *"40 पेटी बिस्किट और 20 पेटी नमक भेज दो"* | Balaji's oldest bill is 53 days overdue: order held, polite Hindi reply |
| M4 | Marathi complaint: broken oil boxes on INV-2612-006 | Marks the bill disputed, pauses reminders, raises a ticket, replies in Marathi |
| M5 | PDF remittance: ₹98,400 for 3 invoices, ₹100 TDS | Verifies against the bank, accepts 0.1% TDS u/s 194Q, finds ₹1,500 unexplained short on INV-2611-066 and asks for a debit note |
| M6 | Photo of a handwritten chit: *"New Laxmi Sup. Mkt NSK, Chq 004512, Rs 48,500"* | OCR, matches New Laxmi Supermarket, Nashik, records cheque as pending clearance |
| M7 | Marathi voice note: *"…पुढच्या शुक्रवारी नक्की करतो"* | Records the promise for Fri 11 Dec; Ganesh Traders has broken 2 promises already, so escalates to the owner and sends a firmer reply |

## Does SIE help? Measured

`python3 -m vasooli eval` runs customer matching on [35 labelled references](eval/references.csv): bank narrations, abbreviations, Devanagari names, and 3 genuinely ambiguous ones where the right answer is to ask.

| Method | Top-1 accuracy | Precision when it auto-matches | Wrong auto-matches | Asked a person |
|---|---|---|---|---|
| No SIE: plain fuzzy match (difflib) | 63% | 89% | 2 | 17 |
| No SIE: hand-written abbreviations + fuzzy tokens | 69% | 91% | 2 | 13 |
| **SIE reranker** (`BAAI/bge-reranker-v2-m3`) | run with `SIE_API_KEY` set | | | |

The no-SIE methods fail on Devanagari names they have no alias for (`ॐ साई ट्रेडर्स वाकड`, `श्री गणेश एजन्सीज सातारा`). The rules baseline's abbreviation table was written for this data, so it is an optimistic baseline; the SIE reranker gets no such table.

## Run it

Python 3.9+, no packages to install.

```bash
git clone https://github.com/PriyankTyagii/vasooli && cd vasooli

python3 -m vasooli serve          # opens the inbox app at http://127.0.0.1:8000
python3 -m vasooli run            # or: process the inbox on the command line → out/report.html
python3 -m vasooli approve M1 M5  # approve from the command line (or: approve all)
python3 -m vasooli eval           # matching accuracy with and without SIE
python3 -m unittest discover -s tests -t .
```

Without a key it runs in **offline fallback** mode: every step still works, and the report marks which ones did not use SIE. To use SIE:

```bash
cp .env.example .env   # then put your key from console.superlinked.com in it
python3 -m vasooli run
```

Optional: record a ~20 second Marathi voice note and save it as `data/inbox/voice_ganesh.ogg` (or `.m4a`/`.mp3`/`.wav`). With SIE on, M7 transcribes the real recording instead of using the bundled transcript.

## The app

`python3 -m vasooli serve` opens an inbox for the owner:

- **Left:** every message, with the ones that need your OK first.
- **Middle:** the message as it arrived (WhatsApp bubble, the highlighted bank-statement row, the remittance PDF, the chit photo, the voice note) and the numbered steps Vasooli took, each tagged with the SIE model or local method that ran it.
- **Right:** who it matched and how confidently (bars against the match threshold), what changes in the books invoice by invoice, and the drafted reply. Edit the reply if you like; the guard checks it again before **Approve and send**.

On a phone it behaves like a native app: the inbox is the home screen, tapping a message opens it full screen (the back gesture returns to the list), a bottom tab bar switches views, and Approve / Reject sit in a bar above the home indicator. It follows the system light or dark setting and can be added to the home screen as an app. To open it on your phone over the same Wi-Fi:

```bash
python3 -m vasooli serve --host 0.0.0.0   # prints the address to open on your phone
```

Approving stamps the case (Paid, On hold, Disputed, Escalated) and the "owed to you" total at the top drops. Keys: `A` approve, `R` reject, `J`/`K` move. Other tabs: **With and without SIE** (the accuracy comparison) and **Books** (what each customer owes, before and after your approvals).

## Design choices

- **Ask, don't guess.** A match needs a score above 0.55 *and* a 0.15 lead over the runner-up. Wrongly crediting a payment to the wrong customer is far worse than asking.
- **Templates, not free text, for money.** Replies are reviewed templates in 4 languages filled from the ledger, and the guard rejects any ₹ amount that is not in the books for that case.
- **Approval gate.** Money actions and customer replies quoting amounts wait for a person. Internal questions to staff and complaint acknowledgements go out automatically.
- **Zero dependencies.** The SIE client is ~150 lines of standard-library HTTP, so judges can run it anywhere.

## Layout

```
vasooli/
  sie.py         SIE HTTP client (score, extract, generate)
  perceive.py    step 1: text, voice, photo, PDF, bank line → text
  understand.py  steps 2–3: language, intent (Decide), fields (GLiNER + parsers)
  resolve.py     step 4: customer matching (SIE reranker / rules / naive)
  rules.py       step 5: business rules, proposes actions
  reply.py       steps 6–7: multilingual templates + guard
  agent.py       the pipeline and approval policy
  approvals.py   human-in-the-loop decisions, ledger replay
  report.py      out/report.html (static report)
  server.py      local web app: python3 -m vasooli serve
  web/           the inbox app (HTML, CSS, JS; no build step)
data/            sample books for a Pune FMCG distributor, inbox of 7 messages
eval/            labelled references + comparison script
tests/           unit tests for parsers, matching and rules
```

All names, numbers and contacts in `data/` are made up.

## License

MIT
