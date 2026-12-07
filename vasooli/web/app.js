"use strict";

const $ = (sel) => document.querySelector(sel);
const rupees = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });
const inr = (n) => "₹" + rupees.format(Math.round(n * 100) / 100);
const h = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const FORMAT = { text: "WhatsApp", voice: "Voice note", image: "Photo", pdf: "Email with PDF", bank_csv: "Bank statement" };
const LANG = { en: "English", hinglish: "Hinglish", hi: "Hindi", mr: "Marathi" };
const STAGE = {
  read: "Read", understand: "Understood", extract: "Pulled out", match: "Matched",
  rules: "Checked the rules", reply: "Drafted", guard: "Checked the reply", approval: "Approval",
};
const ICON = {
  whatsapp: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a8.5 8.5 0 0 1-12.6 7.4L3 21l1.7-5.2A8.5 8.5 0 1 1 21 12z"/></svg>',
  bank: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 10h18L12 4 3 10zM5 10v8M9.5 10v8M14.5 10v8M19 10v8M3 20h18"/></svg>',
  email: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/></svg>',
};

/* What the rubber stamp says once a case is done. */
function stampFor(c) {
  if (c.status === "rejected") return ["Rejected", "red"];
  if (c.status === "awaiting_approval") return null;
  return {
    payment_confirmed: ["Paid", "green"], remittance_short: ["Paid, query raised", "green"],
    cheque_noted: ["Cheque noted", "green"], payment_awaiting: ["Waiting for bank", "amber"],
    order_hold: ["On hold", "amber"], order_ok: ["Order booked", "green"],
    complaint_ack: ["Disputed", "red"], promise_firm: ["Escalated", "red"],
    promise_noted: ["Promise noted", "green"], clarify_customer: ["Asked", "amber"], ask_amount: ["Asked", "amber"],
  }[c.outcome.template] || ["Done", "green"];
}

let S = null;           // server state
let current = null;     // selected case id
let view = "inbox";
let revealSteps = false;
let justStamped = null;

async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) throw Object.assign(new Error(data.error || "Request failed"), { data });
  return data;
}

function toast(html, bad = false) {
  const t = $("#toast");
  t.innerHTML = html;
  t.className = "toast" + (bad ? " bad" : "");
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.hidden = true), bad ? 7000 : 4200);
}

const cases = () => S.run.cases;
const caseById = (id) => cases().find((c) => c.id === id);
const pending = () => cases().filter((c) => c.status === "awaiting_approval");
const ordered = () => [...pending(), ...cases().filter((c) => c.status !== "awaiting_approval")];
const customer = (id) => S.customers.find((c) => c.id === id);
const time = (iso) => {
  const d = new Date(iso);
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short" }) + ", " +
    d.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
};

/* ---------------- top bar ---------------- */
function renderBar(prevOwed) {
  const owed = $("#owed");
  owed.textContent = inr(S.total_after);
  if (prevOwed !== undefined && prevOwed !== S.total_after) {
    owed.classList.remove("tick"); void owed.offsetWidth; owed.classList.add("tick");
  }
  $("#owed-label").textContent = "owed to " + S.run.firm.split(",")[0];
  const cleared = S.total_before - S.total_after;
  $("#cleared").textContent = cleared > 0 ? inr(cleared) + " cleared by your approvals" : "Approve payments to clear it";
  const n = pending().length;
  $("#pending-count").textContent = n || "";
  $("#pending-count").hidden = !n;
  const mode = $("#mode");
  mode.className = "mode" + (S.live ? " live" : "");
  mode.textContent = S.live ? "Live on SIE" : "Offline: SIE key not set";
  mode.title = S.live ? "Models run on SIE" : "Add SIE_API_KEY to .env to run every step on SIE models";
}

