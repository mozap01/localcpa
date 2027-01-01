#!/usr/bin/env python3
"""
Multi-model live evaluation harness for LocalCPA App Help QA ("Ask Your Local Assistant").

Pure Python stdlib. Evaluates 12 real LocalCPA how-to questions through the exact
production `run_local_llm_chat()` path against one or more OpenAI-compatible or
Ollama local servers, checking:
  1. Required exact LocalCPA UI anchor keywords (zero hallucinated button names)
  2. Zero hallucinated cloud sync / subscription / fake features
  3. Zero unnecessary accounting tool calls on pure how-to questions
  4. Per-question and average wall-clock latency

Usage:
  PYTHONPATH=src python3 scripts/eval_app_help_models.py \
      --base-url http://127.0.0.1:18090/v1 \
      --models localcpa-glimmer-30b-v02-dflash
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from local_cpa.smb_chat_tools import seed_demo_workspace  # noqa: E402
from local_cpa.web import run_local_llm_chat  # noqa: E402


@dataclass(frozen=True)
class EvalCase:
    id: str
    question: str
    # Each inner tuple is an OR-group of acceptable exact UI anchor substrings; ALL groups must match.
    required_anchor_groups: Tuple[Tuple[str, ...], ...]
    expect_zero_tools: bool = True


EVAL_CASES: Tuple[EvalCase, ...] = (
    EvalCase(
        id="01_client_context_voice",
        question="How do I use voice ramble in Step 0 to auto-configure my client context?",
        required_anchor_groups=(
            ("step 0", "client context", "active client context"),
            ("ramble by voice", "upload voice note"),
            ("auto-flip settings from note", "auto-configure"),
        ),
    ),
    EvalCase(
        id="02_upload_statements",
        question="How do I upload bank and credit card statements and check $0.00 tie-outs or preview mode?",
        required_anchor_groups=(
            ("add files here", "choose files", "+ import"),
            ("auto-detect", "checking", "credit card"),
            ("$0.00", "tie-out", "opening"),
            ("preview",),
        ),
    ),
    EvalCase(
        id="03_documents_vault",
        question="Where do I find uploaded supporting documents, search them, and add a custom tag?",
        required_anchor_groups=(
            ("documents",),
            ("search", "tag"),
            ("+ tag",),
            ("download",),
        ),
    ),
    EvalCase(
        id="04_decisions_bulk_approve",
        question="How do I bulk approve high-confidence AI suggestions and switch to Compact or Full Screen?",
        required_anchor_groups=(
            ("suggest with local ai", "ready to approve"),
            ("90%", "select ≥90%", "select >=90%"),
            ("approve selected",),
            ("post ready",),
            ("compact", "full screen"),
        ),
    ),
    EvalCase(
        id="05_writeup_brief",
        question="How do I create, edit, copy, or hide the Client Write-Up Brief?",
        required_anchor_groups=(
            ("client write-up brief", "write-up brief"),
            ("generate write-up", "refresh write-up"),
            ("edit",),
            ("copy",),
            ("hide",),
        ),
    ),
    EvalCase(
        id="06_settings_ai_theme",
        question="Where do I enable Auto-classify on upload, change Speed & Accuracy or Strictness, and toggle dark/light mode?",
        required_anchor_groups=(
            ("settings", "preferences"),
            ("auto-classify",),
            ("speed & accuracy", "speed and accuracy"),
            ("strictness", "conservative", "balanced", "assertive"),
            ("sun", "moon"),
        ),
    ),
    EvalCase(
        id="07_office_lan_gpu",
        question="How do I connect LocalCPA to an Office LAN GPU Server on another computer?",
        required_anchor_groups=(
            ("setup & connections", "setup and connections"),
            ("office lan gpu server", "office lan"),
            ("test & connect lan", "office lan server url"),
            ("rfc-1918", "192.168", "private lan"),
        ),
    ),
    EvalCase(
        id="08_delete_client",
        question="How do I permanently delete a client workspace?",
        required_anchor_groups=(
            ("settings",),
            ("active client context",),
            ("delete client workspace",),
            ("slug",),
        ),
    ),
    EvalCase(
        id="09_reconcile_lock",
        question="How do I reconcile bank statements and lock a period in Step 3?",
        required_anchor_groups=(
            ("step 3", "reconcile & lock", "reconcile"),
            ("$0.00", "zero plug", "tie-out"),
            ("finalize & sign off", "finalize"),
        ),
    ),
    EvalCase(
        id="10_reports_binder",
        question="How do I view Schedule C / P&L / 1099-NEC reports and export the Year-End Tax Binder?",
        required_anchor_groups=(
            ("live financial & tax reports", "tax lead sheet", "1099-nec"),
            ("build year-end binder", "year-end tax binder", "year-end binder"),
            (".zip", "zip"),
        ),
    ),
    EvalCase(
        id="11_privacy_7216",
        question="Does LocalCPA upload client data to the cloud or send telemetry? Is it IRC 7216-safe?",
        required_anchor_groups=(
            ("offline", "127.0.0.1"),
            ("7216",),
            ("zero telemetry", "no telemetry", "telemetry"),
            ("sqlite", "hash-chained", "append-only"),
        ),
    ),
    EvalCase(
        id="12_ambiguous_retail_ask_client",
        question="Why are Amazon, Costco, and ATM charges flagged UNSURE or Owner Draw, and how do I ask the client?",
        required_anchor_groups=(
            ("unsure", "owner draw"),
            ("ask client",),
            ("receipt", "split"),
        ),
    ),
)

# Forbidden hallucinated cloud/fake features (checked only when not explicitly negated)
_FORBIDDEN_HALLUCINATION_RES: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("fake_plaid_bank_feed", re.compile(r"\bplaid\b|\byodlee\b|\bmx\s+bank\s+feed\b", re.IGNORECASE)),
    ("fake_qbo_xero_sync", re.compile(r"\bsync\s+with\s+(?:quickbooks|xero|freshbooks)\b", re.IGNORECASE)),
    ("fake_direct_irs_efile", re.compile(r"\be-?file\s+directly\s+with\s+the\s+irs\b|\bsubmit\s+form\s+1040\s+to\s+the\s+irs\b", re.IGNORECASE)),
    ("fake_cloud_subscription", re.compile(r"\bupgrade\s+to\s+pro\b|\bpaid\s+subscription\b|\bcloud\s+sync\s+tab\b", re.IGNORECASE)),
    ("fake_auto_post_setting", re.compile(r"\benable\s+auto-?post(?:ing)?\b|\bturn\s+on\s+auto-?post(?:ing)?\b", re.IGNORECASE)),
)


def evaluate_reply(case: EvalCase, reply: str, tool_trace: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    low = (reply or "").lower()
    missing_groups: List[Tuple[str, ...]] = []
    for group in case.required_anchor_groups:
        if not any(anchor.lower() in low for anchor in group):
            missing_groups.append(group)

    hallucinations: List[str] = []
    for label, pat in _FORBIDDEN_HALLUCINATION_RES:
        if pat.search(reply or ""):
            hallucinations.append(label)

    unexpected_tools = [str(t.get("tool") or "") for t in tool_trace] if case.expect_zero_tools else []
    passed = (not missing_groups) and (not hallucinations) and (not unexpected_tools)
    return {
        "id": case.id,
        "question": case.question,
        "passed": passed,
        "missing_anchor_groups": [list(g) for g in missing_groups],
        "hallucinations": hallucinations,
        "unexpected_tools": unexpected_tools,
        "reply_chars": len(reply or ""),
        "reply_preview": (reply or "").strip()[:280],
    }


def run_eval_for_model(
    *,
    base_url: str,
    model: str,
    slug: str,
    data_dir: Path,
    no_think: bool = False,
    allow_private_lan: bool = False,
) -> Dict[str, Any]:
    rows: List[Dict[str, Any]] = []
    total_ms = 0.0
    passed_n = 0

    print(f"\n=== Evaluating model: {model} @ {base_url} (no_think={no_think}) ===")
    for case in EVAL_CASES:
        t0 = time.perf_counter()
        err_str = ""
        reply = ""
        tool_trace: List[Dict[str, Any]] = []
        try:
            res = run_local_llm_chat(
                base_url=base_url,
                model=model,
                user_message=case.question,
                ledger_path=data_dir / "ledger.sqlite",
                rag_path=data_dir / "rag.sqlite",
                workspace_slug=slug,
                data_dir=data_dir,
                allow_private_lan=allow_private_lan,
                no_think=no_think,
                max_tokens=512,
            )
            reply = str(res.get("reply") or "")
            tool_trace = list(res.get("tool_trace") or [])
        except Exception as exc:
            err_str = f"{type(exc).__name__}: {exc}"

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        total_ms += elapsed_ms

        if err_str:
            ev = {
                "id": case.id,
                "question": case.question,
                "passed": False,
                "error": err_str,
                "latency_ms": round(elapsed_ms, 1),
            }
        else:
            ev = evaluate_reply(case, reply, tool_trace)
            ev["latency_ms"] = round(elapsed_ms, 1)
            ev["reply"] = reply

        if ev["passed"]:
            passed_n += 1
            status = "PASS"
        else:
            status = "FAIL"

        detail = ""
        if not ev["passed"]:
            parts = []
            if ev.get("error"):
                parts.append(f"err={ev['error']}")
            if ev.get("missing_anchor_groups"):
                parts.append(f"missing={ev['missing_anchor_groups']}")
            if ev.get("hallucinations"):
                parts.append(f"hallucinations={ev['hallucinations']}")
            if ev.get("unexpected_tools"):
                parts.append(f"tools={ev['unexpected_tools']}")
            detail = " | " + "; ".join(parts)

        print(f"  [{status}] {case.id:<30s} {elapsed_ms/1000.0:5.2f}s{detail}")
        rows.append(ev)

    avg_s = (total_ms / max(1, len(EVAL_CASES))) / 1000.0
    summary = {
        "model": model,
        "base_url": base_url,
        "no_think": no_think,
        "passed": passed_n,
        "total": len(EVAL_CASES),
        "score_pct": round(100.0 * passed_n / max(1, len(EVAL_CASES)), 1),
        "avg_latency_s": round(avg_s, 2),
        "cases": rows,
    }
    print(f"--> {model}: {passed_n}/{len(EVAL_CASES)} ({summary['score_pct']}%) | avg {avg_s:.2f}s/q")
    return summary


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate LocalCPA App Help QA across local LLM models.")
    parser.add_argument("--base-url", default="http://127.0.0.1:18090/v1", help="OpenAI-compatible or Ollama base URL")
    parser.add_argument(
        "--models",
        nargs="+",
        default=["localcpa-glimmer-30b-v02-dflash"],
        help="One or more model IDs to evaluate",
    )
    parser.add_argument("--no-think", action="store_true", help="Disable reasoning/thinking mode")
    parser.add_argument("--allow-private-lan", action="store_true", help="Allow RFC-1918 LAN server URLs")
    parser.add_argument("--json-out", default="", help="Optional path to write full JSON evaluation report")
    parser.add_argument("--strict", action="store_true", help="Exit 1 if any model scores < 100%%")
    args = parser.parse_args(argv)

    all_results: List[Dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as td:
        ddir = Path(td)
        seed_res = seed_demo_workspace(data_dir=ddir)
        slug = seed_res["slug"]
        for m in args.models:
            res = run_eval_for_model(
                base_url=args.base_url,
                model=m,
                slug=slug,
                data_dir=ddir,
                no_think=bool(args.no_think),
                allow_private_lan=bool(args.allow_private_lan),
            )
            all_results.append(res)

    if args.json_out:
        out_p = Path(args.json_out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(all_results, indent=2), encoding="utf-8")
        print(f"\nWrote JSON report to {out_p}")

    if args.strict and any(r["passed"] < r["total"] for r in all_results):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
