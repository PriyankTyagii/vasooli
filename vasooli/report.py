"""Render out/run.json as a single self-contained HTML page for the demo."""
from __future__ import annotations

import base64
import json
from html import escape
from pathlib import Path
from typing import Any

from .approvals import ledger_after
from .config import INBOX, OUT
from .ledger import Book, inr

FORMAT_LABEL = {"text": "WhatsApp text", "voice": "Voice note", "image": "Photo", "pdf": "PDF advice",
                "bank_csv": "Bank line"}
LANG_LABEL = {"en": "English", "hinglish": "Hinglish", "hi": "Hindi", "mr": "Marathi"}
STATUS = {"sent": ("Auto-sent", "ok"), "awaiting_approval": ("Waiting for approval", "wait"),
          "approved": ("Approved & sent", "ok"), "rejected": ("Rejected", "bad")}

CSS = """
:root{--ink:#1d1b16;--muted:#6b665c;--paper:#f7f3ea;--card:#fffdf8;--line:#e4ddcc;--red:#b3261e;
--green:#1e7a46;--amber:#a15c00;--blue:#1f4e8c;--chip:#efe8d8}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);
font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans","Noto Sans Devanagari",sans-serif}
main{max-width:1180px;margin:0 auto;padding:40px 24px 80px}
header{display:flex;justify-content:space-between;align-items:flex-end;gap:24px;border-bottom:3px double var(--ink);padding-bottom:18px}
h1{font:700 44px/1 Georgia,"Times New Roman",serif;margin:0;letter-spacing:-.5px}
h1 span{color:var(--red)}.sub{color:var(--muted);margin-top:6px}
.mode{font-size:13px;padding:6px 12px;border-radius:999px;border:1px solid var(--line);background:var(--card);white-space:nowrap}
.mode.live{border-color:var(--green);color:var(--green)}.mode.off{border-color:var(--amber);color:var(--amber)}
.kpis{display:grid;grid-template-columns:repeat(6,1fr);gap:12px;margin:24px 0}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px}
.kpi b{display:block;font:700 26px/1.1 Georgia,serif}.kpi small{color:var(--muted)}
h2{font:700 22px Georgia,serif;margin:36px 0 12px}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden}
th,td{padding:9px 12px;border-bottom:1px solid var(--line);text-align:left;font-size:14px}th{background:var(--chip);font-weight:600}
td.num{text-align:right;font-variant-numeric:tabular-nums}
.case{background:var(--card);border:1px solid var(--line);border-radius:14px;margin:22px 0;overflow:hidden}
.case-h{display:flex;justify-content:space-between;align-items:center;padding:14px 18px;border-bottom:1px solid var(--line);gap:12px}
.case-h h3{margin:0;font:700 18px Georgia,serif}.case-h .id{color:var(--red);margin-right:8px}
.badges span{display:inline-block;font-size:12px;padding:3px 9px;border-radius:999px;background:var(--chip);margin-left:6px}
.status{font-weight:600;font-size:13px;padding:4px 10px;border-radius:999px}
.status.ok{background:#e3f3e9;color:var(--green)}.status.wait{background:#fbefd9;color:var(--amber)}.status.bad{background:#f8e1df;color:var(--red)}
.grid{display:grid;grid-template-columns:1fr 1.25fr 1.1fr}.grid>div{padding:16px 18px}
.grid>div+div{border-left:1px solid var(--line)}
.label{font-size:11px;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);margin:0 0 8px}
.input{white-space:pre-wrap;background:#f3eee2;border-radius:8px;padding:10px 12px;font-size:14px}
.input.mono{font:12.5px/1.45 ui-monospace,Menlo,monospace}
img.att{width:100%;border-radius:8px;border:1px solid var(--line);margin-top:8px}
.steps{list-style:none;margin:0;padding:0}.steps li{padding:7px 0;border-bottom:1px dashed var(--line);font-size:13.5px}
.steps li:last-child{border:0}.stage{display:inline-block;min-width:78px;font-size:11px;font-weight:700;text-transform:uppercase;color:var(--muted)}
.eng{display:inline-block;font-size:11.5px;padding:1px 7px;border-radius:5px;background:var(--chip);margin-right:6px}
.eng.sie{background:#e2ecf8;color:var(--blue);font-weight:600}.fb{display:block;color:var(--amber);font-size:12px;margin:2px 0 0 84px}
.bar{display:flex;align-items:center;gap:8px;font-size:13px;margin:4px 0}.bar i{display:block;height:8px;border-radius:4px;background:var(--blue)}
.bar .nm{flex:0 0 170px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.bar .sc{color:var(--muted);font-variant-numeric:tabular-nums}
.verdict{font-weight:600;margin:6px 0 12px}.verdict.ask{color:var(--amber)}.verdict.matched{color:var(--green)}
ul.acts{margin:0 0 12px;padding-left:18px;font-size:13.5px}ul.acts li.money::marker{content:"₹  ";color:var(--red);font-weight:700}
.flag{color:var(--red);font-size:13px;margin:4px 0}
.bubble{background:#dcf8c6;border-radius:10px 10px 2px 10px;padding:10px 12px;font-size:14.5px;box-shadow:0 1px 0 rgba(0,0,0,.08)}
.bubble.internal{background:#e8eef9}.meta{font-size:12px;color:var(--muted);margin-top:6px}
.note{background:#fff4e5;border-left:3px solid var(--amber);padding:8px 10px;font-size:13px;margin-top:10px}
code{font:12.5px ui-monospace,Menlo,monospace;background:var(--chip);padding:1px 5px;border-radius:4px}
footer{margin-top:40px;color:var(--muted);font-size:13px}
@media(max-width:900px){.grid{grid-template-columns:1fr}.grid>div+div{border-left:0;border-top:1px solid var(--line)}.kpis{grid-template-columns:repeat(3,1fr)}}
"""