/* ---------------- inbox list ---------------- */
function renderList() {
  const groups = [["Needs your OK", pending()], ["Done", cases().filter((c) => c.status !== "awaiting_approval")]];
  $("#list").innerHTML = groups.filter(([, items]) => items.length).map(([label, items]) => `
    <div class="group">${label}</div>
    ${items.map((c) => {
      const icon = ICON[c.channel] || ICON.whatsapp;
      const snip = c.format === "bank_csv" ? c.attachment_text : (c.input_text || "").split("\n")[0];
      const state = c.status === "awaiting_approval" ? `<span class="item-state pending">${h(c.outcome.headline)}</span>`
        : `<span class="item-state done">${h((stampFor(c) || [""])[0])}</span>`;
      return `<button class="item" data-id="${c.id}" aria-current="${c.id === current}">
        <span class="item-icon" aria-hidden="true">${icon}</span>
        <span class="item-from">${h(c.format === "bank_csv" ? "Bank credit" : c.sender_name.replace(/ \((.+?),.*\)$/, ", $1").replace(/ \((.+)\)$/, ", $1"))}</span>
        <span class="item-time">${h(time(c.received_at))}</span>
        <span class="item-snip">${h(snip)}</span>${state}</button>`;
    }).join("")}`).join("");
}

/* ---------------- centre: the message and the steps ---------------- */
function waveBars(seed) {
  let x = seed * 9301 + 49297, out = "";
  for (let i = 0; i < 38; i++) { x = (x * 9301 + 49297) % 233280; out += `<i style="height:${6 + (x / 233280) * 24}px"></i>`; }
  return out;
}

function artefact(c) {
  const t = time(c.received_at).split(", ")[1];
  if (c.format === "bank_csv") {
    const rows = S.bank.map((b) => {
      const hit = b.narration === c.attachment_text;
      return `<tr class="${hit ? "hit" : ""}"><td>${h(b.date.slice(5))}</td><td class="narr">${h(b.narration)}</td>
        <td class="amt">${b.credit ? "+" + inr(b.credit) : "−" + inr(b.debit)}</td></tr>`;
    }).join("");
    return `<div class="statement"><div class="statement-head">HDFC current account, December statement. The highlighted credit has no invoice number and a shortened name.</div>
      <table>${rows}</table></div>`;
  }
  if (c.format === "pdf") {
    return `<div class="mail"><div class="mail-meta">From <b>${h(c.from)}</b>, ${h(time(c.received_at))}</div>
      <div class="mail-subject">Payment advice: November</div><div>${h((c.input_text || "").split("\n")[0])}</div>
      <div class="doc">${h(c.attachment_text)}</div>
      <a class="doc-link" href="/media/${encodeURIComponent(c.attachment)}" target="_blank" rel="noopener">Open ${h(c.attachment)}</a></div>`;
  }
  let inner;
  if (c.format === "image") {
    const caption = (c.input_text || "").split("\n")[0];
    inner = `<div class="bubble"><img src="/media/${encodeURIComponent(c.attachment)}" alt="Photo of a handwritten cheque chit">${h(caption)}<time>${t}</time></div>`;
  } else if (c.format === "voice") {
    const player = c.audio
      ? `<audio id="audio" src="/media/${encodeURIComponent(c.audio)}" preload="none"></audio><button class="voice-play" id="play" aria-label="Play voice note">▶</button>`
      : `<button class="voice-play" disabled aria-label="No recording yet">▶</button>`;
    const note = c.audio ? "Transcribed from the recording" : "No recording in the inbox yet, so this is the bundled transcript";
    inner = `<div class="bubble plain"><div class="voice">${player}<span class="wave" aria-hidden="true">${waveBars(7)}</span></div>
      <div class="transcript" lang="mr">${h(c.attachment_text)}<small>${note}</small></div><time>${t}</time></div>`;
  } else {
    inner = `<div class="bubble">${h(c.input_text)}<time>${t}</time></div>`;
  }
  return `<div class="chat"><div class="chat-who">${h(c.sender_name)}, ${h(c.from)}</div>${inner}</div>`;
}

