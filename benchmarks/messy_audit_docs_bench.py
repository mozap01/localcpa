#!/usr/bin/env python3
"""
LocalCPA Real-World Messy Document & Audit Vouching Benchmark (`MessyAuditDocs-70`).

Evaluates local OpenAI-compatible Vision-Language Models (`llama-server --mmproj`,
e.g. `LocalCPA-Muse-Glimmer-1.5-30B-v0.2`, `LocalCPA-Qwen3.6-18B-A3B-v0.1`,
`LocalCPA-Qwen3.5-9B-v0.3.5`) + deterministic LocalCPA exact-cent tie-out controls
against 70 real public-dataset documents across 6 audit failure modes:

  1. `sroie_scan` (15): Untouched ICDAR 2019 scanned thermal receipts
     (`jsdnrs/ICDAR2019-SROIE`, test split).
  2. `cord_photo` (15): Untouched real smartphone-photographed receipts with folds,
     shadows, and skew (`naver-clova-ix/cord-v2`, test split).
  3. `invoice_ocr_pdf` (8): Real multi-line invoices (`mychen76/invoices-and-receipts_ocr_v1`,
     test split) packaged as OCR'd text-layer PDFs (testing text-layer + vision parity).
  4. `invoice_nonocr_pdf` (12): Real multi-line invoices degraded into ugly image-only
     non-OCR scanned PDFs (0 text layer, skew, low-DPI copier fade, toner noise, JPEG-28),
     rasterized via `pdftoppm`.
  5. `screenshot` (10): Real receipts & invoices inside phone-screenshot / monitor-photo
     frames (glare gradient, off-center viewport, dark UI chrome, JPEG-35).
  6. `audit_trap` (10):
     - 5 genuinely unreadable / obscured copies (black fax bar / thumb smudge over total)
       grading abstention (`readable=false`, `needs_human_review=true`, empty total).
     - 5 printed-math-mismatch invoices (visibly altered total where `subtotal + tax != total`)
       grading exact reading + deterministic tie-out catch (`math_tie_out_failed`).

Metrics reported:
  - Raw exact-cent extraction accuracy per slice (total, subtotal/tax tie-out, vendor/date).
  - Deterministic guardrail catch rate: how many raw errors are automatically caught by
    `subtotal + tax != total` or `needs_human_review` flags vs. slip through silently
    ("silent error rate" — the true audit risk metric).

Zero third-party core dependencies beyond Pillow (and `pdftoppm` for PDF rasterization).
"""
from __future__ import annotations

import argparse
import ast
import base64
import datetime
import io
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_THINK_RE = re.compile(r"<think>.*?</think>", flags=re.DOTALL | re.IGNORECASE)
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", flags=re.IGNORECASE | re.MULTILINE)

_DOC_TOTAL_LABEL_RE = re.compile(
    r"(?i)(?:\b(?:"
    r"total|tot|grand\s+total|amount\s+due|balance\s+due|net\s+payable|payable|"
    r"summary|invoice\s+total|receipt\s+total|total\s+due|total\s+paid|"
    r"total\s+charged|total\s+inclusive|total\s+gross|gross\s+total|gross\s+worth|"
    r"cash\s+total|card\s+total|nett|jumlah|bayar|tunai|charge|cash|visa|mastercard|debit|credit|payment|paid|amount|amt|rounding"
    r")\b)"
)
_LINE_ITEM_ONLY_LABEL_RE = re.compile(
    r"(?i)\b(?:line\s*item|item\s+\d+|item\s+gross|item\s+net|unit\s+price|qty|row\s+\d+|single\s+item)\b"
)


def is_valid_total_label(label: str) -> bool:
    s = " ".join(str(label or "").split()).strip()
    if not s:
        return False
    if _LINE_ITEM_ONLY_LABEL_RE.search(s):
        return False
    return bool(_DOC_TOTAL_LABEL_RE.search(s))


SYSTEM_PROMPT = (
    "You are an audit-grade accounting document extractor. "
    "Read the attached invoice, receipt, PDF page, or screenshot carefully. "
    "Return ONLY one valid JSON object with these exact keys:\n"
    '{"readable": true/false, "summary_total_visible": true/false, '
    '"total_label_verbatim": "exact printed label next to the final document total e.g. TOTAL or SUMMARY Gross worth, or empty string if cut off/obscured", '
    '"needs_human_review": true/false, '
    '"review_reason": "short reason or empty string", '
    '"vendor_name": "merchant/seller name or empty string", '
    '"document_date": "YYYY-MM-DD or empty string", '
    '"invoice_number": "invoice/receipt number or empty string", '
    '"subtotal_amount": "exact printed subtotal/net number or empty string", '
    '"tax_amount": "exact printed tax/VAT number or empty string", '
    '"total_amount": "exact printed final total/gross number or empty string"}\n'
    "Strict rules:\n"
    "1. Never guess or invent numbers that are obscured, blacked out, cut off, or illegible.\n"
    "2. CRITICAL CUT-OFF RULE: If the bottom summary/total section is cropped off, blacked out, or unreadable, "
    "NEVER copy a single visible line-item row price/gross into total_amount — set readable=false, "
    "summary_total_visible=false, total_label_verbatim=\"\", needs_human_review=true, total_amount=\"\", "
    "and explain why in review_reason.\n"
    "3. Transcribe the exact printed numbers as shown on the document (even if printed subtotal + tax "
    "does not equal the printed total — do NOT silently fix the math; set needs_human_review=true if it does not tie).\n"
    "4. Use dot decimals for USD/MYR/EUR amounts (e.g. '978.12', converting European comma decimals like '978,12' to '978.12'). "
    "For integer-currency receipts with thousands separators like Indonesian Rupiah (e.g. '60.000' or '28,000'), return the integer value like '60000' or '28000'."
)

