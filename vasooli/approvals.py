"""The human-in-the-loop step: nothing that moves money happens until a person approves it."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from .config import OUT
from .ledger import Book
from .rules import apply_action

RUN = OUT / "run.json"


def load_run() -> dict[str, Any]:
    if not RUN.exists():
        raise SystemExit("No run yet. Start with: python3 -m vasooli run")
    return json.loads(RUN.read_text(encoding="utf-8"))


def save_run(run: dict[str, Any]) -> None:
    RUN.write_text(json.dumps(run, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def ledger_after(run: dict[str, Any]) -> Book:
    """Replay every approved or auto-sent case's actions onto a fresh copy of the books."""
    book = Book.load()
    for case in run["cases"]:
        if case["status"] in ("approved", "sent"):
            for action in case["outcome"]["actions"]:
                apply_action(action, book)
    return book


def decide(ids: list[str], verdict: str, by: str = "owner") -> list[str]:
    run = load_run()
    pending = {c["id"]: c for c in run["cases"] if c["status"] == "awaiting_approval"}
    targets = list(pending) if ids == ["all"] else ids
    done = []
    for cid in targets:
        case = pending.get(cid)
        if case is None:
            print(f"  {cid}: not awaiting approval, skipped")
            continue
        case["status"] = verdict
        case["decided_by"] = by
        case["decided_at"] = datetime.now().isoformat(timespec="seconds")
        done.append(cid)
    save_run(run)
    return done