function renderCase() {
  const c = caseById(current);
  if (!c) { $("#case").innerHTML = ""; return; }
  const lang = c.format === "bank_csv" ? "" : `, in <b>${LANG[c.language]}</b>`;
  const steps = c.trace.map((s, i) => `
    <li class="step${s.sie ? " on-sie" : ""}" style="animation-delay:${i * 70}ms">
      <div class="step-body"><div class="step-line"><span class="step-stage">${STAGE[s.stage] || s.stage}</span>${h(s.summary)}</div>
      <span class="engine${s.sie ? " sie" : ""}">${h(s.sie ? s.engine.replace(/^SIE \w+ · /, "SIE: ") : s.engine.replace("local · ", "Local: "))}</span>
      ${s.fallback_reason && S.live ? `<span class="fallback">SIE call failed, used the local fallback: ${h(s.fallback_reason)}</span>` : ""}
      </div></li>`).join("");
  const onSie = c.trace.filter((s) => s.sie).length;
  $("#case").innerHTML = `
    <div class="case-head"><h1 class="case-title">${h(c.title)}</h1>
      <div class="case-sub">${FORMAT[c.format]}${lang}. Read as <b>${h(c.intent)}</b>.</div></div>
    <div class="artefact">${artefact(c)}</div>
    <h2 class="steps-title">What Vasooli did</h2>
    <p class="case-sub" style="margin:-4px 0 14px">${onSie ? `${onSie} of ${c.trace.length} steps ran on SIE models.` : `All ${c.trace.length} steps ran locally. With an SIE key, reading, understanding, matching and the guard run on SIE models.`}</p>
    <ol class="steps${revealSteps ? " reveal" : ""}">${steps}</ol>`;
  const play = $("#play");
  if (play) play.onclick = () => { const a = $("#audio"); a.paused ? a.play() : a.pause(); };
}

/* ---------------- right: decision ---------------- */
function matchPanel(c) {
  const m = c.match;
  if (m.via === "registered contact") {
    const cu = customer(m.customer_id);
    return `<div class="who">${h(cu.name)}<small>${h(cu.city)}. Known sender: this number or email is on file.</small></div>`;
  }
  const floor = S.run.cases && 0.55;
  const rows = m.alternatives.map((a, i) => `
    <div class="cand${i === 0 && m.decision === "matched" ? " top-row" : ""}">
      <span class="cand-name${i === 0 ? " top" : ""}">${h(a.name)}, ${h(a.city.split(",")[0])}</span>
      <span class="cand-score">${a.score.toFixed(2)}</span>
      <span class="track"><i style="width:${Math.max(1, a.score * 100)}%"></i><span class="floor" style="left:${floor * 100}%" title="Minimum score to match on its own"></span></span>
    </div>`).join("");
  const head = m.decision === "matched"
    ? `<div class="who">${h(m.customer)}<small>${h(customer(m.customer_id).city)}</small></div>`
    : `<div class="who">Not sure who this is<small>Vasooli asks instead of guessing.</small></div>`;
  const why = m.decision === "matched" ? `Matched: ${h(m.reason)}.` : `Asked because the ${h(m.reason)}.`;
  return `${head}<div class="cands">${rows}</div><div class="why${m.decision === "matched" ? "" : " ask"}">${why} The black mark is the minimum score to match without asking.</div>`;
}

function effectsPanel(c) {
  const o = c.outcome;
  const pay = o.actions.find((a) => a.type === "apply_payment" || a.type === "record_cheque");
  let body = `<div class="headline">${h(o.headline)}</div>`;
  if (pay && pay.params.allocations) {
    const tds = pay.params.allocations.some((a) => a.tds);
    body += `<table class="effects"><tr><th>Invoice</th><th class="r">Was open</th><th class="r">Paid</th>${tds ? '<th class="r">TDS</th>' : ""}<th class="r">Left</th></tr>
      ${pay.params.allocations.map((a) => {
        const left = Math.max(0, a.open_before - a.applied - (a.tds || 0));
        const cls = left < 1 ? "settled" : a.status === "short" ? "short" : "";
        return `<tr><td>${h(a.invoice)}</td><td class="r">${inr(a.open_before)}</td><td class="r">${inr(a.applied)}</td>${tds ? `<td class="r">${inr(a.tds || 0)}</td>` : ""}<td class="r ${cls}">${left < 1 ? "Settled" : inr(left)}</td></tr>`;
      }).join("")}</table>`;
    if (pay.type === "record_cheque") body += `<div class="why">Recorded as pending. Balances change once the cheque clears.</div>`;
  } else if (o.template === "order_hold") {
    const inv = S.invoices_before.filter((i) => i.customer === c.match.customer_id && i.amount - i.paid > 0.5);
    body += `<table class="effects"><tr><th>Unpaid invoice</th><th>Due</th><th class="r">Open</th></tr>
      ${inv.map((i) => `<tr><td>${h(i.no)}</td><td>${h(i.due)}</td><td class="r">${inr(i.amount - i.paid)}</td></tr>`).join("")}</table>`;
  } else if (o.actions.length) {
    body += `<ul class="acts">${o.actions.map((a) => `<li>${h(a.description)}</li>`).join("")}</ul>`;
  }
  body += o.flags.filter((f) => !f.startsWith("ambiguous")).map((f) => `<div class="flag"><span aria-hidden="true">⚑</span><span>${h(f.charAt(0).toUpperCase() + f.slice(1))}</span></div>`).join("");
  if (o.internal_note) body += `<div class="note"><b>Note for you:</b> ${h(o.internal_note)}</div>`;
  return body;
}

