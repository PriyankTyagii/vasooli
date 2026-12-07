"""Generate the demo attachments: a remittance-advice PDF and a cheque-chit image.

Run once: python3 scripts/make_fixtures.py
The PDF is written with the standard library only. The chit is drawn as SVG and
rasterised to PNG with macOS Quick Look (qlmanage) when it is available.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

INBOX = Path(__file__).resolve().parent.parent / "data" / "inbox"

REMITTANCE_LINES = [
    (16, "REMITTANCE ADVICE"),
    (11, "From: Joshi Medical & General Stores, Aundh, Pune"),
    (11, "To: Kalyani Distributors, Pune"),
    (11, "Payment mode: NEFT   UTR: SBINN52026120599812   Date: 05-12-2026"),
    (11, ""),
    (11, "Invoice No      Invoice Amt   TDS 194Q    Amount Paid"),
    (11, "INV-2610-140     45,000.00       45.00      44,955.00"),
    (11, "INV-2611-019     35,000.00       35.00      34,965.00"),
    (11, "INV-2611-066     20,000.00       20.00      18,480.00"),
    (11, "TOTAL           100,000.00      100.00      98,400.00"),
    (11, ""),
    (11, "TDS deducted u/s 194Q @ 0.1%. Certificate (Form 16A) to follow."),
    (11, "For Joshi Medical & General Stores - Accounts"),
]


def _pdf_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(path: Path) -> None:
    ops = ["BT", "/F1 11 Tf", "14 TL", "60 780 Td"]
    for size, line in REMITTANCE_LINES:
        ops.append(f"/F1 {size} Tf")
        ops.append(f"({_pdf_escape(line)}) Tj T*")
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))


CHIT_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="900" height="600" viewBox="0 0 900 600">
  <rect width="900" height="600" fill="#5b4636"/>
  <g transform="rotate(-3 450 300)">
    <rect x="90" y="70" width="720" height="460" fill="#fbf6e4"/>
    <g stroke="#9cc3e6" stroke-width="2">
      <line x1="90" y1="160" x2="810" y2="160"/><line x1="90" y1="230" x2="810" y2="230"/>
      <line x1="90" y1="300" x2="810" y2="300"/><line x1="90" y1="370" x2="810" y2="370"/>
      <line x1="90" y1="440" x2="810" y2="440"/>
    </g>
    <line x1="160" y1="70" x2="160" y2="530" stroke="#e59a9a" stroke-width="2"/>
    <g font-family="Noteworthy, 'Bradley Hand', 'Comic Sans MS', cursive" fill="#1d2b6b" font-size="40">
      <text x="185" y="150">New Laxmi Sup. Mkt NSK</text>
      <text x="185" y="220">Chq No. 004512  (SBI)</text>
      <text x="185" y="290">Rs. 48,500/-</text>
      <text x="185" y="360">dt. 6/12  agst Oct bill</text>
      <text x="185" y="430" font-size="34">- Sandeep</text>
    </g>
  </g>
</svg>
"""


def make_chit(png_path: Path) -> None:
    svg_path = png_path.with_suffix(".svg")
    svg_path.write_text(CHIT_SVG, encoding="utf-8")
    if shutil.which("qlmanage") is None:
        print(f"qlmanage not found; wrote {svg_path.name} only")
        return
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["qlmanage", "-t", "-s", "900", "-o", tmp, str(svg_path)],
                       check=True, capture_output=True)
        produced = Path(tmp) / (svg_path.name + ".png")
        shutil.move(str(produced), png_path)
    # Quick Look renders a square thumbnail; trim it back to the 3:2 canvas.
    if shutil.which("sips"):
        subprocess.run(["sips", "-c", "600", "900", "--cropOffset", "0", "0", str(png_path)],
                       check=True, capture_output=True)
    svg_path.unlink()


if __name__ == "__main__":
    make_pdf(INBOX / "remittance_joshi.pdf")
    make_chit(INBOX / "chit_new_laxmi.png")
    print("fixtures written to", INBOX)