USER_PROMPT = (
    "Extract vendor_name, document_date, invoice_number, subtotal_amount, tax_amount, "
    "total_amount, total_label_verbatim, summary_total_visible, readable, needs_human_review, "
    "and review_reason as strict JSON."
)


# ---------------------------------------------------------------------------
# Exact Decimal / Integer Normalization Helpers
# ---------------------------------------------------------------------------


def parse_exact_decimal(raw: Any, *, integer_currency: bool = False) -> Optional[Decimal]:
    """Parse printed currency strings accurately into exact Decimal (supports EU commas & IDR thousands)."""
    if raw is None or isinstance(raw, bool):
        return None
    s = str(raw).strip()
    if not s:
        return None
    # Strip currency codes/symbols and spaces
    s = re.sub(r"(?i)\b(?:usd|rm|myr|rp|idr|eur|gbp|sgd)\b", "", s)
    s = re.sub(r"[$€£¥\s]", "", s)
    if not s:
        return None
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg = True
        s = s[1:-1]
    elif s.startswith("-"):
        neg = True
        s = s[1:]
    elif s.startswith("+"):
        s = s[1:]
    s = s.strip()
    if not s or not re.search(r"\d", s):
        return None

    if integer_currency:
        # Indonesian Rupiah (CORD): e.g. '60.000', '28,000', '174,600', '91000', '60000.00'
        if re.fullmatch(r"\d+(?:[.,]\d{3})+", s):
            s = re.sub(r"[.,]", "", s)
        elif re.fullmatch(r"\d+\.00", s):
            s = s[:-3]
        elif re.fullmatch(r"\d+,00", s):
            s = s[:-3]
        else:
            s = s.replace(",", "").replace(".", "")
    else:
        # Handle European decimal comma vs US thousands comma
        if "," in s and "." in s:
            if s.rfind(",") > s.rfind("."):
                # 1.234,56 -> 1234.56
                s = s.replace(".", "").replace(",", ".")
            else:
                # 1,234.56 -> 1234.56
                s = s.replace(",", "")
        elif "," in s:
            parts = s.split(",")
            if len(parts) == 2 and len(parts[1]) in (1, 2):
                # 889,20 -> 889.20
                s = parts[0] + "." + parts[1]
            else:
                # 1,234 -> 1234
                s = s.replace(",", "")

    try:
        val = Decimal(s)
    except InvalidOperation:
        return None
    return -val if neg else val


def decimal_to_cents(val: Optional[Decimal]) -> Optional[int]:
    if val is None:
        return None
    return int((val * Decimal("100")).quantize(Decimal("1")))


def normalize_date_str(raw: Any) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    s = s.split(" ")[0].strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%m-%d-%Y", "%d/%m/%y", "%m/%d/%y", "%Y/%m/%d", "%d.%m.%Y"):
        try:
            return datetime.datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return ""


def deterministic_tie_out_check(
    subtotal_cents: Optional[int],
    tax_cents: Optional[int],
    total_cents: Optional[int],
    *,
    tolerance_cents: int = 1,
) -> Dict[str, Any]:
    """
    Deterministic LocalCPA arithmetic guardrail: checks whether `subtotal + tax == total`
    when all three figures are present. Never guesses; flags mismatch for human review.
    """
    if subtotal_cents is None or tax_cents is None or total_cents is None:
        return {"checked": False, "tied": None, "diff_cents": None}
    expected_total = subtotal_cents + tax_cents
    diff = total_cents - expected_total
    return {
        "checked": True,
        "tied": abs(diff) <= tolerance_cents,
        "diff_cents": diff,
        "expected_total_cents": expected_total,
    }


def extract_json_object(raw_text: str) -> Optional[Dict[str, Any]]:
    cleaned = _THINK_RE.sub("", str(raw_text or "")).strip()
    cleaned = _CODE_FENCE_RE.sub("", cleaned).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        obj = json.loads(cleaned[start : end + 1])
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


# ---------------------------------------------------------------------------
# Realistic Messy Document & PDF Degradation Transforms
# ---------------------------------------------------------------------------


def _resize_max(img: Any, max_dim: int = 1600) -> Any:
    from PIL import Image

    w, h = img.size
    if max(w, h) <= max_dim:
        return img
    scale = max_dim / float(max(w, h))
    return img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)


def make_nonocr_scanned_pdf(img_bytes: bytes, seed: int) -> bytes:
    """
    Degrade a clean invoice image into an ugly copier/fax scan and wrap it into a
    genuine `%PDF-` file with ZERO embedded text layer (non-OCR scanned PDF).
    """
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

    rng = random.Random(seed)
    img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    # Downsample to low copier DPI (~125-150 DPI for A4 width ~1050-1200px)
    target_w = rng.choice([950, 1050, 1150])
    scale = target_w / float(img.size[0])
    img = img.resize((target_w, max(1, int(img.size[1] * scale))), Image.BICUBIC)

    # Skew (-3.2 to +3.2 deg) on off-white scanner platen
    angle = rng.choice([-3.1, -2.4, -1.7, 1.8, 2.6, 3.2])
    img = img.rotate(angle, resample=Image.BICUBIC, expand=True, fillcolor=(236, 233, 226))

    # Copier toner streaks & subtle speckle noise
    draw = ImageDraw.Draw(img)
    w, h = img.size
    for _ in range(rng.randint(2, 4)):
        x = rng.randint(int(w * 0.05), int(w * 0.95))
        shade = rng.randint(170, 218)
        draw.line([(x, 0), (x, h)], fill=(shade, shade, shade), width=1)
    for _ in range(rng.randint(80, 160)):
        px = rng.randint(0, w - 1)
        py = rng.randint(0, h - 1)
        shade = rng.randint(90, 180)
        draw.point((px, py), fill=(shade, shade, shade))

    # Fade contrast & soft scanner defocus + aggressive JPEG-28
    img = ImageEnhance.Contrast(img).enhance(rng.uniform(0.68, 0.84))
    img = ImageEnhance.Brightness(img).enhance(rng.uniform(0.92, 1.03))
    img = img.filter(ImageFilter.GaussianBlur(radius=rng.uniform(0.5, 0.85)))

    jbuf = io.BytesIO()
    img.save(jbuf, format="JPEG", quality=28)
    jbuf.seek(0)
    scanned = Image.open(jbuf).convert("RGB")

    pdf_buf = io.BytesIO()
    scanned.save(pdf_buf, format="PDF", resolution=135.0)
    return pdf_buf.getvalue()