def e(s: Any) -> str:
    return escape(str(s)) if s is not None else ""


def _input_block(c: dict[str, Any]) -> str:
    fmt = c["format"]
    parts = [f'<p class="label">{e(FORMAT_LABEL[fmt])} · from {e(c["from"])} · {e(c["received_at"].replace("T", " "))}</p>']
    if fmt == "bank_csv":
        parts.append(f'<div class="input mono">{e(c["attachment_text"])}</div>')
    elif fmt == "image":
        if c.get("input_text") and c["input_text"] != c["attachment_text"]:
            parts.append(f'<div class="input">{e(c["input_text"].split(chr(10))[0])}</div>')
        img = INBOX / c["attachment"]
        if img.exists():
            b64 = base64.b64encode(img.read_bytes()).decode()
            parts.append(f'<img class="att" alt="cheque chit" src="data:image/png;base64,{b64}">')
    elif fmt == "pdf":
        parts.append(f'<div class="input">{e(c["input_text"].split(chr(10))[0])}</div>')
        parts.append(f'<p class="label" style="margin-top:10px">📎 {e(c["attachment"])}</p>'
                     f'<div class="input mono">{e(c["attachment_text"])}</div>')
    elif fmt == "voice":
        parts.append(f'<div class="input">🎙️ <i>{e(c["attachment_text"])}</i></div>')
    else:
        parts.append(f'<div class="input">{e(c["input_text"])}</div>')
    return "".join(parts)


def _steps(c: dict[str, Any]) -> str:
    out = ['<p class="label">What the agent did</p><ol class="steps">']
    for s in c["trace"]:
        cls = "eng sie" if s["sie"] else "eng"
        fb = f'<span class="fb">fallback: {e(s["fallback_reason"])}</span>' if s.get("fallback_reason") else ""
        out.append(f'<li><span class="stage">{e(s["stage"])}</span><span class="{cls}">{e(s["engine"])}</span>'
                   f'{e(s["summary"])}{fb}</li>')
    out.append("</ol>")
    return "".join(out)


def _decision(c: dict[str, Any]) -> str:
    m, o, r = c["match"], c["outcome"], c["reply"]
    out = ['<p class="label">Customer match</p>']
    if m["via"] == "registered contact":
        out.append(f'<div class="verdict matched">✓ {e(m["customer"])} <small>(registered number/email)</small></div>')
    else:
        for alt in m["alternatives"]:
            w = max(2, int(alt["score"] * 100))
            out.append(f'<div class="bar"><span class="nm">{e(alt["name"])}</span><i style="width:{w}px"></i>'
                       f'<span class="sc">{alt["score"]:.2f}</span></div>')
        label = f'✓ {e(m["customer"])}' if m["decision"] == "matched" else "? Not sure: asking"
        out.append(f'<div class="verdict {e(m["decision"])}">{label} <small>({e(m["reason"])})</small></div>')
    out.append(f'<p class="label">Decision</p><div style="font-weight:600;margin-bottom:6px">{e(o["headline"])}</div>')
    if o["actions"]:
        out.append('<ul class="acts">' + "".join(
            f'<li class="{"money" if a["money"] else ""}">{e(a["description"])}</li>' for a in o["actions"]) + "</ul>")
    for f in o["flags"]:
        out.append(f'<div class="flag">⚑ {e(f)}</div>')
    internal = o["recipient"].startswith("staff:")
    out.append(f'<p class="label" style="margin-top:12px">Reply to {e(r["recipient_name"])} · '
               f'{e(LANG_LABEL.get(r["language"], r["language"]))}</p>')
    out.append(f'<div class="bubble{" internal" if internal else ""}">{e(r["text"])}</div>')
    guard = "✓ guard passed" if r["guard_verdict"] == "safe" else "✗ guard: " + "; ".join(r["guard_notes"])
    out.append(f'<div class="meta">{e(guard)} ({e(r["guard_engine"])}) · {e(c["approval_reason"])}</div>')
    if o.get("internal_note"):
        out.append(f'<div class="note"><b>To owner:</b> {e(o["internal_note"])}</div>')
    if c["status"] == "awaiting_approval":
        out.append(f'<div class="meta">Approve with <code>python3 -m vasooli approve {e(c["id"])}</code></div>')
    return "".join(out)


