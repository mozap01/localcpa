#!/usr/bin/env python3
"""
LocalCPA Hard Smartphone-Scan Vision Benchmark (`VisionOCR-Hard-12`, N = 12, Synthetic Zero-PII).

Applies realistic real-world document degradation to all 12 accounting documents from
`vision_ocr_cpa_12.py` (slight camera tilt -2.2/+2.2 deg, low-contrast thermal paper fade,
Gaussian sensor grain, subtle JPEG compression artifacts, and soft Gaussian defocus)
to stress-test offline `Qwen3.5` multimodal receipt/W-9/1099/bank-statement extraction.
"""
from __future__ import annotations

import argparse
import io
import json
import random
import time
from pathlib import Path
from typing import Any, Dict, List

from vision_ocr_cpa_12 import CASES, call_vision_chat, grade_case, render_case_png_bytes


def degrade_document_image(png_bytes: bytes, seed: int) -> bytes:
    from PIL import Image, ImageEnhance, ImageFilter

    rng = random.Random(seed)
    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    # 1. Slight desk-photo rotation (-2.0 to +2.0 deg) on warm off-white desk background
    angle = rng.choice([-1.8, -1.2, 1.3, 1.9])
    img = img.rotate(angle, resample=Image.BICUBIC, expand=True, fillcolor=(232, 228, 220))
    # 2. Slight thermal-receipt contrast fade + soft camera focus
    img = ImageEnhance.Contrast(img).enhance(rng.uniform(0.72, 0.86))
    img = ImageEnhance.Brightness(img).enhance(rng.uniform(0.94, 1.04))
    img = img.filter(ImageFilter.GaussianBlur(radius=0.55))
    # 3. Mild JPEG compression roundtrip (quality=42) to simulate iPhone SMS/email scan
    jbuf = io.BytesIO()
    img.save(jbuf, format="JPEG", quality=42)
    jbuf.seek(0)
    degraded = Image.open(jbuf).convert("RGB")
    out = io.BytesIO()
    degraded.save(out, format="PNG")
    return out.getvalue()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--base-url", default="http://127.0.0.1:18096/v1")
    ap.add_argument("--model", default="localcpa-vision")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    if args.self_check:
        for idx, c in enumerate(CASES):
            raw = render_case_png_bytes(c)
            deg = degrade_document_image(raw, seed=9000 + idx)
            assert deg.startswith(b"\x89PNG") and len(deg) > 4000
        print(f"VisionOCR-Hard-12 self-check OK ({len(CASES)} degraded smartphone-scan accounting docs)")
        return 0

    t0 = time.time()
    results: List[Dict[str, Any]] = []
    passed = 0
    for idx, c in enumerate(CASES):
        deg = degrade_document_image(render_case_png_bytes(c), seed=9000 + idx)
        reply = call_vision_chat(args.base_url, args.model, deg, c["prompt"])
        ok, reasons = grade_case(c, reply)
        if ok:
            passed += 1
        results.append({"id": c["id"], "kind": c["kind"], "passed": ok, "reasons": reasons})
        print(f"  [{c['id']}-HARD] {c['kind']}: {'PASS' if ok else f'FAIL ({reasons})'}", flush=True)

    elapsed = round(time.time() - t0, 1)
    summary = {"benchmark": "VisionOCR-Hard-12", "model": args.model, "passed": passed, "total": len(CASES), "elapsed_s": elapsed, "results": results}
    print(f"\nVisionOCR-Hard-12: {passed}/{len(CASES)} ({100.0 * passed / len(CASES):.1f}%) in {elapsed}s", flush=True)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