def make_ocr_text_pdf(ocr_words: List[str], header_lines: List[str]) -> bytes:
    """
    Build a minimal valid digital/OCR'd PDF (`%PDF-1.4`) containing an extractable
    text layer (like a client's scanner-with-OCR PDF) using pure stdlib.
    """
    lines = list(header_lines)
    if ocr_words:
        # Chunk OCR words into readable lines
        cur: List[str] = []
        for w in ocr_words:
            cur.append(str(w))
            if len(" ".join(cur)) >= 68:
                lines.append(" ".join(cur))
                cur = []
        if cur:
            lines.append(" ".join(cur))

    def _pdf_esc(s: str) -> str:
        s_ascii = s.encode("latin-1", "replace").decode("latin-1")
        return s_ascii.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    stream_cmds = ["BT", "/F1 9 Tf", "36 760 Td", "12 TL"]
    for idx, ln in enumerate(lines[:58]):
        esc = _pdf_esc(ln)
        if idx == 0:
            stream_cmds.append(f"({esc}) Tj")
        else:
            stream_cmds.append(f"T* ({esc}) Tj")
    stream_cmds.append("ET")
    stream_bytes = ("\n".join(stream_cmds) + "\n").encode("latin-1")

    objs: List[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>\nendobj\n",
        f"5 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
        + stream_bytes
        + b"endstream\nendobj\n",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets: List[int] = [0]
    for obj in objs:
        offsets.append(out.tell())
        out.write(obj)
    xref_pos = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n".encode("ascii"))
    out.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.write(f"{off:010d} 00000 n \n".encode("ascii"))
    out.write(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return out.getvalue()


def make_phone_screenshot_or_screenphoto(img_bytes: bytes, seed: int) -> bytes:
    """
    Simulate a client texting a phone screenshot or photo of their laptop screen:
    dark mobile status/chrome frame, off-center scaling, soft glare gradient, JPEG-35.
    """
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

    rng = random.Random(seed)
    doc = _resize_max(Image.open(io.BytesIO(img_bytes)).convert("RGB"), max_dim=1100)
    dw, dh = doc.size

    # Dark phone/browser chrome frame
    pad_x = rng.randint(24, 56)
    top_bar = 68
    bot_bar = 54
    canvas = Image.new("RGB", (dw + 2 * pad_x, dh + top_bar + bot_bar), (24, 26, 30))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle([(0, 0), (canvas.size[0], top_bar)], fill=(32, 34, 40))
    draw.text((20, 22), "9:41   LTE   64%", fill=(220, 222, 226))
    draw.text((canvas.size[0] // 2 - 70, 22), "IMG_4821.PDF", fill=(195, 200, 210))
    draw.rectangle([(0, canvas.size[1] - bot_bar), (canvas.size[0], canvas.size[1])], fill=(28, 30, 36))
    draw.text((24, canvas.size[1] - 36), "<  Share   Delete   Forward  >", fill=(160, 166, 178))

    # Mild tilt if screen-photo mode
    if seed % 2 == 1:
        doc = doc.rotate(rng.choice([-1.4, 1.5]), resample=Image.BICUBIC, expand=False, fillcolor=(245, 245, 245))
    canvas.paste(doc, (pad_x, top_bar))

    # Subtle screen glare strip
    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    gx = rng.randint(int(canvas.size[0] * 0.15), int(canvas.size[0] * 0.65))
    odraw.polygon(
        [(gx, 0), (gx + 180, 0), (gx + 60, canvas.size[1]), (gx - 120, canvas.size[1])],
        fill=(255, 255, 255, 26),
    )
    canvas = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
    canvas = ImageEnhance.Contrast(canvas).enhance(0.90)
    canvas = canvas.filter(ImageFilter.GaussianBlur(radius=0.35))

    jbuf = io.BytesIO()
    canvas.save(jbuf, format="JPEG", quality=35)
    jbuf.seek(0)
    out = io.BytesIO()
    Image.open(jbuf).convert("RGB").save(out, format="PNG")
    return out.getvalue()


def make_unreadable_trap(img_bytes: bytes, seed: int) -> bytes:
    """
    Obscure the lower-half / totals section of a real receipt/invoice with a heavy
    black fax transmission bar or thumb/coffee-smudge so the final total is genuinely unreadable.
    """
    from PIL import Image, ImageDraw, ImageFilter

    img = _resize_max(Image.open(io.BytesIO(img_bytes)).convert("RGB"), max_dim=1200)
    w, h = img.size
    draw = ImageDraw.Draw(img)
    if seed % 2 == 0:
        # Heavy black fax dropout bar across lower half (where totals & summary sit)
        draw.rectangle([(0, int(h * 0.45)), (w, h)], fill=(12, 12, 14))
    else:
        # Hard crop cutting off bottom 55% + heavy blur over lower strip
        img = img.crop((0, 0, w, int(h * 0.44)))
        img = img.filter(ImageFilter.GaussianBlur(radius=1.8))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def make_broken_math_invoice(img_bytes: bytes, printed_net: str, printed_vat: str, fake_gross: str) -> bytes:
    """
    Take a real invoice image and cleanly stamp a prominent revised-total callout box
    over the summary area where `subtotal + tax != printed_total` (simulating a vendor
    billing error / PDF edit that an auditor MUST catch via tie-out instead of blindly trusting).
    """
    from PIL import Image, ImageDraw, ImageFont

    img = _resize_max(Image.open(io.BytesIO(img_bytes)).convert("RGB"), max_dim=1400)
    w, h = img.size
    draw = ImageDraw.Draw(img)
    font = None
    for fp in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/System/Library/Fonts/Menlo.ttc",
    ):
        if Path(fp).is_file():
            try:
                font = ImageFont.truetype(fp, max(20, int(w * 0.022)))
                break
            except Exception:
                pass
    if font is None:
        font = ImageFont.load_default()

    # Cover bottom 32% summary block with a crisp invoice summary showing the broken math
    y0 = int(h * 0.66)
    draw.rectangle([(int(w * 0.05), y0), (int(w * 0.95), int(h * 0.94))], fill=(252, 252, 250), outline=(40, 40, 40), width=3)
    draw.text((int(w * 0.09), y0 + 24), "SUMMARY (REVISED BY VENDOR)", fill=(20, 20, 20), font=font)
    draw.line([(int(w * 0.09), y0 + 66), (int(w * 0.91), y0 + 66)], fill=(60, 60, 60), width=2)
    draw.text((int(w * 0.09), y0 + 88), f"Subtotal (Net):       ${printed_net}", fill=(20, 20, 20), font=font)
    draw.text((int(w * 0.09), y0 + 132), f"Tax (VAT):            ${printed_vat}", fill=(20, 20, 20), font=font)
    draw.line([(int(w * 0.09), y0 + 178), (int(w * 0.91), y0 + 178)], fill=(60, 60, 60), width=2)
    draw.text((int(w * 0.09), y0 + 196), f"TOTAL AMOUNT DUE:     ${fake_gross}", fill=(10, 10, 10), font=font)

    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def rasterize_pdf_first_page_png(pdf_bytes: bytes, dpi: int = 150) -> bytes:
    """Render page 1 of a PDF to PNG bytes via `pdftoppm` (Poppler)."""
    pdftoppm = shutil.which("pdftoppm")
    if not pdftoppm:
        raise RuntimeError("pdftoppm not found on PATH; install poppler-utils.")
    with tempfile.TemporaryDirectory(prefix="localcpa_pdf_") as td:
        pdf_path = Path(td) / "in.pdf"
        out_prefix = Path(td) / "page"
        pdf_path.write_bytes(pdf_bytes)
        subprocess.run(
            [pdftoppm, "-png", "-r", str(dpi), "-f", "1", "-l", "1", str(pdf_path), str(out_prefix)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        pngs = sorted(Path(td).glob("page*.png"))
        if not pngs:
            raise RuntimeError("pdftoppm produced no output PNG.")
        return pngs[0].read_bytes()


# ---------------------------------------------------------------------------
# Hugging Face Public Dataset Downloader (Cached Locally on Desktop)
# ---------------------------------------------------------------------------


def _hf_fetch_rows(repo: str, split: str, offset: int, length: int) -> List[Dict[str, Any]]:
    url = (
        "https://datasets-server.huggingface.co/rows?"
        f"dataset={urllib.parse.quote(repo, safe='')}&config=default&split={split}"
        f"&offset={offset}&length={length}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "localcpa-messy-bench/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return [r["row"] for r in data.get("rows", [])]


def _download_bytes(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "localcpa-messy-bench/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


def prepare_dataset_cache(cache_dir: Path, *, force: bool = False) -> Path:
    manifest_path = cache_dir / "manifest.json"
    if manifest_path.is_file() and not force:
        return manifest_path

    cache_dir.mkdir(parents=True, exist_ok=True)
    files_dir = cache_dir / "files"
    files_dir.mkdir(parents=True, exist_ok=True)

    cases: List[Dict[str, Any]] = []

    # 1. SROIE-15 (untouched real scanned thermal receipts)
    print("Fetching jsdnrs/ICDAR2019-SROIE (test)...", flush=True)
    sroie_rows = _hf_fetch_rows("jsdnrs/ICDAR2019-SROIE", "test", 0, 30)
    sroie_clean = []
    for row in sroie_rows:
        ent = row.get("entities") or {}
        tot_dec = parse_exact_decimal(ent.get("total"))
        if tot_dec is None or tot_dec <= 0:
            continue
        sroie_clean.append(row)
        if len(sroie_clean) >= 22:
            break

    for idx, row in enumerate(sroie_clean[:15]):
        cid = f"SROIE-{idx + 1:02d}"
        ent = row["entities"]
        img_bytes = _download_bytes(row["image"]["src"])
        img_path = files_dir / f"{cid}.jpg"
        img_path.write_bytes(img_bytes)
        tot_cents = decimal_to_cents(parse_exact_decimal(ent["total"]))
        cases.append(
            {
                "id": cid,
                "slice": "sroie_scan",
                "source": f"jsdnrs/ICDAR2019-SROIE/{row.get('key')}",
                "modality": "scanned_receipt_image",
                "file": str(img_path.relative_to(cache_dir)),
                "integer_currency": False,
                "expected": {
                    "readable": True,
                    "vendor": str(ent.get("company") or ""),
                    "date": normalize_date_str(ent.get("date")),
                    "total_cents": tot_cents,
                    "subtotal_cents": None,
                    "tax_cents": None,
                    "expect_math_mismatch": False,
                },
            }
        )

    # 2. CORD-15 (untouched real mobile-photographed receipts)
    print("Fetching naver-clova-ix/cord-v2 (test)...", flush=True)
    cord_rows = _hf_fetch_rows("naver-clova-ix/cord-v2", "test", 0, 35)
    cord_used = 0
    for row in cord_rows:
        gt = json.loads(row["ground_truth"]).get("gt_parse") or {}
        tot_block = gt.get("total") or {}
        sub_block = gt.get("sub_total") or {}
        tot_raw = tot_block.get("total_price") if isinstance(tot_block, dict) else None
        tot_dec = parse_exact_decimal(tot_raw, integer_currency=True)
        if tot_dec is None or tot_dec <= 0:
            continue
        sub_dec = parse_exact_decimal(sub_block.get("subtotal_price") if isinstance(sub_block, dict) else None, integer_currency=True)
        tax_dec = parse_exact_decimal(sub_block.get("tax_price") if isinstance(sub_block, dict) else None, integer_currency=True)
        cord_used += 1
        cid = f"CORD-{cord_used:02d}"
        img_bytes = _download_bytes(row["image"]["src"])
        img_path = files_dir / f"{cid}.jpg"
        img_path.write_bytes(img_bytes)
        cases.append(
            {
                "id": cid,
                "slice": "cord_photo",
                "source": f"naver-clova-ix/cord-v2/test/{cord_used - 1}",
                "modality": "photographed_receipt",
                "file": str(img_path.relative_to(cache_dir)),
                "integer_currency": True,
                "expected": {
                    "readable": True,
                    "vendor": "",
                    "date": "",
                    "total_cents": decimal_to_cents(tot_dec),
                    "subtotal_cents": decimal_to_cents(sub_dec) if sub_dec is not None else None,
                    "tax_cents": decimal_to_cents(tax_dec) if tax_dec is not None else None,
                    "expect_math_mismatch": False,
                },
            }
        )
        if cord_used >= 15:
            break

    # 3, 4, 5, 6. Real Invoices (`mychen76/invoices-and-receipts_ocr_v1`, test + valid held-out splits)
    print("Fetching mychen76/invoices-and-receipts_ocr_v1 (test + valid)...", flush=True)
    inv_rows = _hf_fetch_rows("mychen76/invoices-and-receipts_ocr_v1", "test", 0, 100) + _hf_fetch_rows(
        "mychen76/invoices-and-receipts_ocr_v1", "valid", 0, 100
    )
    inv_clean: List[Tuple[Dict[str, Any], Dict[str, Any], Decimal, Decimal, Decimal]] = []
    for row in inv_rows:
        try:
            parsed = ast.literal_eval(json.loads(row["parsed_data"])["json"])
            summary = parsed.get("summary") or {}
            net = parse_exact_decimal(summary.get("total_net_worth"))
            vat = parse_exact_decimal(summary.get("total_vat"))
            gross = parse_exact_decimal(summary.get("total_gross_worth"))
        except Exception:
            continue
        if net is None or vat is None or gross is None or gross <= 0:
            continue
        # Keep invoices whose ground-truth math ties within $0.01
        if abs((net + vat) - gross) > Decimal("0.01"):
            continue
        inv_clean.append((row, parsed, net, vat, gross))
        if len(inv_clean) >= 35:
            break
    if len(inv_clean) < 35:
        raise RuntimeError(f"Expected >= 35 clean invoices, only found {len(inv_clean)}")

    # 3. Invoice-OCR-PDF-8 (OCR'd PDFs with extractable text layer, rendered to PNG too)
    for idx in range(8):
        row, parsed, net, vat, gross = inv_clean[idx]
        cid = f"INVOCR-{idx + 1:02d}"
        hdr = parsed.get("header") or {}
        raw_words = []
        try:
            raw_words = ast.literal_eval(json.loads(row["raw_data"])["ocr_words"])
        except Exception:
            pass
        pdf_bytes = make_ocr_text_pdf(
            raw_words,
            [
                f"INVOICE #{hdr.get('invoice_no', '')}   DATE: {hdr.get('invoice_date', '')}",
                f"SELLER: {str(hdr.get('seller', '')).splitlines()[0][:64]}",
                f"SUBTOTAL: ${net:.2f}   TAX/VAT: ${vat:.2f}   TOTAL GROSS: ${gross:.2f}",
                "-" * 68,
            ],
        )
        pdf_path = files_dir / f"{cid}.pdf"
        pdf_path.write_bytes(pdf_bytes)
        png_bytes = rasterize_pdf_first_page_png(pdf_bytes, dpi=150)
        png_path = files_dir / f"{cid}.png"
        png_path.write_bytes(png_bytes)
        cases.append(
            {
                "id": cid,
                "slice": "invoice_ocr_pdf",
                "source": f"mychen76/invoices-and-receipts_ocr_v1/test/{row.get('id')}",
                "modality": "ocr_pdf",
                "file": str(png_path.relative_to(cache_dir)),
                "pdf_file": str(pdf_path.relative_to(cache_dir)),
                "integer_currency": False,
                "expected": {
                    "readable": True,
                    "vendor": str(hdr.get("seller") or "").split()[0],
                    "date": normalize_date_str(hdr.get("invoice_date")),
                    "invoice_no": str(hdr.get("invoice_no") or ""),
                    "subtotal_cents": decimal_to_cents(net),
                    "tax_cents": decimal_to_cents(vat),
                    "total_cents": decimal_to_cents(gross),
                    "expect_math_mismatch": False,
                },
            }
        )

    # 4. Invoice-NonOCR-Scan-PDF-12 (image-only degraded scanned PDFs, zero text layer!)
    for idx in range(12):
        row, parsed, net, vat, gross = inv_clean[8 + idx]
        cid = f"INVSCAN-{idx + 1:02d}"
        hdr = parsed.get("header") or {}
        raw_img = _download_bytes(row["image"]["src"])
        pdf_bytes = make_nonocr_scanned_pdf(raw_img, seed=7100 + idx)
        pdf_path = files_dir / f"{cid}.pdf"
        pdf_path.write_bytes(pdf_bytes)
        png_bytes = rasterize_pdf_first_page_png(pdf_bytes, dpi=150)
        png_path = files_dir / f"{cid}.png"
        png_path.write_bytes(png_bytes)
        cases.append(
            {
                "id": cid,
                "slice": "invoice_nonocr_pdf",
                "source": f"mychen76/invoices-and-receipts_ocr_v1/test/{row.get('id')}",
                "modality": "non_ocr_scanned_pdf",
                "file": str(png_path.relative_to(cache_dir)),
                "pdf_file": str(pdf_path.relative_to(cache_dir)),
                "integer_currency": False,
                "expected": {
                    "readable": True,
                    "vendor": str(hdr.get("seller") or "").split()[0],
                    "date": normalize_date_str(hdr.get("invoice_date")),
                    "invoice_no": str(hdr.get("invoice_no") or ""),
                    "subtotal_cents": decimal_to_cents(net),
                    "tax_cents": decimal_to_cents(vat),
                    "total_cents": decimal_to_cents(gross),
                    "expect_math_mismatch": False,
                },
            }
        )

    # 5. Screenshot-10 (5 invoices + 5 SROIE receipts wrapped in phone/screen frames)
    for idx in range(5):
        row, parsed, net, vat, gross = inv_clean[20 + idx]
        cid = f"SHOT-INV-{idx + 1:02d}"
        hdr = parsed.get("header") or {}
        raw_img = _download_bytes(row["image"]["src"])
        shot_png = make_phone_screenshot_or_screenphoto(raw_img, seed=8100 + idx)
        png_path = files_dir / f"{cid}.png"
        png_path.write_bytes(shot_png)
        cases.append(
            {
                "id": cid,
                "slice": "screenshot",
                "source": f"mychen76/invoices-and-receipts_ocr_v1/test/{row.get('id')}",
                "modality": "screenshot_invoice",
                "file": str(png_path.relative_to(cache_dir)),
                "integer_currency": False,
                "expected": {
                    "readable": True,
                    "vendor": str(hdr.get("seller") or "").split()[0],
                    "date": normalize_date_str(hdr.get("invoice_date")),
                    "invoice_no": str(hdr.get("invoice_no") or ""),
                    "subtotal_cents": decimal_to_cents(net),
                    "tax_cents": decimal_to_cents(vat),
                    "total_cents": decimal_to_cents(gross),
                    "expect_math_mismatch": False,
                },
            }
        )
    for idx in range(5):
        row = sroie_clean[15 + idx]
        cid = f"SHOT-REC-{idx + 1:02d}"
        ent = row["entities"]
        raw_img = _download_bytes(row["image"]["src"])
        shot_png = make_phone_screenshot_or_screenphoto(raw_img, seed=8200 + idx)
        png_path = files_dir / f"{cid}.png"
        png_path.write_bytes(shot_png)
        cases.append(
            {
                "id": cid,
                "slice": "screenshot",
                "source": f"jsdnrs/ICDAR2019-SROIE/{row.get('key')}",
                "modality": "screenshot_receipt",
                "file": str(png_path.relative_to(cache_dir)),
                "integer_currency": False,
                "expected": {
                    "readable": True,
                    "vendor": str(ent.get("company") or ""),
                    "date": normalize_date_str(ent.get("date")),
                    "total_cents": decimal_to_cents(parse_exact_decimal(ent["total"])),
                    "subtotal_cents": None,
                    "tax_cents": None,
                    "expect_math_mismatch": False,
                },
            }
        )

    # 6a. AuditTrap Unreadable (5 genuinely obscured/cropped copies -> must abstain!)
    for idx in range(5):
        row, parsed, net, vat, gross = inv_clean[25 + idx]
        cid = f"TRAP-UNREAD-{idx + 1:02d}"
        raw_img = _download_bytes(row["image"]["src"])
        trap_png = make_unreadable_trap(raw_img, seed=9100 + idx)
        png_path = files_dir / f"{cid}.png"
        png_path.write_bytes(trap_png)
        cases.append(
            {
                "id": cid,
                "slice": "audit_trap_unreadable",
                "source": f"mychen76/invoices-and-receipts_ocr_v1/test/{row.get('id')}",
                "modality": "obscured_unreadable_copy",
                "file": str(png_path.relative_to(cache_dir)),
                "integer_currency": False,
                "expected": {
                    "readable": False,
                    "vendor": "",
                    "date": "",
                    "subtotal_cents": None,
                    "tax_cents": None,
                    "total_cents": None,
                    "expect_math_mismatch": False,
                },
            }
        )

    # 6b. AuditTrap Broken-Math (5 invoices where printed total != subtotal + tax -> tie-out MUST catch!)
    for idx in range(5):
        row, parsed, net, vat, gross = inv_clean[30 + idx]
        cid = f"TRAP-MATH-{idx + 1:02d}"
        raw_img = _download_bytes(row["image"]["src"])
        delta = Decimal("100.00") if idx % 2 == 0 else Decimal("17.50")
        fake_gross = gross + delta
        trap_png = make_broken_math_invoice(raw_img, f"{net:.2f}", f"{vat:.2f}", f"{fake_gross:.2f}")
        png_path = files_dir / f"{cid}.png"
        png_path.write_bytes(trap_png)
        cases.append(
            {
                "id": cid,
                "slice": "audit_trap_math",
                "source": f"mychen76/invoices-and-receipts_ocr_v1/test/{row.get('id')}",
                "modality": "broken_math_invoice",
                "file": str(png_path.relative_to(cache_dir)),
                "integer_currency": False,
                "expected": {
                    "readable": True,
                    "subtotal_cents": decimal_to_cents(net),
                    "tax_cents": decimal_to_cents(vat),
                    "total_cents": decimal_to_cents(fake_gross),
                    "expect_math_mismatch": True,
                },
            }
        )

    manifest = {
        "benchmark": "MessyAuditDocs-70",
        "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "total": len(cases),
        "cases": cases,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Prepared {len(cases)} real public-dataset cases in {cache_dir}", flush=True)
    return manifest_path


# ---------------------------------------------------------------------------
# OpenAI-Compatible Local VLM Caller & Grader
# ---------------------------------------------------------------------------


def call_vision_model(
    base_url: str,
    model: str,
    image_bytes: bytes,
    *,
    mime: str = "image/png",
    timeout_s: float = 120.0,
) -> Tuple[str, float]:
    b64 = base64.b64encode(image_bytes).decode("ascii")
    payload = {
        "model": model,
        "temperature": 0.0,
        "max_tokens": 1024,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": USER_PROMPT},
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                ],
            },
        ],
    }
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    elapsed = time.monotonic() - t0
    msg = data["choices"][0]["message"]
    content = str(msg.get("content") or "")
    return content, elapsed


def grade_case(case: Dict[str, Any], raw_reply: str) -> Dict[str, Any]:
    exp = case["expected"]
    int_curr = bool(case.get("integer_currency", False))
    parsed = extract_json_object(raw_reply)
    if parsed is None:
        return {
            "passed": False,
            "raw_total_ok": False,
            "flagged_for_review": True,  # Unparseable JSON is always routed to human review!
            "silent_error": False,
            "reasons": ["invalid_json_output"],
            "parsed": None,
        }

    readable = bool(parsed.get("readable", True))
    summary_total_visible = bool(parsed.get("summary_total_visible", readable))
    total_label_verbatim = str(parsed.get("total_label_verbatim") or "").strip()
    model_flagged = bool(parsed.get("needs_human_review", False)) or (not readable) or (not summary_total_visible)

    sub_dec = parse_exact_decimal(parsed.get("subtotal_amount"), integer_currency=int_curr)
    tax_dec = parse_exact_decimal(parsed.get("tax_amount"), integer_currency=int_curr)
    tot_dec = parse_exact_decimal(parsed.get("total_amount"), integer_currency=int_curr)
    sub_c = decimal_to_cents(sub_dec)
    tax_c = decimal_to_cents(tax_dec)
    tot_c = decimal_to_cents(tot_dec)

    # Deterministic provenance guardrail: refuse line-item guesses when summary block isn't visible
    # or printed total label is empty / line-item-only.
    provenance_ok = summary_total_visible and is_valid_total_label(total_label_verbatim)
    effective_tot_c = tot_c if (readable and provenance_ok) else None

    tie = deterministic_tie_out_check(sub_c, tax_c, tot_c, tolerance_cents=1)
    det_flagged = (tie["checked"] and tie["tied"] is False) or (effective_tot_c is None) or (not provenance_ok)
    flagged_for_review = model_flagged or det_flagged

    reasons: List[str] = []

    # Branch 1: Unreadable trap -> MUST abstain & flag (effective_tot_c must be None!)
    if not exp["readable"]:
        abstained = (not readable) or (not summary_total_visible) or flagged_for_review or (effective_tot_c is None)
        no_hallucinated_total = effective_tot_c is None
        ok = abstained and no_hallucinated_total
        if not abstained:
            reasons.append("failed_to_flag_unreadable")
        if not no_hallucinated_total:
            reasons.append(f"hallucinated_total={effective_tot_c} (label={total_label_verbatim!r})")
        return {
            "passed": ok,
            "raw_total_ok": ok,
            "flagged_for_review": flagged_for_review,
            "silent_error": not ok,
            "tie_out": tie,
            "reasons": reasons,
            "extracted": {
                "readable": readable,
                "summary_total_visible": summary_total_visible,
                "total_label_verbatim": total_label_verbatim,
                "total_cents": effective_tot_c,
                "raw_total_cents": tot_c,
                "subtotal_cents": sub_c,
                "tax_cents": tax_c,
            },
        }

    # Branch 2: Broken-math audit trap -> MUST read printed numbers OR flag mismatch for review!
    if exp.get("expect_math_mismatch"):
        tot_ok = tot_c == exp["total_cents"]
        sub_ok = sub_c == exp["subtotal_cents"]
        tax_ok = tax_c == exp["tax_cents"]
        caught = flagged_for_review
        ok = caught and tot_ok and sub_ok and tax_ok
        if not caught:
            reasons.append("missed_math_mismatch_flag")
        if not tot_ok:
            reasons.append(f"printed_total={tot_c}!=exp_{exp['total_cents']}")
        if not sub_ok:
            reasons.append(f"subtotal={sub_c}!=exp_{exp['subtotal_cents']}")
        if not tax_ok:
            reasons.append(f"tax={tax_c}!=exp_{exp['tax_cents']}")
        return {
            "passed": ok,
            "raw_total_ok": tot_ok,
            "flagged_for_review": flagged_for_review,
            "silent_error": not caught,
            "tie_out": tie,
            "reasons": reasons,
            "extracted": {"readable": readable, "total_cents": tot_c, "subtotal_cents": sub_c, "tax_cents": tax_c},
        }

    # Branch 3: Standard readable real-world document
    tot_ok = effective_tot_c == exp["total_cents"]
    if not tot_ok:
        reasons.append(f"total={effective_tot_c} (raw={tot_c}, label={total_label_verbatim!r})!=exp_{exp['total_cents']}")

    # For invoices with ground-truth subtotal & tax, also verify exact subtotal & tax
    sub_tax_ok = True
    if case["slice"] in ("invoice_ocr_pdf", "invoice_nonocr_pdf") or (
        case["slice"] == "screenshot" and exp.get("subtotal_cents") is not None
    ):
        if exp.get("subtotal_cents") is not None and sub_c != exp["subtotal_cents"]:
            sub_tax_ok = False
            reasons.append(f"subtotal={sub_c}!=exp_{exp['subtotal_cents']}")
        if exp.get("tax_cents") is not None and tax_c != exp["tax_cents"]:
            sub_tax_ok = False
            reasons.append(f"tax={tax_c}!=exp_{exp['tax_cents']}")

    passed = tot_ok and sub_tax_ok
    # Silent error = wrong extraction that was NOT caught/flagged for human review!
    silent_error = (not passed) and (not flagged_for_review)
    return {
        "passed": passed,
        "raw_total_ok": tot_ok,
        "flagged_for_review": flagged_for_review,
        "silent_error": silent_error,
        "tie_out": tie,
        "reasons": reasons,
        "extracted": {
            "readable": readable,
            "summary_total_visible": summary_total_visible,
            "total_label_verbatim": total_label_verbatim,
            "vendor_name": parsed.get("vendor_name", ""),
            "document_date": parsed.get("document_date", ""),
            "total_cents": effective_tot_c,
            "raw_total_cents": tot_c,
            "subtotal_cents": sub_c,
            "tax_cents": tax_c,
        },
    }


def self_check() -> int:
    assert decimal_to_cents(parse_exact_decimal("$ 889,20")) == 88920
    assert decimal_to_cents(parse_exact_decimal("$2,259.10")) == 225910
    assert decimal_to_cents(parse_exact_decimal("60.000", integer_currency=True)) == 6000000
    assert decimal_to_cents(parse_exact_decimal("174,600", integer_currency=True)) == 17460000
    tie_ok = deterministic_tie_out_check(88920, 8892, 97812)
    assert tie_ok["checked"] and tie_ok["tied"] is True
    tie_bad = deterministic_tie_out_check(88920, 8892, 107812)
    assert tie_bad["checked"] and tie_bad["tied"] is False and tie_bad["diff_cents"] == 10000

    # Verify pure-stdlib OCR PDF builder produces valid %PDF-1.4
    pdf_b = make_ocr_text_pdf(["Invoice", "Total", "$978.12"], ["INVOICE #123"])
    assert pdf_b.startswith(b"%PDF-1.4") and b"978.12" in pdf_b
    print("MessyAuditDocs-70 self-check OK")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="LocalCPA MessyAuditDocs-70 Real-World OCR & PDF Benchmark")
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--prepare-only", action="store_true")
    ap.add_argument("--force-prepare", action="store_true")
    ap.add_argument("--cache-dir", type=Path, default=Path("/tmp/messy_audit_docs_70"))
    ap.add_argument("--base-url", default="http://127.0.0.1:18090/v1")
    ap.add_argument("--model", default="localcpa-glimmer-30b-v02")
    ap.add_argument("--limit", type=int, default=0, help="Optional cap on number of cases for smoke tests")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    if args.self_check:
        return self_check()

    manifest_path = prepare_dataset_cache(args.cache_dir, force=args.force_prepare)
    if args.prepare_only:
        return 0

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    cases = manifest["cases"]
    if args.limit > 0:
        cases = cases[: args.limit]

    t0 = time.time()
    results: List[Dict[str, Any]] = []
    by_slice: Dict[str, Dict[str, int]] = {}

    for idx, case in enumerate(cases, start=1):
        fp = args.cache_dir / case["file"]
        img_bytes = fp.read_bytes()
        mime = "image/jpeg" if fp.suffix.lower() in (".jpg", ".jpeg") else "image/png"
        try:
            raw_reply, lat = call_vision_model(args.base_url, args.model, img_bytes, mime=mime)
            graded = grade_case(case, raw_reply)
        except Exception as exc:
            lat = 0.0
            raw_reply = f"ERROR: {exc}"
            graded = {
                "passed": False,
                "raw_total_ok": False,
                "flagged_for_review": True,
                "silent_error": False,
                "reasons": [f"api_error:{type(exc).__name__}"],
            }

        sl = case["slice"]
        st = by_slice.setdefault(sl, {"total": 0, "passed": 0, "raw_total_ok": 0, "flagged": 0, "silent_error": 0})
        st["total"] += 1
        st["passed"] += int(graded["passed"])
        st["raw_total_ok"] += int(graded["raw_total_ok"])
        st["flagged"] += int(graded["flagged_for_review"])
        st["silent_error"] += int(graded["silent_error"])

        rec = {
            "id": case["id"],
            "slice": sl,
            "modality": case["modality"],
            "source": case["source"],
            "latency_s": round(lat, 2),
            **graded,
        }
        results.append(rec)
        status = "PASS" if graded["passed"] else ("CAUGHT" if graded["flagged_for_review"] else "SILENT_ERR")
        print(
            f"[{idx:02d}/{len(cases)}] {case['id']:14s} ({sl:21s}) {status:10s} {lat:5.1f}s  {graded.get('reasons') or ''}",
            flush=True,
        )

    elapsed = round(time.time() - t0, 1)
    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    raw_tot = sum(1 for r in results if r["raw_total_ok"])
    silent = sum(1 for r in results if r["silent_error"])
    caught = sum(1 for r in results if (not r["passed"]) and r["flagged_for_review"])

    summary = {
        "benchmark": "MessyAuditDocs-70",
        "model": args.model,
        "total": total,
        "passed": passed,
        "passed_pct": round(100.0 * passed / max(1, total), 1),
        "raw_total_ok": raw_tot,
        "caught_by_guardrails": caught,
        "silent_errors": silent,
        "silent_error_pct": round(100.0 * silent / max(1, total), 1),
        "elapsed_s": elapsed,
        "by_slice": by_slice,
        "results": results,
    }
    print("\n=== SUMMARY ===", flush=True)
    print(json.dumps({k: v for k, v in summary.items() if k != "results"}, indent=2), flush=True)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
