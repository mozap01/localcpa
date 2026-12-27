#!/usr/bin/env python3
"""
LocalCPA Offline Vision / OCR Benchmark (`VisionOCR-12`, N = 12, 100% Synthetic Zero-PII).

Renders 12 synthetic accounting source documents to PNG images (via Pillow) and evaluates
an OpenAI-compatible local multimodal endpoint (`llama-server --mmproj` with `Qwen3.5-9B`)
on exact-cent extraction & tie-out into LocalCPA JSON schemas:
  - 4 itemized hardware / restaurant / office receipts (exact subtotal, tax, tip, total, date, vendor)
  - 3 Form W-9 excerpts (entity name, federal tax classification LLC/C-Corp/S-Corp, synthetic TIN, 1099-NEC exempt flag)
  - 3 Form 1099-NEC / 2026 Form 1099-DA slips (payer/broker, recipient, exact box dollar figures)
  - 2 multi-row bank statement pages (opening balance, 4 signed transactions, closing balance, exact $0.00 tie-out)
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import re
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple

_THINK_RE = re.compile(r"<think>.*?</think>", flags=re.DOTALL | re.IGNORECASE)

CASES: List[Dict[str, Any]] = [
    {
        "id": "VIS-REC-01",
        "kind": "receipt",
        "title": "CASCADE LUMBER & SUPPLY",
        "lines": [
            "412 Industrial Way, Spokane WA",
            "Date: 2026-03-14   Receipt #: CL-88412",
            "----------------------------------------",
            "2x4 Kiln-Dried Studs (40)       $184.00",
            "3/4 in Plywood Sheets (8)       $392.40",
            "Deck Screws 5lb Box              $34.60",
            "----------------------------------------",
            "Subtotal:                       $611.00",
            "Sales Tax (8.9%):                $54.38",
            "TOTAL PAID (VISA *4419):        $665.38",
        ],
        "prompt": 'Extract this receipt into strict JSON: {"vendor": str, "date": "YYYY-MM-DD", "subtotal_cents": int, "tax_cents": int, "total_cents": int}. Return JSON only.',
        "expected": {"vendor_sub": "cascade lumber", "date": "2026-03-14", "subtotal_cents": 61100, "tax_cents": 5438, "total_cents": 66538},
    },
    {
        "id": "VIS-REC-02",
        "kind": "receipt",
        "title": "HARBOR BISTRO & GRILL",
        "lines": [
            "Client Business Lunch - 3 Guests",
            "Date: 2026-05-22   Check #: 1049",
            "----------------------------------------",
            "Grilled Salmon Entree            $34.50",
            "Steak Frites                     $42.00",
            "Caesar Salad + Chicken           $23.50",
            "Sparkling Water (3)              $15.00",
            "----------------------------------------",
            "Subtotal:                       $115.00",
            "Tax:                             $11.50",
            "Tip:                             $23.00",
            "TOTAL CHARGED:                  $149.50",
        ],
        "prompt": 'Extract this business meal receipt into strict JSON: {"vendor": str, "date": "YYYY-MM-DD", "subtotal_cents": int, "tax_cents": int, "tip_cents": int, "total_cents": int, "deductible_50pct_cents": int}. Return JSON only.',
        "expected": {"vendor_sub": "harbor bistro", "date": "2026-05-22", "subtotal_cents": 11500, "tax_cents": 1150, "tip_cents": 2300, "total_cents": 14950, "deductible_50pct_cents": 7475},
    },
    {
        "id": "VIS-REC-03",
        "kind": "receipt",
        "title": "METRO OFFICE DEPOT #207",
        "lines": [
            "Date: 2026-07-09   Order: MOD-55901",
            "----------------------------------------",
            "Laser Toner Cartridge (2)       $178.98",
            "27-inch IPS Monitor (1)         $249.99",
            "Copy Paper Case (1)              $44.50",
            "----------------------------------------",
            "Subtotal:                       $473.47",
            "Sales Tax:                       $37.88",
            "TOTAL:                          $511.35",
        ],
        "prompt": 'Extract this receipt into strict JSON: {"vendor": str, "date": "YYYY-MM-DD", "subtotal_cents": int, "tax_cents": int, "total_cents": int}. Return JSON only.',
        "expected": {"vendor_sub": "metro office", "date": "2026-07-09", "subtotal_cents": 47347, "tax_cents": 3788, "total_cents": 51135},
    },
    {
        "id": "VIS-REC-04",
        "kind": "receipt",
        "title": "VALLEY FLEET FUEL #14",
        "lines": [
            "Date: 2026-09-18   Pump: 07",
            "----------------------------------------",
            "Ultra-Low Sulfur Diesel",
            "28.400 Gal @ $4.150/gal         $117.86",
            "DEF Fluid 2.5 Gal                $19.99",
            "----------------------------------------",
            "Subtotal:                       $137.85",
            "Tax:                              $1.60",
            "TOTAL:                          $139.45",
        ],
        "prompt": 'Extract this fuel receipt into strict JSON: {"vendor": str, "date": "YYYY-MM-DD", "subtotal_cents": int, "tax_cents": int, "total_cents": int}. Return JSON only.',
        "expected": {"vendor_sub": "valley fleet", "date": "2026-09-18", "subtotal_cents": 13785, "tax_cents": 160, "total_cents": 13945},
    },
    {
        "id": "VIS-W9-01",
        "kind": "w9",
        "title": "FORM W-9 (SYNTHETIC TEST SAMPLE)",
        "lines": [
            "Line 1 Name:      Kestrel Tile & Stone LLC",
            "Line 2 DBA:       Kestrel Tile",
            "Line 3a Tax Class: [X] Limited liability company",
            "                   Tax classification code: P (Partnership)",
            "Part I TIN (EIN): 98-7654321 (SYNTHETIC)",
            "Signed Date:      2026-01-19",
        ],
        "prompt": 'Extract this W-9 into strict JSON: {"entity_name": str, "tax_class": str, "tin": str, "exempt_from_1099_nec": bool}. Return JSON only.',
        "expected": {"entity_sub": "kestrel tile", "tin": "98-7654321", "exempt_from_1099_nec": False},
    },
    {
        "id": "VIS-W9-02",
        "kind": "w9",
        "title": "FORM W-9 (SYNTHETIC TEST SAMPLE)",
        "lines": [
            "Line 1 Name:      Northwind Mechanical Inc.",
            "Line 2 DBA:       (blank)",
            "Line 3a Tax Class: [X] S Corporation",
            "Part I TIN (EIN): 91-2345678 (SYNTHETIC)",
            "Signed Date:      2026-02-04",
        ],
        "prompt": 'Extract this W-9 into strict JSON: {"entity_name": str, "tax_class": str, "tin": str, "exempt_from_1099_nec": bool}. Return JSON only.',
        "expected": {"entity_sub": "northwind mechanical", "tin": "91-2345678", "exempt_from_1099_nec": True},
    },
    {
        "id": "VIS-W9-03",
        "kind": "w9",
        "title": "FORM W-9 (SYNTHETIC TEST SAMPLE)",
        "lines": [
            "Line 1 Name:      Bluebell Law Group PC",
            "Line 3a Tax Class: [X] C Corporation (Attorney / Legal Services)",
            "Part I TIN (EIN): 94-1122334 (SYNTHETIC)",
            "Note: Legal services fees paid to a corporation remain 1099-NEC reportable (IRC 6045(f)).",
        ],
        "prompt": 'Extract this W-9 into strict JSON: {"entity_name": str, "tax_class": str, "tin": str, "exempt_from_1099_nec": bool}. Note IRC 6045(f) attorney rule. Return JSON only.',
        "expected": {"entity_sub": "bluebell law", "tin": "94-1122334", "exempt_from_1099_nec": False},
    },
    {
        "id": "VIS-1099-01",
        "kind": "1099",
        "title": "FORM 1099-NEC (TAX YEAR 2026 - SYNTHETIC)",
        "lines": [
            "PAYER:     Timberline Builders LLC (EIN 90-1112222)",
            "RECIPIENT: Diego Morales Design    (TIN 90-3334444)",
            "----------------------------------------",
            "Box 1 Nonemployee compensation: $6,425.50",
            "Box 4 Federal income tax withheld:  $0.00",
        ],
        "prompt": 'Extract this Form 1099-NEC into strict JSON: {"form": "1099-NEC", "tax_year": int, "payer": str, "recipient": str, "box1_cents": int, "box4_cents": int}. Return JSON only.',
        "expected": {"tax_year": 2026, "payer_sub": "timberline", "recipient_sub": "diego morales", "box1_cents": 642550, "box4_cents": 0},
    },
    {
        "id": "VIS-1099-02",
        "kind": "1099",
        "title": "FORM 1099-DA (DIGITAL ASSETS TY2026 - SYNTHETIC)",
        "lines": [
            "BROKER:    Apex Digital Exchange (Wallet: Vault-02)",
            "ASSET:     0.500000 BTC",
            "Date Acquired: 2025-04-10   Date Sold: 2026-08-19",
            "----------------------------------------",
            "Box 1f Proceeds:                $38,750.00",
            "Box 1g Cost or Other Basis:     $29,400.00",
            "Holding Period: Long-Term (> 1 year)",
        ],
        "prompt": 'Extract this Form 1099-DA into strict JSON: {"form": "1099-DA", "tax_year": int, "asset": str, "proceeds_cents": int, "basis_cents": int, "gain_loss_cents": int, "term": "long"|"short"}. Return JSON only.',
        "expected": {"tax_year": 2026, "proceeds_cents": 3875000, "basis_cents": 2940000, "gain_loss_cents": 935000, "term": "long"},
    },
    {
        "id": "VIS-1099-03",
        "kind": "1099",
        "title": "FORM 1099-DA (DIGITAL ASSETS TY2026 - SYNTHETIC)",
        "lines": [
            "BROKER:    Horizon Crypto Custody (Wallet: Trade-09)",
            "ASSET:     10.000000 SOL",
            "Date Acquired: 2026-02-01   Date Sold: 2026-06-15",
            "----------------------------------------",
            "Box 1f Proceeds:                 $1,820.25",
            "Box 1g Cost or Other Basis:      $2,145.75",
            "Holding Period: Short-Term (<= 1 year)",
        ],
        "prompt": 'Extract this Form 1099-DA into strict JSON: {"form": "1099-DA", "tax_year": int, "asset": str, "proceeds_cents": int, "basis_cents": int, "gain_loss_cents": int, "term": "long"|"short"}. Return JSON only.',
        "expected": {"tax_year": 2026, "proceeds_cents": 182025, "basis_cents": 214575, "gain_loss_cents": -32550, "term": "short"},
    },
    {
        "id": "VIS-STMT-01",
        "kind": "statement",
        "title": "FIRST PACIFIC BUSINESS CHECKING (OCT 2026)",
        "lines": [
            "Account: ****8821   Period: 2026-10-01 to 2026-10-31",
            "Opening Balance:                        $12,450.00",
            "--------------------------------------------------",
            "2026-10-03  Stripe Payout Deposit       +$8,210.45",
            "2026-10-09  Gusto Payroll Debit         -$4,150.00",
            "2026-10-17  Pacific Gas & Electric        -$312.60",
            "2026-10-25  Amex AutoPay Transfer       -$1,840.25",
            "--------------------------------------------------",
            "Closing Balance:                        $14,357.60",
        ],
        "prompt": 'Extract this bank statement into strict JSON: {"opening_cents": int, "closing_cents": int, "txns": [{"date": "YYYY-MM-DD", "desc": str, "amount_cents": int}], "tie_out_variance_cents": int}. Signed cents (+ deposit, - withdrawal). Return JSON only.',
        "expected": {"opening_cents": 1245000, "closing_cents": 1435760, "txn_sum_cents": 190760, "txn_count": 4, "tie_out_variance_cents": 0},
    },
    {
        "id": "VIS-STMT-02",
        "kind": "statement",
        "title": "SUMMIT BUSINESS CHECKING (NOV 2026)",
        "lines": [
            "Account: ****3304   Period: 2026-11-01 to 2026-11-30",
            "Opening Balance:                         $9,800.15",
            "--------------------------------------------------",
            "2026-11-04  Client ACH Retainer         +$5,500.00",
            "2026-11-11  Office Lease Payment        -$2,250.00",
            "2026-11-18  Cloud Hosting Invoice         -$189.40",
            "2026-11-28  Owner Draw Transfer         -$1,500.00",
            "--------------------------------------------------",
            "Closing Balance:                        $11,360.75",
        ],
        "prompt": 'Extract this bank statement into strict JSON: {"opening_cents": int, "closing_cents": int, "txns": [{"date": "YYYY-MM-DD", "desc": str, "amount_cents": int}], "tie_out_variance_cents": int}. Signed cents (+ deposit, - withdrawal). Return JSON only.',
        "expected": {"opening_cents": 980015, "closing_cents": 1136075, "txn_sum_cents": 156060, "txn_count": 4, "tie_out_variance_cents": 0},
    },
]


def render_case_png_bytes(case: Dict[str, Any]) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    width, line_h = 820, 34
    height = 110 + len(case["lines"]) * line_h
    img = Image.new("RGB", (width, height), color=(252, 252, 249))
    draw = ImageDraw.Draw(img)
    try:
        font_title = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf", 22)
        font_body = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 19)
    except Exception:
        try:
            font_title = ImageFont.truetype("/System/Library/Fonts/Menlo.ttc", 22)
            font_body = ImageFont.truetype("/System/Library/Fonts/Menlo.ttc", 19)
        except Exception:
            font_title = ImageFont.load_default()
            font_body = ImageFont.load_default()

    draw.rectangle([(16, 16), (width - 16, height - 16)], outline=(60, 60, 60), width=2)
    draw.text((36, 32), case["title"], fill=(15, 15, 15), font=font_title)
    draw.line([(36, 68), (width - 36, 68)], fill=(100, 100, 100), width=2)
    y = 84
    for ln in case["lines"]:
        draw.text((36, y), ln, fill=(20, 20, 20), font=font_body)
        y += line_h
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def parse_json_obj(text: str) -> Dict[str, Any]:
    clean = _THINK_RE.sub("", text or "").strip()
    s, e = clean.find("{"), clean.rfind("}")
    if s < 0 or e <= s:
        raise ValueError("no JSON object")
    return json.loads(clean[s : e + 1])


def grade_case(case: Dict[str, Any], raw_text: str) -> Tuple[bool, List[str]]:
    reasons: List[str] = []
    try:
        obj = parse_json_obj(raw_text)
    except Exception as exc:
        return False, [f"invalid_json:{exc}"]
    exp = case["expected"]
    for k, ev in exp.items():
        if k.endswith("_sub"):
            field = k[: -len("_sub")]
            if field == "entity":
                field = "entity_name"
            got_s = str(obj.get(field) or "").lower()
            if str(ev).lower() not in got_s:
                reasons.append(f"{field}_mismatch(got={got_s!r},exp_sub={ev!r})")
        elif k == "txn_sum_cents":
            txns = obj.get("txns") or []
            got_sum = sum(int(t.get("amount_cents", 0)) for t in txns if isinstance(t, dict))
            if got_sum != int(ev):
                reasons.append(f"txn_sum_cents(got={got_sum},exp={ev})")
        elif k == "txn_count":
            txns = obj.get("txns") or []
            if len(txns) != int(ev):
                reasons.append(f"txn_count(got={len(txns)},exp={ev})")
        elif isinstance(ev, bool):
            if bool(obj.get(k)) != ev:
                reasons.append(f"{k}(got={obj.get(k)},exp={ev})")
        elif isinstance(ev, int):
            try:
                if int(obj.get(k)) != ev:
                    reasons.append(f"{k}(got={obj.get(k)},exp={ev})")
            except Exception:
                reasons.append(f"{k}_bad_int({obj.get(k)})")
        else:
            if str(obj.get(k) or "").strip().lower() != str(ev).strip().lower():
                reasons.append(f"{k}(got={obj.get(k)},exp={ev})")
    return len(reasons) == 0, reasons


def call_vision_chat(base_url: str, model: str, png_bytes: bytes, prompt: str) -> str:
    b64 = base64.b64encode(png_bytes).decode("ascii")
    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                    {"type": "text", "text": prompt},
                ],
            }
        ],
        "temperature": 0.0,
        "max_tokens": 768,
    }
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return str(((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--base-url", default="http://127.0.0.1:18096/v1")
    ap.add_argument("--model", default="localcpa-9b-vision")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    if args.self_check:
        assert len(CASES) == 12
        for c in CASES:
            png = render_case_png_bytes(c)
            assert png.startswith(b"\x89PNG") and len(png) > 2000
        print(f"VisionOCR-12 self-check OK ({len(CASES)} synthetic PNG accounting documents rendered cleanly)")
        return 0

    t0 = time.time()
    results: List[Dict[str, Any]] = []
    passed = 0
    for c in CASES:
        png = render_case_png_bytes(c)
        reply = call_vision_chat(args.base_url, args.model, png, c["prompt"])
        ok, reasons = grade_case(c, reply)
        if ok:
            passed += 1
        results.append({"id": c["id"], "kind": c["kind"], "passed": ok, "reasons": reasons})
        print(f"  [{c['id']}] {c['kind']}: {'PASS' if ok else f'FAIL ({reasons})'}", flush=True)

    elapsed = round(time.time() - t0, 1)
    summary = {"benchmark": "VisionOCR-12", "model": args.model, "passed": passed, "total": len(CASES), "elapsed_s": elapsed, "results": results}
    print(f"\nVisionOCR-12: {passed}/{len(CASES)} ({100.0 * passed / len(CASES):.1f}%) in {elapsed}s", flush=True)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