def _eval_section() -> str:
    path = OUT / "eval.json"
    if not path.exists():
        return ('<h2>Does SIE help? Matching accuracy</h2><p class="sub">Run <code>python3 -m vasooli eval</code> '
                'to measure customer matching with and without SIE on the labelled set in <code>eval/</code>.</p>')
    ev = json.loads(path.read_text(encoding="utf-8"))
    rows = []
    for name, r in ev["methods"].items():
        if r.get("skipped"):
            rows.append(f'<tr><td>{e(r["label"])}</td><td colspan="4">not run: {e(r["skipped"])}</td></tr>')
            continue
        rows.append(f'<tr><td>{e(r["label"])}</td><td class="num">{int(r["top1"] * 100 + 0.5)}%</td>'
                    f'<td class="num">{r["auto_precision"]:.0%}</td><td class="num">{r["wrong_auto"]}</td>'
                    f'<td class="num">{r["asked"]}</td></tr>')
    return (f'<h2>Does SIE help? Matching accuracy on {ev["n"]} labelled references</h2>'
            '<table><tr><th>Method</th><th>Top-1 accuracy</th><th>Precision when it auto-matches</th>'
            '<th>Wrong auto-matches</th><th>Asked a person</th></tr>' + "".join(rows) + "</table>"
            f'<p class="sub">{e(ev.get("note", ""))}</p>')


def _ledger_section(run: dict[str, Any]) -> str:
    before = Book.load()
    after = ledger_after(run)
    touched = sorted({c["match"]["customer_id"] for c in run["cases"] if c["match"]["customer_id"]})
    rows = []
    for cid in touched:
        b, a = before.outstanding(cid), after.outstanding(cid)
        rows.append(f'<tr><td>{e(before.customer(cid)["name"])}</td><td class="num">₹{inr(b)}</td>'
                    f'<td class="num">₹{inr(a)}</td><td class="num">{"−₹" + inr(b - a) if b != a else "–"}</td></tr>')
    return ('<h2>Books: outstanding before and after approved actions</h2><table><tr><th>Customer</th>'
            '<th>Before</th><th>After</th><th>Change</th></tr>' + "".join(rows) + "</table>")


def render(run: dict[str, Any]) -> str:
    cases = run["cases"]
    live = run["mode"].startswith("live")
    sie_steps = sum(1 for c in cases for s in c["trace"] if s["sie"])
    total_steps = sum(len(c["trace"]) for c in cases)
    waiting = sum(c["status"] == "awaiting_approval" for c in cases)
    auto = sum(c["status"] == "sent" for c in cases)
    money = sum(a["params"].get("amount", 0) for c in cases for a in c["outcome"]["actions"]
                if a["type"] in ("apply_payment", "record_cheque"))
    kpis = [(len(cases), "messages handled"), (len({c["format"] for c in cases}), "input formats"),
            (len({c["reply"]["language"] for c in cases} | {c["language"] for c in cases if c["format"] != "bank_csv"}), "languages"),
            (f"₹{inr(money)}", "matched to invoices"), (f"{auto} / {waiting}", "auto-sent / waiting"),
            (f"{sie_steps}/{total_steps}", "steps on SIE")]
    mode = (f'<span class="mode live">● Live SIE · {e(run.get("base_url"))}</span>' if live else
            '<span class="mode off">● Offline fallback: set SIE_API_KEY for live SIE models</span>')
    body = [f'<header><div><h1>Vasooli <span>वसूली</span></h1><div class="sub">Receivables agent for '
            f'{e(run["firm"])} · books as of {e(run["as_of"])} · run {e(run["generated_at"].replace("T", " "))}</div>'
            f'</div>{mode}</header>',
            '<section class="kpis">' + "".join(f'<div class="kpi"><b>{e(v)}</b><small>{e(k)}</small></div>'
                                               for v, k in kpis) + "</section>"]
    for c in cases:
        text, cls = STATUS.get(c["status"], (c["status"], "wait"))
        body.append(
            f'<article class="case"><div class="case-h"><h3><span class="id">{e(c["id"])}</span>{e(c["title"])}</h3>'
            f'<div class="badges"><span>{e(FORMAT_LABEL[c["format"]])}</span><span>{e("no text" if c["format"] == "bank_csv" else LANG_LABEL[c["language"]])}</span>'
            f'<span>intent: {e(c["intent"])}</span> <b class="status {cls}">{e(text)}</b></div></div>'
            f'<div class="grid"><div>{_input_block(c)}</div><div>{_steps(c)}</div><div>{_decision(c)}</div></div>'
            "</article>")
    body.append(_eval_section())
    body.append(_ledger_section(run))
    body.append('<footer>Vasooli · built on SIE (Superlinked Inference Engine) for Infer-a-Thon Track 1. '
                'Nothing that moves money is sent without a person approving it.</footer>')
    return ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            'content="width=device-width,initial-scale=1"><title>Vasooli: receivables agent report</title>'
            f"<style>{CSS}</style></head><body><main>" + "".join(body) + "</main></body></html>")


def write_report(run: dict[str, Any], path: Path = OUT / "report.html") -> Path:
    path.parent.mkdir(exist_ok=True)
    path.write_text(render(run), encoding="utf-8")
    return path