function renderDecision() {
  const c = caseById(current);
  if (!c) { $("#decision").innerHTML = ""; return; }
  const st = stampFor(c);
  const stamp = st ? `<div class="stamp ${st[1]}${justStamped === c.id ? " thunk" : ""}">${h(st[0])}</div>` : "";
  const r = c.reply;
  const internal = c.outcome.recipient.startsWith("staff:");
  const isPending = c.status === "awaiting_approval";
  const guardOk = r.guard_verdict === "safe";
  const done = c.status === "sent" ? `Sent automatically because it ${h(c.approval_reason)}.`
    : c.status === "approved" ? `You approved this${r.edited ? " with your edits" : ""} and it was sent.`
    : c.status === "rejected" ? "You rejected this. Nothing was sent and the books did not change." : "";
  $("#decision").classList.toggle("stamped", Boolean(st));
  $("#decision").innerHTML = `${stamp}
    <section class="panel"><h2 class="panel-title">Who it's from</h2>${matchPanel(c)}</section>
    <section class="panel"><h2 class="panel-title">What changes in the books</h2>${effectsPanel(c)}</section>
    <section class="panel"><h2 class="panel-title">${internal ? "Message to your staff" : "Reply"}</h2>
      <div class="reply-meta">To ${h(r.recipient_name)}, in ${LANG[r.language] || r.language}</div>
      <textarea class="composer" id="composer" ${isPending ? "" : "readonly"} aria-label="Reply text" lang="${r.language === "en" || r.language === "hinglish" ? "en" : r.language}">${h(r.text)}</textarea>
      <div class="guard${guardOk ? "" : " bad"}"><span aria-hidden="true">${guardOk ? "✓" : "✗"}</span><span>${guardOk ? "Passed the guard: amounts match the books, no threats, no other customer named." : h(r.guard_notes.join("; "))}</span></div>
      <div class="edited" id="edited" hidden>Edited. The guard checks it again when you approve.</div>
      ${isPending ? `<div class="actions">
          <button class="btn btn-primary" id="approve">Approve and send</button>
          <button class="btn btn-quiet" id="reject">Reject</button>
          </div><div class="hint">Keys: <kbd>A</kbd> approve, <kbd>R</kbd> reject, <kbd>J</kbd> / <kbd>K</kbd> next and previous</div><div class="done-line">Waiting for you because it ${h(c.approval_reason)}.</div>` : `<div class="done-line">${done}</div>`}
    </section>`;
  justStamped = null;
  fit($("#composer"));
  if (isPending) {
    const comp = $("#composer");
    comp.oninput = () => { $("#edited").hidden = comp.value.trim() === r.text; fit(comp); };
    $("#approve").onclick = () => decide("approve");
    $("#reject").onclick = () => decide("reject");
  }
}

function fit(el) { el.style.height = "auto"; el.style.height = el.scrollHeight + 2 + "px"; }

