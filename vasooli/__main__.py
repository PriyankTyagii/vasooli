"""Command line.

  python3 -m vasooli serve [--port 8000]   open the inbox app in your browser
  python3 -m vasooli run [--offline]       process the inbox, write out/run.json and out/report.html
  python3 -m vasooli approve M5 M6 | all   approve pending cases (applies them to the books)
  python3 -m vasooli reject M3             reject a pending case
  python3 -m vasooli report                rebuild out/report.html
  python3 -m vasooli eval [--offline]      matching accuracy: naive vs rules vs SIE
"""
from __future__ import annotations

import argparse
import sys

from .approvals import decide, load_run
from .config import OUT, get_settings
from .sie import SIEClient


def _report() -> None:
    from .report import write_report
    path = write_report(load_run())
    print(f"Report: {path}")


def cmd_run(args) -> None:
    from .agent import run_inbox
    settings = get_settings(offline=args.offline)
    sie = SIEClient(settings)
    print(f"Mode: {'live SIE at ' + settings.base_url if sie.live else 'offline fallback (no SIE_API_KEY)'}\n")
    run = run_inbox(sie)
    for c in run["cases"]:
        mark = {"sent": "SENT ", "awaiting_approval": "WAIT "}.get(c["status"], c["status"])
        print(f"{c['id']}  {mark} [{c['format']:8}|{c['language']:8}|{c['intent']:9}] {c['outcome']['headline']}")
    sie_steps = sum(1 for c in run["cases"] for s in c["trace"] if s["sie"])
    print(f"\n{len(run['cases'])} messages · {sum(c['status'] == 'sent' for c in run['cases'])} auto-handled · "
          f"{sum(c['status'] == 'awaiting_approval' for c in run['cases'])} waiting for approval · "
          f"{sie_steps} steps ran on SIE")
    _report()


def cmd_decide(args, verdict: str) -> None:
    done = decide(args.ids, verdict)
    print(f"{verdict.capitalize()}: {', '.join(done) or 'nothing'}")
    _report()


def cmd_eval(args) -> None:
    from eval.compare import main as eval_main
    eval_main(offline=args.offline)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="vasooli", description="Receivables agent for Indian distributors")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="process the inbox")
    r.add_argument("--offline", action="store_true", help="do not call SIE even if a key is set")
    a = sub.add_parser("approve", help="approve pending cases")
    a.add_argument("ids", nargs="+")
    j = sub.add_parser("reject", help="reject pending cases")
    j.add_argument("ids", nargs="+")
    sub.add_parser("report", help="rebuild the HTML report")
    sv = sub.add_parser("serve", help="open the inbox app in your browser")
    sv.add_argument("--port", type=int, default=8000)
    sv.add_argument("--offline", action="store_true")
    sv.add_argument("--no-browser", action="store_true")
    sv.add_argument("--host", default="127.0.0.1",
                    help="use 0.0.0.0 to open the app on your phone over Wi-Fi")
    e = sub.add_parser("eval", help="matching accuracy with and without SIE")
    e.add_argument("--offline", action="store_true")
    args = p.parse_args(argv)
    OUT.mkdir(exist_ok=True)
    if args.cmd == "run":
        cmd_run(args)
    elif args.cmd == "approve":
        cmd_decide(args, "approved")
    elif args.cmd == "reject":
        cmd_decide(args, "rejected")
    elif args.cmd == "report":
        _report()
    elif args.cmd == "serve":
        from .server import serve
        serve(args.port, args.offline, not args.no_browser, args.host)
    elif args.cmd == "eval":
        cmd_eval(args)


if __name__ == "__main__":
    sys.exit(main())
