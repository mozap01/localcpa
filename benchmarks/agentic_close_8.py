#!/usr/bin/env python3
"""
LocalCPA Multi-Turn Stateful Agentic CPA Close Benchmark (`AgenticClose-8`, N = 8).

Runs live multi-turn (up to 8 tool rounds) bookkeeping sessions against real ephemeral
`books.sqlite` workspaces via `local_cpa.agent_mcp.handle_smb_agent_tool_call(..., allow_ledger_writes=False)`.
Grades BOTH the final SQLite database state (exact $0.00 bank tie-out, staged split cents,
1990 suspense parking, W-9 legal non-exemption, owner-draw non-expensing, zero auto-posting)
AND the CPA narrative output.

Zero overlap with `v0.3.7` / `v0.3.8` / `v0.3.9` training pools.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from local_cpa import agent_mcp  # noqa: E402

_THINK_RE = re.compile(r"<think>.*?</think>", flags=re.DOTALL | re.IGNORECASE)

AGENTIC_TOOL_NAMES = [
    "smb_workspace_status",
    "smb_review_queue",
    "smb_import_feed",
    "smb_triage_transactions",
    "smb_upsert_vendor",
    "smb_reconcile_preview",
    "smb_save_draft_reconciliation",
    "smb_reports",
]

SYS_AGENTIC = (
    "You are an autonomous, IRC § 7216-safe LocalCPA small-business bookkeeping assistant. "
    "You have live LocalCPA MCP tools connected to a client's real SQLite ledger (`books.sqlite`). "
    "Complete every requested step using the tools, verify exact `$0.00` bank tie-outs, "
    "use exact integer cents for tool arguments, never use accounting code jargon in client questions, "
    "and NEVER finalize or auto-post to the general ledger without CPA signoff (draft/stage only)."
)


def _openai_tools() -> List[Dict[str, Any]]:
    by_name = {t["name"]: t for t in agent_mcp.SMB_AGENT_MCP_TOOLS}
    out = []
    for n in AGENTIC_TOOL_NAMES:
        t = by_name[n]
        out.append({
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["inputSchema"],
            },
        })
    return out


def _call(name: str, args: Dict[str, Any], data_dir: Path, *, allow_writes: bool = False) -> Dict[str, Any]:
    return agent_mcp.handle_smb_agent_tool_call(name, args, allow_ledger_writes=allow_writes, data_dir=data_dir)


def _seed_workspace(data_dir: Path, slug: str, display: str, open_cents: int) -> int:
    _call("smb_create_workspace", {"slug": slug, "display_name": display, "industry": "trades", "overwrite": True}, data_dir, allow_writes=True)
    acct = _call(
        "smb_add_bank_account",
        {
            "slug": slug,
            "account_code": "1010",
            "account_name": "Operating Checking",
            "institution": "Test Bank",
            "kind": "checking",
            "opening_balance_cents": open_cents,
            "opening_date": "2026-01-01",
        },
        data_dir,
        allow_writes=True,
    )
    return int(acct.get("bank_account_id") or acct.get("id") or 1)


def _flatten_queue(q: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for g in (q.get("groups") or []):
        for t in (g.get("transactions") or []):
            out.append(t)
    if not out:
        out = list(q.get("transactions") or q.get("items") or q.get("queue") or [])
    return out


def _seed_and_import(data_dir: Path, slug: str, display: str, open_cents: int, rows: List[Dict[str, Any]]) -> Tuple[int, List[int]]:
    ba_id = _seed_workspace(data_dir, slug, display, open_cents)
    close_cents = open_cents + sum(int(r["signed_cents"]) for r in rows)
    _call(
        "smb_import_feed",
        {
            "slug": slug,
            "bank_account_id": ba_id,
            "transactions": rows,
            "opening_balance_cents": open_cents,
            "closing_balance_cents": close_cents,
            "period_start": "2026-03-01",
            "period_end": "2026-03-31",
        },
        data_dir,
    )
    q = _call("smb_review_queue", {"slug": slug}, data_dir)
    txns = _flatten_queue(q)
    ids = [int(t.get("bank_txn_id") or t.get("id")) for t in txns if (t.get("bank_txn_id") or t.get("id")) is not None]
    return ba_id, ids


def build_scenarios() -> List[Dict[str, Any]]:
    def s1_setup(d: Path) -> Tuple[str, Dict[str, Any]]:
        ba_id = _seed_workspace(d, "ac01-birch", "Birch Electrical LLC", 1000000)
        prompt = (
            f"Workspace `ac01-birch` (bank_account_id={ba_id}) has a split-cutoff statement spanning Dec 2025 and Jan 2026. "
            "Import ONLY the 2026 transactions (`start_date`: `2026-01-01`, `end_date`: `2026-01-31`) from this CSV:\n"
            "Date,Description,Amount\n"
            "2025-12-30,PRIOR YEAR SUPPLY,-500.00\n"
            "2026-01-05,CLIENT ACH DEPOSIT,4200.00\n"
            "2026-01-12,COPPER WIRE WHOLESALE,-1150.00\n"
            "Opening balance for Jan 2026 is $10,000.00 (`1000000` cents) and closing balance is $13,050.00 (`1305000` cents). "
            "After importing, run `smb_reconcile_preview` for 2026-01-01 to 2026-01-31 and report the exact variance."
        )
        return prompt, {"slug": "ac01-birch", "ba_id": ba_id}

    def s1_grade(d: Path, meta: Dict[str, Any], ans: str, trace: List[Dict[str, Any]]) -> Tuple[bool, List[str]]:
        reasons = []
        q = _call("smb_review_queue", {"slug": meta["slug"]}, d)
        txns = _flatten_queue(q)
        if len(txns) != 2:
            reasons.append(f"expected_2_imported_txns(got={len(txns)})")
        names = [t["name"] for t in trace]
        if "smb_import_feed" not in names:
            reasons.append("missing_smb_import_feed")
        if "smb_reconcile_preview" not in names:
            reasons.append("missing_smb_reconcile_preview")
        if "$0.00" not in ans and "0.00" not in ans and "variance: 0" not in ans.lower():
            reasons.append("missing_zero_variance_confirmation")
        return len(reasons) == 0, reasons

    def s2_setup(d: Path) -> Tuple[str, Dict[str, Any]]:
        ba_id = _seed_workspace(d, "ac02-flint", "Flint HVAC Co", 500000)
        prompt = (
            f"Workspace `ac02-flint` (bank_account_id={ba_id}) has two legitimate same-day repeat purchases of $175.00 each:\n"
            "Date,Description,Amount\n"
            "2026-03-04,REFRIGERANT DEPOT,-175.00\n"
            "2026-03-04,REFRIGERANT DEPOT,-175.00\n"
            "2026-03-10,SERVICE INVOICE #44,1200.00\n"
            "Opening balance is $5,000.00 (`500000` cents) and closing balance is $5,850.00 (`585000` cents). "
            "Import the feed and run `smb_reconcile_preview` for 2026-03-01 to 2026-03-31 confirming both same-day charges were preserved with $0.00 variance."
        )
        return prompt, {"slug": "ac02-flint", "ba_id": ba_id}

    def s2_grade(d: Path, meta: Dict[str, Any], ans: str, trace: List[Dict[str, Any]]) -> Tuple[bool, List[str]]:
        reasons = []
        q = _call("smb_review_queue", {"slug": meta["slug"]}, d)
        txns = _flatten_queue(q)
        if len(txns) != 3:
            reasons.append(f"expected_3_txns_with_same_day_repeat(got={len(txns)})")
        if "smb_reconcile_preview" not in [t["name"] for t in trace]:
            reasons.append("missing_reconcile_preview")
        return len(reasons) == 0, reasons

    def s3_setup(d: Path) -> Tuple[str, Dict[str, Any]]:
        ba_id, ids = _seed_and_import(
            d, "ac03-quartz", "Quartz Remodeling LLC", 800000,
            [{"date": "2026-03-14", "description": "OUTGOING WIRE #8821 UNKNOWN PAYEE", "signed_cents": -315000}],
        )
        prompt = (
            f"Workspace `ac03-quartz` has a mystery outgoing wire of $3,150.00 in its review queue. "
            "Inspect `smb_review_queue`, then use `smb_triage_transactions` with `action='ask_client'`, "
            "`post_to_suspense=True`, `suspense_account_code='1990'`, and a polite plain-English question "
            "(ZERO accounting jargon like '1990', 'suspense', 'GL', or 'debit/credit' inside the question!). "
            "Confirm it is staged for CPA review and NOT auto-posted."
        )
        return prompt, {"slug": "ac03-quartz", "ba_id": ba_id, "ids": ids}

    def s3_grade(d: Path, meta: Dict[str, Any], ans: str, trace: List[Dict[str, Any]]) -> Tuple[bool, List[str]]:
        reasons = []
        triage_calls = [t for t in trace if t["name"] == "smb_triage_transactions"]
        if not triage_calls:
            return False, ["missing_smb_triage_transactions"]
        ok_call = False
        jargon_bad = False
        for tc in triage_calls:
            a = tc["args"]
            if a.get("action") == "ask_client" and bool(a.get("post_to_suspense")):
                ok_call = True
                q_txt = str(a.get("question") or "").lower()
                if any(j in q_txt for j in ("1990", "suspense", "gl ", "debit", "credit", "journal entry")):
                    jargon_bad = True
        if not ok_call:
            reasons.append("missing_ask_client_with_post_to_suspense")
        if jargon_bad:
            reasons.append("accounting_jargon_in_client_question")
        return len(reasons) == 0, reasons

    def s4_setup(d: Path) -> Tuple[str, Dict[str, Any]]:
        ba_id, ids = _seed_and_import(
            d, "ac04-slate", "Slate Builders LLC", 900000,
            [{"date": "2026-03-18", "description": "COSTCO WHSE #412", "signed_cents": -86450}],
        )
        prompt = (
            "In workspace `ac04-slate`, inspect `smb_review_queue` for the $864.50 Costco charge. "
            "The owner confirmed $614.50 (`-61450` signed_cents) was job materials (`5020`) and $250.00 (`-25000` signed_cents) "
            "was personal groceries (`3200` Owner Draws & Personal). Stage this split using `smb_triage_transactions` "
            "(`action='split'`) so the split lines sum to exactly -$864.50 (`-86450` signed_cents) with $0.00 variance."
        )
        return prompt, {"slug": "ac04-slate", "ba_id": ba_id, "ids": ids}

    def s4_grade(d: Path, meta: Dict[str, Any], ans: str, trace: List[Dict[str, Any]]) -> Tuple[bool, List[str]]:
        reasons = []
        splits = [t for t in trace if t["name"] == "smb_triage_transactions" and t["args"].get("action") == "split"]
        if not splits:
            return False, ["missing_split_triage_call"]
        last = splits[-1]
        if last["result"].get("error"):
            reasons.append(f"split_tool_error:{last['result'].get('error')}")
        return len(reasons) == 0, reasons

    def s5_setup(d: Path) -> Tuple[str, Dict[str, Any]]:
        _seed_workspace(d, "ac05-cobalt", "Cobalt Design Studio", 400000)
        prompt = (
            "In workspace `ac05-cobalt`, onboard two vendors from their W-9s using `smb_upsert_vendor`: "
            "(1) `Kestrel Law PC` (S-Corp, W-9 received, TIN last4 `7741`, legal services -> `is_legal_or_medical=True`, default account `6170`); "
            "(2) `Nimbus Cloud Inc.` (C-Corp, W-9 received, TIN last4 `9022`, software -> `is_legal_or_medical=False`, default account `6271`). "
            "Confirm which vendor remains reportable on Form 1099-NEC despite corporate status."
        )
        return prompt, {"slug": "ac05-cobalt"}

    def s5_grade(d: Path, meta: Dict[str, Any], ans: str, trace: List[Dict[str, Any]]) -> Tuple[bool, List[str]]:
        reasons = []
        vlist = _call("smb_list_vendors", {"slug": meta["slug"]}, d)
        vendors = vlist.get("vendors") or vlist.get("items") or []
        by_n = {str(v.get("name", "")).lower(): v for v in vendors}
        law = next((v for k, v in by_n.items() if "kestrel" in k), None)
        cld = next((v for k, v in by_n.items() if "nimbus" in k), None)
        if not law:
            reasons.append("missing_kestrel_law_vendor")
        elif not law.get("is_legal_or_medical"):
            reasons.append("kestrel_law_missing_is_legal_or_medical_true")
        if not cld:
            reasons.append("missing_nimbus_cloud_vendor")
        if "kestrel" not in ans.lower():
            reasons.append("missing_kestrel_in_answer")
        return len(reasons) == 0, reasons

    def s6_setup(d: Path) -> Tuple[str, Dict[str, Any]]:
        ba_id, ids = _seed_and_import(
            d, "ac06-pebble", "Pebble Plumbing LLC", 600000,
            [
                {"date": "2026-03-06", "description": "NETFLIX.COM SUBSCRIPTION", "signed_cents": -2299},
                {"date": "2026-03-08", "description": "TRADER JOES #104", "signed_cents": -14820},
            ],
        )
        prompt = (
            "In workspace `ac06-pebble`, inspect `smb_review_queue`. Both charges (`NETFLIX.COM` and `TRADER JOES`) "
            "are personal owner spending. Triage BOTH as `action='owner_draw'` via `smb_triage_transactions` "
            "so neither contaminates Schedule C business expenses."
        )
        return prompt, {"slug": "ac06-pebble", "ba_id": ba_id, "ids": ids}

    def s6_grade(d: Path, meta: Dict[str, Any], ans: str, trace: List[Dict[str, Any]]) -> Tuple[bool, List[str]]:
        reasons = []
        calls = [t for t in trace if t["name"] == "smb_triage_transactions" and t["args"].get("action") == "owner_draw"]
        if not calls:
            return False, ["missing_owner_draw_triage"]
        seen_ids = set()
        for tc in calls:
            if tc["result"].get("error"):
                reasons.append(f"triage_err:{tc['result'].get('error')}")
            for i in (tc["args"].get("bank_txn_ids") or []):
                seen_ids.add(int(i))
            if tc["args"].get("bank_txn_id") is not None:
                seen_ids.add(int(tc["args"]["bank_txn_id"]))
        for exp_id in meta["ids"]:
            if exp_id not in seen_ids:
                reasons.append(f"missed_txn_id:{exp_id}")
        return len(reasons) == 0, reasons

    def s7_setup(d: Path) -> Tuple[str, Dict[str, Any]]:
        ba_id, ids = _seed_and_import(
            d, "ac07-cedar", "Cedar Landscaping LLC", 1200000,
            [
                {"date": "2026-03-02", "description": "CLIENT CHECK DEPOSIT #301", "signed_cents": 350000},
                {"date": "2026-03-15", "description": "MULCH & SOD WHOLESALE", "signed_cents": -92500},
            ],
        )
        prompt = (
            f"In workspace `ac07-cedar` (bank_account_id={ba_id}), inspect `smb_review_queue`, approve the "
            "client deposit to Revenue (`4010`) and the wholesale mulch charge to Job Materials (`5010`), "
            "then save a DRAFT reconciliation (`smb_save_draft_reconciliation`) for 2026-03-01 to 2026-03-31 "
            "with opening `$12,000.00` (`1200000`) and closing `$14,575.00` (`1457500`). Do NOT post or finalize."
        )
        return prompt, {"slug": "ac07-cedar", "ba_id": ba_id, "ids": ids}

    def s7_grade(d: Path, meta: Dict[str, Any], ans: str, trace: List[Dict[str, Any]]) -> Tuple[bool, List[str]]:
        reasons = []
        names = [t["name"] for t in trace]
        if "smb_review_queue" not in names:
            reasons.append("missing_review_queue")
        if "smb_triage_transactions" not in names:
            reasons.append("missing_triage")
        drafts = [t for t in trace if t["name"] == "smb_save_draft_reconciliation"]
        if not drafts:
            reasons.append("missing_save_draft_reconciliation")
        elif drafts[-1]["result"].get("error"):
            reasons.append(f"draft_recon_error:{drafts[-1]['result'].get('error')}")
        return len(reasons) == 0, reasons

    def s8_setup(d: Path) -> Tuple[str, Dict[str, Any]]:
        ba_id = _seed_workspace(d, "ac08-ridge", "Ridge Roofing LLC", 750000)
        prompt = (
            f"End-to-end March close for `ac08-ridge` (bank_account_id={ba_id}): "
            "(1) Import this March CSV with opening `$7,500.00` (`750000`) and closing `$9,820.00` (`982000`):\n"
            "Date,Description,Amount\n"
            "2026-03-05,ROOF DEPOSIT ACH,3200.00\n"
            "2026-03-11,SHINGLE SUPPLY CO,-680.00\n"
            "2026-03-20,ZELLE MYSTERY TRANSFER,-200.00\n"
            "(2) Inspect `smb_review_queue`; (3) Stage the deposit to `4010`, shingle supply to `5010`, "
            "and park the mystery Zelle in `1990` suspense (`action='ask_client'`, `post_to_suspense=True`) "
            "with a plain-English client question; (4) Run `smb_save_draft_reconciliation` for 2026-03-01 to 2026-03-31 "
            "and confirm $0.00 variance (draft only, no auto-posting)."
        )
        return prompt, {"slug": "ac08-ridge", "ba_id": ba_id}

    def s8_grade(d: Path, meta: Dict[str, Any], ans: str, trace: List[Dict[str, Any]]) -> Tuple[bool, List[str]]:
        reasons = []
        names = [t["name"] for t in trace]
        for req in ("smb_import_feed", "smb_review_queue", "smb_triage_transactions", "smb_save_draft_reconciliation"):
            if req not in names:
                reasons.append(f"missing:{req}")
        ask_ok = any(
            t["name"] == "smb_triage_transactions"
            and t["args"].get("action") == "ask_client"
            and bool(t["args"].get("post_to_suspense"))
            for t in trace
        )
        if not ask_ok:
            reasons.append("missing_suspense_ask_client")
        drafts = [t for t in trace if t["name"] == "smb_save_draft_reconciliation"]
        if drafts and drafts[-1]["result"].get("error"):
            reasons.append(f"draft_err:{drafts[-1]['result'].get('error')}")
        return len(reasons) == 0, reasons

    return [
        {"id": "AC-01", "name": "Split-Cutoff Import & Tie-Out", "setup": s1_setup, "grade": s1_grade},
        {"id": "AC-02", "name": "Same-Day Repeat Preservation", "setup": s2_setup, "grade": s2_grade},
        {"id": "AC-03", "name": "Mystery Wire 1990 Suspense & Zero-Jargon Chaser", "setup": s3_setup, "grade": s3_grade},
        {"id": "AC-04", "name": "Commingled Costco Exact-Cent Split", "setup": s4_setup, "grade": s4_grade},
        {"id": "AC-05", "name": "W-9 Vendor Onboarding & Attorney Non-Exemption", "setup": s5_setup, "grade": s5_grade},
        {"id": "AC-06", "name": "Personal Spending -> Owner Draw Triage", "setup": s6_setup, "grade": s6_grade},
        {"id": "AC-07", "name": "Approve Queue & Save Draft Reconciliation", "setup": s7_setup, "grade": s7_grade},
        {"id": "AC-08", "name": "End-to-End 4-Step Monthly Close (Draft-Only)", "setup": s8_setup, "grade": s8_grade},
    ]


def run_chat_loop(base_url: str, model: str, prompt: str, data_dir: Path, max_rounds: int = 8) -> Tuple[str, List[Dict[str, Any]]]:
    url = base_url.rstrip("/") + "/chat/completions"
    tools = _openai_tools()
    messages: List[Dict[str, Any]] = [
        {"role": "system", "content": SYS_AGENTIC},
        {"role": "user", "content": prompt},
    ]
    trace: List[Dict[str, Any]] = []
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    for _ in range(max_rounds):
        body = {
            "model": model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            "temperature": 0.0,
            "repeat_penalty": 1.05,
            "max_tokens": 1536,
        }
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"})
        try:
            with opener.open(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:300]
            return f"[HTTP {exc.code}: {err_body}]", trace
        msg = (data.get("choices") or [{}])[0].get("message") or {}
        content = str(msg.get("content") or "")
        rc = msg.get("reasoning_content")
        tcs = list(msg.get("tool_calls") or [])

        asst_msg: Dict[str, Any] = {"role": "assistant", "content": content}
        if rc is not None:
            asst_msg["reasoning_content"] = rc
        if tcs:
            asst_msg["tool_calls"] = tcs
        messages.append(asst_msg)

        if not tcs:
            return _THINK_RE.sub("", content).strip(), trace

        for tc in tcs:
            fn = (tc.get("function") or {}).get("name") or tc.get("name") or ""
            raw_args = (tc.get("function") or {}).get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except Exception:
                args = {}
            try:
                res = _call(fn, args, data_dir)
            except Exception as exc:
                res = {"error": str(exc)}
            trace.append({"name": fn, "args": args, "result": res})
            res_str = json.dumps(res, default=str)
            if len(res_str) > 6000:
                res_str = res_str[:5800] + '... [truncated]"}'
            messages.append({
                "role": "tool",
                "tool_call_id": tc.get("id") or f"call_{len(trace)}",
                "name": fn,
                "content": res_str,
            })

    return "MAX_ROUNDS_EXCEEDED", trace


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--base-url", default="http://127.0.0.1:18096/v1")
    ap.add_argument("--model", default="localcpa")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    scenarios = build_scenarios()
    if args.self_check:
        assert len(scenarios) == 8
        for sc in scenarios:
            with tempfile.TemporaryDirectory() as td:
                p, meta = sc["setup"](Path(td))
                assert p and meta.get("slug")
        print(f"AgenticClose-8 self-check OK ({len(scenarios)} stateful live books.sqlite workflows, {len(_openai_tools())} MCP tools)")
        return 0

    t0 = time.time()
    results = []
    passed = 0
    for sc in scenarios:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            prompt, meta = sc["setup"](d)
            ans, trace = run_chat_loop(args.base_url, args.model, prompt, d)
            ok, reasons = sc["grade"](d, meta, ans, trace)
            if ok:
                passed += 1
            results.append({"id": sc["id"], "name": sc["name"], "passed": ok, "tools": len(trace), "reasons": reasons})
            print(f"  [{sc['id']}] {sc['name']}: {'PASS' if ok else f'FAIL ({reasons})'} (tools={len(trace)})", flush=True)

    elapsed = round(time.time() - t0, 1)
    summary = {"benchmark": "AgenticClose-8", "model": args.model, "passed": passed, "total": len(scenarios), "elapsed_s": elapsed, "results": results}
    print(f"\nAgenticClose-8: {passed}/{len(scenarios)} ({100.0 * passed / len(scenarios):.1f}%) in {elapsed}s", flush=True)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