/* ---------------- accuracy ---------------- */
function renderAccuracy() {
  const ev = S.eval;
  const el = $("#view-accuracy");
  if (!ev) {
    el.innerHTML = `<h1>With and without SIE</h1><p class="lede">No measurement yet. Run <code>python3 -m vasooli eval</code> to score customer matching on 35 labelled references.</p>`;
    return;
  }
  const order = ["naive", "rules", "sie"];
  const sub = {
    naive: "Plain fuzzy string matching, the way most tools do it.",
    rules: "Our own abbreviation table (krn = kirana, nsk = Nashik) plus fuzzy tokens. Written for this data, so it flatters itself.",
    sie: "SIE cross-encoder reranker, BAAI/bge-reranker-v2-m3. No abbreviation table.",
  };
  const rows = order.map((k) => {
    const m = ev.methods[k];
    const name = { naive: "Without SIE: fuzzy match", rules: "Without SIE: hand-written rules", sie: "With SIE: reranker" }[k];
    if (!m || m.skipped) {
      return `<div class="method"><div class="method-name">${name}<small>${sub[k]}</small></div>
        <div><div class="meter empty"><span>Not measured yet</span></div><div class="meter-note">Add your SIE key to <code>.env</code>, then run <code>python3 -m vasooli eval</code>.</div></div>
        <div class="stat"><b>–</b>wrong matches</div><div class="stat"><b>–</b>asked</div></div>`;
    }
    const pct = Math.floor(m.top1 * 100 + 0.5);
    return `<div class="method"><div class="method-name">${name}<small>${sub[k]}</small></div>
      <div class="meter${k === "sie" ? " sie" : ""}"><i style="width:${pct}%"></i><span>${pct}% right first time</span></div>
      <div class="stat${m.wrong_auto ? " bad" : ""}"><b>${m.wrong_auto}</b>wrong matches</div><div class="stat"><b>${m.asked}</b>asked</div></div>`;
  }).join("");
  const misses = order.flatMap((k) => (ev.methods[k]?.wrong_examples || []).map((w) => ({ ...w, k })));
  el.innerHTML = `<h1>With and without SIE</h1>
    <p class="lede">The costly mistake is crediting a payment to the wrong customer. We scored customer matching on ${ev.n} real-looking references: bank narrations, abbreviations, Devanagari names, and 3 that are genuinely ambiguous, where asking is the right answer.</p>
    <div class="sheet"><div class="head-row"><span>Method</span><span>Right customer ranked first</span><span>Wrong auto-matches</span><span>Asked a person</span></div>${rows}</div>
    ${misses.length ? `<div class="sheet"><h2 class="panel-title">Where matching went wrong</h2><ul class="misses">${misses.map((w) =>
      `<li><b>${h(w.reference)}</b> should be ${w.gold === "ASK" ? "a question back" : h(customer(w.gold)?.name || w.gold)}, ${k2(w.k)} picked ${h(customer(w.got)?.name || w.got)}</li>`).join("")}</ul></div>` : ""}`;
}
const k2 = (k) => ({ naive: "fuzzy match", rules: "the rules", sie: "SIE" }[k]);

/* ---------------- books ---------------- */
function renderBooks() {
  const rows = [...S.customers].sort((a, b) => b.before - a.before).map((c) => {
    const changed = c.after !== c.before;
    const use = Math.min(1, c.after / c.credit_limit);
    return `<tr><td><b>${h(c.name)}</b><small>${h(c.city)}</small></td>
      <td class="r">${inr(c.before)}</td><td class="r ${changed ? "changed" : ""}">${inr(c.after)}</td>
      <td class="r ${c.oldest_overdue_days > 15 ? "late" : ""}">${c.oldest_overdue_days ? c.oldest_overdue_days + " days" : "–"}</td>
      <td><div class="util${use >= 1 ? " over" : ""}" title="${Math.round(use * 100)}% of ${inr(c.credit_limit)}"><i style="width:${use * 100}%"></i></div><small>${Math.round(use * 100)}% of ${inr(c.credit_limit)}</small></td></tr>`;
  }).join("");
  $("#view-books").innerHTML = `<h1>Books</h1>
    <p class="lede">What each customer owes, before this inbox and after the actions you approved. Approving a payment moves money here. Nothing changes until you approve.</p>
    <div class="sheet"><table class="books"><tr><th>Customer</th><th class="r">Owed before</th><th class="r">Owed now</th><th class="r">Oldest overdue</th><th>Credit used</th></tr>${rows}
      <tr><td><b>Total</b></td><td class="r"><b>${inr(S.total_before)}</b></td><td class="r"><b>${inr(S.total_after)}</b></td><td></td><td></td></tr></table></div>`;
}

