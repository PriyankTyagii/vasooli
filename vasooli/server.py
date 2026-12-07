"""Local web app: an inbox where the owner reviews and approves what the agent did.

  python3 -m vasooli serve [--port 8000] [--offline]

Standard library only. Binds to 127.0.0.1.
"""
from __future__ import annotations

import json
import mimetypes
import threading
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from .agent import run_inbox
from .approvals import RUN, ledger_after, load_run, save_run
from .config import INBOX, OUT, get_settings
from .ledger import Book
from .perceive import AUDIO_SUFFIXES
from .reply import local_checks
from .sie import SIEClient

WEB = Path(__file__).resolve().parent / "web"
LOCK = threading.Lock()
OFFLINE = False


def _sender_name(sender: str, book: Book) -> str:
    if c := book.by_contact(sender):
        return c["name"]
    if s := book.staff_member(sender):
        return f"{s['name']} ({s['role']})"
    return sender


def _audio_for(case: dict[str, Any]) -> str | None:
    if case["format"] != "voice":
        return None
    stem = (INBOX / case["attachment"]).with_suffix("")
    for suffix in AUDIO_SUFFIXES:
        if stem.with_suffix(suffix).exists():
            return stem.with_suffix(suffix).name
    return None


def build_state() -> dict[str, Any]:
    if not RUN.exists():
        run_inbox(SIEClient(get_settings(offline=OFFLINE)))
    run = load_run()
    before = Book.load()
    after = ledger_after(run)
    customers = []
    for c in before.customers:
        overdue = before.overdue(c["id"])
        customers.append({
            "id": c["id"], "name": c["name"], "city": c["city"], "contact": c["contact"],
            "language": c["language"], "credit_limit": c["credit_limit"],
            "before": before.outstanding(c["id"]), "after": after.outstanding(c["id"]),
            "oldest_overdue_days": max((d for _, d in overdue), default=0),
        })
    for case in run["cases"]:
        case["sender_name"] = _sender_name(case["from"], before) if case["format"] != "bank_csv" else case["from"]
        case["audio"] = _audio_for(case)
    eval_path = OUT / "eval.json"
    return {
        "run": run,
        "customers": customers,
        "invoices_before": before.invoices,
        "invoices_after": after.invoices,
        "total_before": sum(c["before"] for c in customers),
        "total_after": sum(c["after"] for c in customers),
        "bank": before.bank,
        "eval": json.loads(eval_path.read_text(encoding="utf-8")) if eval_path.exists() else None,
        "live": get_settings(offline=OFFLINE).live,
    }


def decide_case(case_id: str, verdict: str, text: str | None) -> tuple[int, dict[str, Any]]:
    run = load_run()
    case = next((c for c in run["cases"] if c["id"] == case_id), None)
    if case is None:
        return 404, {"error": f"No case called {case_id}."}
    if case["status"] != "awaiting_approval":
        return 409, {"error": f"{case_id} is already {case['status'].replace('_', ' ')}."}
    if verdict == "approved" and text is not None and text.strip() != case["reply"]["text"]:
        outcome = SimpleNamespace(facts=case["outcome"]["facts"], recipient=case["outcome"]["recipient"])
        issues = local_checks(text.strip(), outcome, Book.load())
        if issues:
            return 422, {"error": "The edited reply did not pass the guard.", "issues": issues}
        case["reply"]["text"] = text.strip()
        case["reply"]["edited"] = True
    case["status"] = verdict
    case["decided_at"] = datetime.now().isoformat(timespec="seconds")
    save_run(run)
    return 200, build_state()


class Handler(BaseHTTPRequestHandler):
    server_version = "vasooli"

    def log_message(self, fmt: str, *args: Any) -> None:  # quieter console
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, data: Any) -> None:
        self._send(code, json.dumps(data, ensure_ascii=False, default=str).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _file(self, path: Path) -> None:
        if not path.is_file():
            self._json(404, {"error": "Not found."})
            return
        ctype = {".webmanifest": "application/manifest+json", ".svg": "image/svg+xml"}.get(
            path.suffix, mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        if ctype.startswith("text/") or ctype in ("application/javascript",):
            ctype += "; charset=utf-8"
        self._send(200, path.read_bytes(), ctype)

    def do_GET(self) -> None:
        route = self.path.split("?", 1)[0]
        if route in ("/", "/index.html"):
            return self._file(WEB / "index.html")
        if route.startswith("/static/"):
            name = route[len("/static/"):]
            if "/" in name or name.startswith("."):
                return self._json(404, {"error": "Not found."})
            return self._file(WEB / name)
        if route.startswith("/media/"):
            name = route[len("/media/"):]
            allowed = {p.name for p in INBOX.iterdir() if p.suffix.lower() in
                       (".png", ".jpg", ".jpeg", ".pdf", *AUDIO_SUFFIXES)}
            if name not in allowed:
                return self._json(404, {"error": "Not found."})
            return self._file(INBOX / name)
        if route == "/api/state":
            with LOCK:
                return self._json(200, build_state())
        self._json(404, {"error": "Not found."})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self._json(400, {"error": "Body must be JSON."})
        parts = self.path.strip("/").split("/")
        with LOCK:
            if parts == ["api", "run"]:
                run_inbox(SIEClient(get_settings(offline=OFFLINE)))
                return self._json(200, build_state())
            if len(parts) == 4 and parts[:2] == ["api", "cases"] and parts[3] in ("approve", "reject"):
                verdict = "approved" if parts[3] == "approve" else "rejected"
                code, data = decide_case(parts[2], verdict, body.get("text"))
                return self._json(code, data)
        self._json(404, {"error": "Not found."})


def serve(port: int = 8000, offline: bool = False, open_browser: bool = True, host: str = "127.0.0.1") -> None:
    global OFFLINE
    OFFLINE = offline
    OUT.mkdir(exist_ok=True)
    httpd = ThreadingHTTPServer((host, port), Handler)
    url = f"http://127.0.0.1:{port}/"
    settings = get_settings(offline=offline)
    print(f"Vasooli is running at {url}")
    if host not in ("127.0.0.1", "localhost"):
        import socket
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("10.255.255.255", 1))
            lan = s.getsockname()[0]
            s.close()
            print(f"On your phone (same Wi-Fi): http://{lan}:{port}/")
        except OSError:
            pass
        print("Anyone on this network can open it. Stop the server when you are done.")
    print("Mode:", f"live SIE at {settings.base_url}" if settings.live else "offline fallback (no SIE_API_KEY)")
    print("Press Ctrl+C to stop.")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        httpd.server_close()
