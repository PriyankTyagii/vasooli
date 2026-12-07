"""Step 1: read the message, whatever format it came in, and turn it into text.

Formats: text, voice note, photo, PDF, bank statement line.
With SIE configured, voice, photos and PDFs go through SIE models. Without it,
PDFs fall back to a local text-layer parser, and photos/voice notes fall back to
bundled transcripts. Every fallback is written into the trace.
"""
from __future__ import annotations

import re
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import INBOX
from .ledger import Book
from .sie import SIEClient, SIEError
from .trace import Trace

AUDIO_SUFFIXES = (".ogg", ".m4a", ".mp3", ".wav", ".webm", ".flac")


@dataclass
class Perception:
    text: str                       # everything the agent should reason over
    attachment_text: str = ""       # text recovered from the attachment, if any
    extra: dict[str, Any] = field(default_factory=dict)


def pdf_text_layer(path: Path) -> str:
    """Read the text layer of a simple PDF (uncompressed or Flate streams, Tj/TJ operators)."""
    raw = path.read_bytes()
    lines: list[str] = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.S):
        stream = m.group(1)
        try:
            stream = zlib.decompress(stream)
        except zlib.error:
            pass
        for tj in re.finditer(rb"\((.*?)(?<!\\)\)\s*Tj", stream, re.S):
            s = tj.group(1).replace(rb"\(", b"(").replace(rb"\)", b")").replace(rb"\\", b"\\")
            lines.append(s.decode("latin-1"))
    return "\n".join(lines)


def _find_audio(name: str) -> Path | None:
    stem = (INBOX / name).with_suffix("")
    for suffix in AUDIO_SUFFIXES:
        p = stem.with_suffix(suffix)
        if p.exists():
            return p
    return None


def perceive(msg: dict[str, Any], book: Book, sie: SIEClient, trace: Trace) -> Perception:
    fmt = msg["format"]
    body = msg.get("text", "")

    if fmt == "text":
        trace.local("read", "text", "Plain text message, no conversion needed.")
        return Perception(text=body)

    if fmt == "bank_csv":
        line = book.bank_line(msg["bank_ref"])
        if line is None:
            raise ValueError(f"bank ref {msg['bank_ref']} not in statement")
        trace.local("read", "CSV parser",
                    f"Bank credit line {line['line']}: ₹{line['credit']:,.0f} on {line['date']}.",
                    narration=line["narration"])
        return Perception(text=line["narration"], attachment_text=line["narration"],
                          extra={"bank_line": line})

    path = INBOX / msg["attachment"]

    if fmt == "pdf":
        text = None
        if sie.live:
            model = sie.settings.model("SIE_MODEL_PDF")
            try:
                text = sie.text_of(sie.extract(model, sie.document_item(path)))
                trace.sie("read", "extract", model, f"Converted {path.name} to text.", chars=len(text))
            except SIEError as exc:
                reason = str(exc)
        else:
            reason = "SIE not configured"
        if not text:
            text = pdf_text_layer(path)
            trace.local("read", "PDF text-layer parser", f"Read text layer of {path.name}.",
                        fallback_reason=reason)
        return Perception(text=f"{body}\n{text}".strip(), attachment_text=text)

    if fmt == "image":
        text = None
        if sie.live:
            model = sie.settings.model("SIE_MODEL_OCR")
            try:
                text = sie.text_of(sie.extract(model, sie.image_item(path), labels=[]))
                trace.sie("read", "extract", model, f"OCR on {path.name}.", text=text)
            except SIEError as exc:
                reason = str(exc)
        else:
            reason = "SIE not configured"
        if not text:
            text = path.with_suffix(".ocr.txt").read_text(encoding="utf-8").strip()
            trace.local("read", "bundled transcript", f"Used the stored reading of {path.name}.",
                        fallback_reason=reason, text=text)
        return Perception(text=f"{body}\n{text}".strip(), attachment_text=text,
                          extra={"image": str(path)})

    if fmt == "voice":
        audio = _find_audio(msg["attachment"])
        text = None
        if audio is None:
            reason = "no recording in data/inbox (add voice_ganesh.ogg)"
        elif not sie.live:
            reason = "SIE not configured"
        else:
            model = sie.settings.model("SIE_MODEL_ASR")
            try:
                text = sie.text_of(sie.extract(model, sie.audio_item(audio)))
                trace.sie("read", "extract", model, f"Transcribed {audio.name}.", text=text)
            except SIEError as exc:
                reason = str(exc)
        if not text:
            text = (INBOX / msg["transcript_fallback"]).read_text(encoding="utf-8").strip()
            trace.local("read", "bundled transcript", "Used the stored transcript of the voice note.",
                        fallback_reason=reason, text=text)
        return Perception(text=text, attachment_text=text,
                          extra={"audio": str(audio) if audio else None})

    raise ValueError(f"unknown format {fmt}")