/* ---------------- actions ---------------- */
async function decide(verb) {
  const c = caseById(current);
  const btns = document.querySelectorAll(".actions .btn");
  btns.forEach((b) => (b.disabled = true));
  const prev = S.total_after;
  try {
    const body = verb === "approve" ? { text: $("#composer").value } : {};
    S = await api(`/api/cases/${c.id}/${verb}`, body);
    justStamped = c.id;
    const freed = prev - S.total_after;
    toast(verb === "approve"
      ? `${h(c.id)} approved and sent.${freed > 0 ? ` ${inr(freed)} cleared from what you're owed.` : ""}`
      : `${h(c.id)} rejected. Nothing was sent.`);
    render(prev);
  } catch (err) {
    btns.forEach((b) => (b.disabled = false));
    const issues = err.data?.issues ? `<ul>${err.data.issues.map((i) => `<li>${h(i)}</li>`).join("")}</ul>` : "";
    toast(`${h(err.message)}${issues}`, true);
  }
}

async function rerun() {
  const btn = $("#run");
  btn.disabled = true;
  btn.textContent = "Reading the inbox…";
  try {
    const prev = S.total_after;
    S = await api("/api/run", {});
    current = ordered()[0]?.id;
    revealSteps = true;
    render(prev);
    revealSteps = false;
    toast(`Read ${cases().length} messages. ${pending().length} need your OK.`);
  } catch (err) {
    toast(h(err.message), true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Run the agent again";
  }
}

function select(id) {
  current = id;
  history.replaceState(null, "", "#" + id);
  renderList(); renderCase(); renderDecision();
  $("#case").scrollTop = 0; $("#decision").scrollTop = 0;
  document.querySelector(`.item[data-id="${id}"]`)?.scrollIntoView({ block: "nearest" });
}

function show(v) {
  view = v;
  if (v !== "inbox") history.replaceState(null, "", "#" + v);
  else if (current) history.replaceState(null, "", "#" + current);
  document.querySelectorAll(".tab").forEach((t) => t.setAttribute("aria-selected", String(t.dataset.view === v)));
  document.querySelectorAll(".view").forEach((el) => (el.hidden = el.id !== "view-" + v));
  if (v === "accuracy") renderAccuracy();
  if (v === "books") renderBooks();
}

function render(prevOwed) {
  renderBar(prevOwed);
  if (!caseById(current)) current = ordered()[0]?.id;
  renderList(); renderCase(); renderDecision();
  if (view !== "inbox") show(view);
}

$("#list").addEventListener("click", (e) => {
  const item = e.target.closest(".item");
  if (item) select(item.dataset.id);
});
document.querySelectorAll(".tab").forEach((t) => (t.onclick = () => show(t.dataset.view)));
$("#run").onclick = rerun;
document.addEventListener("keydown", (e) => {
  if (e.target.matches("textarea, input") || e.metaKey || e.ctrlKey || e.altKey || view !== "inbox") return;
  const list = ordered().map((c) => c.id);
  const i = list.indexOf(current);
  if (e.key === "j" || e.key === "ArrowDown") { e.preventDefault(); select(list[Math.min(list.length - 1, i + 1)]); }
  if (e.key === "k" || e.key === "ArrowUp") { e.preventDefault(); select(list[Math.max(0, i - 1)]); }
  if (e.key === "a" && $("#approve")) decide("approve");
  if (e.key === "r" && $("#reject")) decide("reject");
});

api("/api/state").then((data) => {
  S = data;
  const want = location.hash.slice(1);
  current = caseById(want) ? want : ordered()[0]?.id;
  revealSteps = true;
  render();
  revealSteps = false;
  if (want === "accuracy" || want === "books") show(want);
}).catch(() => {
  $("#case").innerHTML = `<h1 class="case-title">Can't reach the Vasooli server</h1><p class="case-sub">Start it with <code>python3 -m vasooli serve</code>, then reload this page.</p>`;
});
