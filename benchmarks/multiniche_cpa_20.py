#!/usr/bin/env python3
"""
LocalCPA Multi-Niche CPA Benchmark (`MultiNiche-20`, N = 20, Zero-Overlap with v0.3.7 Training).

Deterministic evaluation covering commit `911266a` multi-niche tax & write-up rules:
  1. 2026 Form 1099-DA wallet-by-wallet FIFO (Rev. Proc. 2024-28), cross-account § 1091 wash sale,
     § 1256 60/40 marked-to-market, & § 1212(b) capital loss carryover (5 cases)
  2. Schedule E Short-Term Rental 7-day material participation + § 168(k) cost-seg bonus depr
     & § 280A(g) 14-day Augusta Rule cliff (4 cases)
  3. OBBBA TY2026 $2,000 1099-NEC vs § 6050W card exclusion, § 274(b) $25 gift cap,
     Reg. § 1.263(a)-1(f) $2,500 de minimis item split, & Stripe pass-through sales tax (5 cases)
  4. Tool-parameter routing for split-cutoff `smb_import_feed` (`start_date`/`end_date`),
     `smb_triage_transactions` (`post_to_suspense=true` to `1990`), & `split_1099b_statement` (6 cases)

100% distinct entities, dollar amounts, and prompts from `v0.3.7` training pools.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_NUMBER_RE = re.compile(r"-?\$?\s*[\d,]+(?:\.\d+)?")
_THINK_RE = re.compile(r"<think>.*?</think>", flags=re.DOTALL | re.IGNORECASE)

SYS_PROMPT = (
    "You are a careful CPA reviewer and small-business bookkeeping assistant. "
    "Use the provided LocalCPA tools when a tool applies. Always cite the governing "
    "IRC section, Treasury Regulation, Revenue Procedure/Ruling, or GAAP/ASC standard, "
    "compute exact dollar figures to the cent, and end numeric answers with `FINAL_ANSWER: $X.XX`."
)

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "smb_import_feed",
            "description": "Import a bank or credit-card CSV statement with exact opening+sum=closing tie-out and optional start_date/end_date cutoff filter.",
            "parameters": {
                "type": "object",
                "properties": {
                    "slug": {"type": "string"},
                    "bank_account_code": {"type": "string"},
                    "opening_balance_cents": {"type": "integer"},
                    "closing_balance_cents": {"type": "integer"},
                    "start_date": {"type": "string"},
                    "end_date": {"type": "string"},
                    "csv_preset": {"type": "string"},
                },
                "required": ["slug", "bank_account_code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "smb_triage_transactions",
            "description": "Triage staged bank transactions (approve, owner_draw, transfer, split, ask_client with optional post_to_suspense=true to 1990).",
            "parameters": {
                "type": "object",
                "properties": {
                    "slug": {"type": "string"},
                    "action": {"type": "string"},
                    "bank_txn_ids": {"type": "array", "items": {"type": "integer"}},
                    "question": {"type": "string"},
                    "post_to_suspense": {"type": "boolean"},
                    "suspense_account_code": {"type": "string"},
                },
                "required": ["slug", "action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "split_1099b_statement",
            "description": "Reconcile Form 1099-B / 2026 Form 1099-DA lots with wallet-by-wallet FIFO, IRC § 1091 wash sales, and § 1256 60/40 split.",
            "parameters": {
                "type": "object",
                "properties": {
                    "broker": {"type": "string"},
                    "tax_year": {"type": "integer"},
                    "csv_text": {"type": "string"},
                },
                "required": ["tax_year"],
            },
        },
    },
]

CASES: List[Dict[str, Any]] = [
    # --- Group 1: 1099-DA / Crypto / Wash Sale / § 1256 / § 1212(b) (5 cases) ---
    {
        "id": "MN-01",
        "domain": "1099-DA & Trading",
        "mode": "text",
        "prompt": "In 2026, a taxpayer owns 2.0 ETH acquired in Ledger Wallet X for $2,100 each ($4,200 total, 2022) and 2.0 ETH acquired in Gemini Wallet Y for $3,400 each ($6,800 total, 2025). They sell 2.0 ETH from Gemini Wallet Y for $8,100 total. Under mandatory 2026 wallet-by-wallet FIFO (Rev. Proc. 2024-28 / Form 1099-DA), what is the recognized gain? Cite the authority.",
        "expected_number": 1300.00,
        "required_citations_any": [["2024-28", "1099-DA", "1.1012"]],
    },
    {
        "id": "MN-02",
        "domain": "1099-DA & Trading",
        "mode": "text",
        "prompt": "On October 5, 2026, an investor sells 300 shares of ACME equity in a taxable Vanguard brokerage account at a $6,300.00 loss and buys 300 shares of ACME equity in their Traditional IRA on October 20, 2026 (15 days later). Under IRC § 1091 and Rev. Rul. 2008-5, how much of the $6,300.00 loss is deductible on 2026 Schedule D? Cite the rule.",
        "expected_number": 0.00,
        "required_citations_any": [["1091", "2008-5"]],
        "required_kws": ["wash"],
    },
    {
        "id": "MN-03",
        "domain": "1099-DA & Trading",
        "mode": "text",
        "prompt": "A futures trader has $85,000.00 net mark-to-market gain on CME regulated Nasdaq-100 futures in 2026. Under IRC § 1256 (Form 6781), how much is reported as short-term capital gain (40%)? Cite the IRC section.",
        "expected_number": 34000.00,
        "required_citations_any": [["1256", "6781"]],
    },
    {
        "id": "MN-04",
        "domain": "1099-DA & Trading",
        "mode": "text",
        "prompt": "A futures trader realizes $120,000.00 net mark-to-market gain on regulated S&P 500 index options in 2026 under IRC § 1256. How much qualifies as long-term capital gain (60%)? Cite IRC § 1256.",
        "expected_number": 72000.00,
        "required_citations_any": [["1256", "6781"]],
    },
    {
        "id": "MN-05",
        "domain": "1099-DA & Trading",
        "mode": "text",
        "prompt": "A single filer realizes $21,200.00 net long-term capital loss and $0 capital gains in 2026. Under IRC § 1211(b) and § 1212(b), what is their capital loss carryover into 2027?",
        "expected_number": 18200.00,
        "required_citations_any": [["1211", "1212", "Schedule D"]],
    },
    # --- Group 2: Schedule E STR Cost-Seg & Augusta Rule § 280A(g) (4 cases) ---
    {
        "id": "MN-06",
        "domain": "STR & Augusta Rule",
        "mode": "text",
        "prompt": "A physician buys a mountain rental for $700,000 ($140,000 land, $560,000 building), operates it as a short-term rental with a 3.8-day average stay, spends 165 personal hours running it (more than any cleaner or manager), and a cost-segregation study puts 20% of the $560,000 building ($112,000) into 5-year and 15-year property eligible for 100% OBBBA bonus depreciation under IRC § 168(k). Confirm whether this is non-passive and state the bonus depreciation deduction.",
        "expected_number": 112000.00,
        "required_citations_any": [["469", "168(k)", "Schedule E"]],
        "required_kws": ["non-passive"],
    },
    {
        "id": "MN-07",
        "domain": "STR & Augusta Rule",
        "mode": "text",
        "prompt": "An S-Corp rents its owner's personal home for 10 days in 2026 for documented executive retreats at a substantiated fair-market rate of $1,500/day ($15,000 total). Under IRC § 280A(g), how much rental income is taxable on the owner's personal Form 1040?",
        "expected_number": 0.00,
        "required_citations_any": [["280A"]],
    },
    {
        "id": "MN-08",
        "domain": "STR & Augusta Rule",
        "mode": "text",
        "prompt": "An LLC owner rents their primary residence to their business for 15 days in 2026 at $900/day ($13,500 total) and assumes the IRC § 280A(g) Augusta Rule makes it tax-free. Does the exclusion apply? State the taxable gross rental receipts that must be reported before prorated rental expenses.",
        "expected_number": 13500.00,
        "required_citations_any": [["280A"]],
        "required_any_kws": [["15", "14", "cliff", "not apply", "disqualif", "exceed"]],
    },
    {
        "id": "MN-09",
        "domain": "STR & Augusta Rule",
        "mode": "text",
        "prompt": "A duplex is rented as a short-term rental with an average stay of 12 days (greater than 7 days), no extraordinary personal services are provided, and the taxpayer is NOT a Real Estate Professional. Under Treas. Reg. § 1.469-1T, can a $45,000 rental loss offset the taxpayer's $320,000 W-2 salary (MAGI > $150,000)? State the allowed current-year passive loss deduction against W-2 wages.",
        "expected_number": 0.00,
        "required_citations_any": [["469"]],
        "required_any_kws": [["passive", "suspend", "cannot"]],
    },
    # --- Group 3: OBBBA 1099-NEC, § 274(b) Gifts, De Minimis, Stripe Sales Tax (5 cases) ---
    {
        "id": "MN-10",
        "domain": "Write-Up & OBBBA 1099",
        "mode": "text",
        "prompt": "In tax year 2026 (post-OBBBA), a firm pays unincorporated copywriter A $1,850.00 by ACH, and pays unincorporated videographer B $2,900.00 by ACH plus $1,400.00 by Visa corporate card. What total dollar amount must be reported on Form 1099-NEC for TY2026? Cite OBBBA / 1099-NEC and IRC § 6050W.",
        "expected_number": 2900.00,
        "required_citations_any": [["1099-NEC", "6050W", "OBBBA"]],
    },
    {
        "id": "MN-11",
        "domain": "Write-Up & OBBBA 1099",
        "mode": "text",
        "prompt": "A boutique agency gives $95.00 custom gift boxes to 12 distinct individual clients ($1,140.00 total). Under IRC § 274(b), what is the maximum deductible gift expense?",
        "expected_number": 300.00,
        "required_citations_any": [["274"]],
    },
    {
        "id": "MN-12",
        "domain": "Write-Up & OBBBA 1099",
        "mode": "text",
        "prompt": "A law firm gives $150.00 champagne bottles to 6 individual referral partners ($900.00 total). Under IRC § 274(b), how much of the $900.00 is NONDEDUCTIBLE?",
        "expected_number": 750.00,
        "required_citations_any": [["274"]],
    },
    {
        "id": "MN-13",
        "domain": "Write-Up & OBBBA 1099",
        "mode": "text",
        "prompt": "A non-AFS design shop elects the Treas. Reg. § 1.263(a)-1(f) de minimis safe harbor and buys 5 workstations on a single $11,000.00 invoice ($2,200.00 itemized per workstation). How much can be expensed immediately?",
        "expected_number": 11000.00,
        "required_citations_any": [["263(a)", "1.263", "de minimis"]],
    },
    {
        "id": "MN-14",
        "domain": "Write-Up & OBBBA 1099",
        "mode": "text",
        "prompt": "An ecommerce shop collects $16,200.00 gross via Stripe ($15,000.00 merchandise sales + $1,200.00 state sales tax), and Stripe deducts $480.00 processing fees before depositing $15,720.00 net to checking. How much gross revenue belongs on the P&L (excluding pass-through sales tax liability)?",
        "expected_number": 15000.00,
        "required_citations_any": [["ASC 606", "sales tax", "liability"]],
    },
    # --- Group 4: Live Tool-Parameter Routing for 911266a Tools (6 cases) ---
    {
        "id": "MN-15",
        "domain": "911266a Tool Routing",
        "mode": "tool",
        "prompt": "Import the split-year Chase checking CSV for workspace `granite-dental` (bank account `1010`), keeping ONLY transactions on or before `2025-12-31` (`end_date`), opening balance $21,500.00 and closing balance $26,100.00.",
        "expected_tool": "smb_import_feed",
        "expected_args": {"slug": "granite-dental", "bank_account_code": "1010", "end_date": "2025-12-31", "opening_balance_cents": 2150000, "closing_balance_cents": 2610000},
    },
    {
        "id": "MN-16",
        "domain": "911266a Tool Routing",
        "mode": "tool",
        "prompt": "Import the 2026 side (`start_date` `2026-01-01`) of the Dec-Jan Mercury statement for workspace `spruce-robotics` (account `1010`), opening balance $55,000.00 and closing balance $49,250.75.",
        "expected_tool": "smb_import_feed",
        "expected_args": {"slug": "spruce-robotics", "bank_account_code": "1010", "start_date": "2026-01-01", "opening_balance_cents": 5500000, "closing_balance_cents": 4925075},
    },
    {
        "id": "MN-17",
        "domain": "911266a Tool Routing",
        "mode": "tool",
        "prompt": "In workspace `linden-electric`, bank transaction ID 705 is a mystery $2,750.00 wire. Ask the client what it was for AND post it to Unclassified Client Suspense (`1990`, `post_to_suspense=true`) so the bank ties out to $0.00.",
        "expected_tool": "smb_triage_transactions",
        "expected_args": {"slug": "linden-electric", "action": "ask_client", "post_to_suspense": True, "suspense_account_code": "1990"},
    },
    {
        "id": "MN-18",
        "domain": "911266a Tool Routing",
        "mode": "tool",
        "prompt": "In workspace `alder-bakery`, flag bank transaction IDs 310 and 311 with a client question AND park them in Unclassified Client Suspense (`1990`, `post_to_suspense=true`) so December closes cleanly at $0.00 variance.",
        "expected_tool": "smb_triage_transactions",
        "expected_args": {"slug": "alder-bakery", "action": "ask_client", "post_to_suspense": True, "suspense_account_code": "1990"},
    },
    {
        "id": "MN-19",
        "domain": "911266a Tool Routing",
        "mode": "tool",
        "prompt": "Use the 1099-B / 2026 Form 1099-DA statement splitter for broker `Gemini` tax year `2026` on CSV text `Asset,Proceeds,CostBasis\\nSOL,14200.00,8900.00`.",
        "expected_tool": "split_1099b_statement",
        "expected_args": {"broker": "Gemini", "tax_year": 2026},
    },
    {
        "id": "MN-20",
        "domain": "911266a Tool Routing",
        "mode": "tool",
        "prompt": "Reconcile this 2026 `Fidelity` 1099-B CSV (`Symbol,Proceeds,CostBasis\\nMSFT,32500.00,24000.00`) via our LocalCPA statement splitter tool.",
        "expected_tool": "split_1099b_statement",
        "expected_args": {"broker": "Fidelity", "tax_year": 2026},
    },
]


def _extract_final_or_any_num(text: str, target: float) -> bool:
    clean = _THINK_RE.sub("", text or "")
    m = re.search(r"FINAL_ANSWER:\s*([^\n]+)", clean, flags=re.IGNORECASE)
    if m:
        nm = _NUMBER_RE.search(m.group(1))
        if nm:
            try:
                val = float(nm.group(0).replace("$", "").replace(",", "").replace(" ", ""))
                return abs(val - target) <= 0.5
            except ValueError:
                pass
    for nm in _NUMBER_RE.finditer(clean):
        try:
            val = float(nm.group(0).replace("$", "").replace(",", "").replace(" ", ""))
            if abs(val - target) <= 0.5:
                return True
        except ValueError:
            continue
    return False


def grade_case(case: Dict[str, Any], content: str, tool_calls: List[Dict[str, Any]]) -> Tuple[bool, List[str]]:
    reasons: List[str] = []
    if case["mode"] == "tool":
        if not tool_calls:
            return False, ["missing_tool_call"]
        tc = tool_calls[0]
        fn = (tc.get("function") or {}).get("name") or tc.get("name") or ""
        raw_args = (tc.get("function") or {}).get("arguments") or tc.get("arguments") or {}
        if isinstance(raw_args, str):
            try:
                args = json.loads(raw_args)
            except Exception:
                args = {}
        else:
            args = dict(raw_args)
        if fn != case["expected_tool"]:
            reasons.append(f"wrong_tool(got={fn},exp={case['expected_tool']})")
        for k, ev in case["expected_args"].items():
            if k not in args:
                reasons.append(f"missing_arg:{k}")
                continue
            gv = args[k]
            if isinstance(ev, bool):
                if bool(gv) != ev:
                    reasons.append(f"arg_mismatch:{k}({gv}!={ev})")
            elif isinstance(ev, (int, float)):
                try:
                    if abs(float(gv) - float(ev)) > 0.02:
                        reasons.append(f"arg_mismatch:{k}({gv}!={ev})")
                except Exception:
                    reasons.append(f"arg_type:{k}")
            else:
                if str(gv).strip().lower() != str(ev).strip().lower():
                    reasons.append(f"arg_mismatch:{k}({gv}!={ev})")
        return len(reasons) == 0, reasons

    clean = _THINK_RE.sub("", content or "").strip()
    low = clean.lower()
    if not _extract_final_or_any_num(clean, float(case["expected_number"])):
        reasons.append(f"wrong_number(exp={case['expected_number']})")
    for grp in case.get("required_citations_any", []):
        if not any(c.lower() in low for c in grp):
            reasons.append(f"missing_citation_any:{grp}")
    for kw in case.get("required_kws", []):
        if kw.lower() not in low:
            reasons.append(f"missing_kw:{kw}")
    for grp in case.get("required_any_kws", []):
        if not any(k.lower() in low for k in grp):
            reasons.append(f"missing_any_kw:{grp}")
    return len(reasons) == 0, reasons


def call_chat(base_url: str, model: str, prompt: str, use_tools: bool) -> Tuple[str, List[Dict[str, Any]]]:
    url = base_url.rstrip("/") + "/chat/completions"
    body: Dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYS_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.0,
        "repeat_penalty": 1.06,
        "max_tokens": 2048,
    }
    if use_tools:
        body["tools"] = TOOLS
        body["tool_choice"] = "auto"
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    msg = (data.get("choices") or [{}])[0].get("message") or {}
    return str(msg.get("content") or ""), list(msg.get("tool_calls") or [])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--base-url", default="http://127.0.0.1:18096/v1")
    ap.add_argument("--model", default="localcpa")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    if args.self_check:
        assert len(CASES) == 20
        ids = [c["id"] for c in CASES]
        assert len(set(ids)) == 20
        print(f"MultiNiche-20 self-check OK ({len(CASES)} deterministic cases across 4 domains)")
        return 0

    t0 = time.time()
    results: List[Dict[str, Any]] = []
    passed = 0
    for c in CASES:
        content, tcs = call_chat(args.base_url, args.model, c["prompt"], use_tools=(c["mode"] == "tool"))
        ok, reasons = grade_case(c, content, tcs)
        if ok:
            passed += 1
        results.append({"id": c["id"], "domain": c["domain"], "mode": c["mode"], "passed": ok, "reasons": reasons})
        status = "PASS" if ok else f"FAIL ({reasons})"
        print(f"  [{c['id']}] {c['domain']}: {status}", flush=True)

    elapsed = round(time.time() - t0, 1)
    summary = {"benchmark": "MultiNiche-20", "model": args.model, "passed": passed, "total": len(CASES), "elapsed_s": elapsed, "results": results}
    print(f"\nMultiNiche-20: {passed}/{len(CASES)} ({100.0 * passed / len(CASES):.1f}%) in {elapsed}s", flush=True)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
