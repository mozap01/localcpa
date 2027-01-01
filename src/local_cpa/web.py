"""
LocalCPA Zero-Dependency Local Browser Workbench (`localcpa web`).
- Pure Python stdlib (`http.server` + `urllib`) — zero npm, zero CDN, works 100% air-gapped/offline
- Strictly binds to 127.0.0.1 unless --allow-remote-unsafe is explicitly passed
- Static assets loaded from `src/local_cpa/static/` with strict CSP (ZERO 'unsafe-inline')
- Security hardened:
  * Per-session random token required (`X-LocalCPA-Token`) on all `/api/*` endpoints (blocks CSRF & unauthorized local calls)
  * Strict `Host` header allowlist (blocks DNS rebinding)
  * Strict `Origin` header check + `Content-Type: application/json` enforcement on JSON POSTs
  * Dedicated `25 MiB` upload route (`POST /api/smb/import-csv`) with strict `text/csv` / `application/octet-stream` check
  * Server-side workspace slug confinement via `validate_workspace_slug` / `resolve_workspace_paths`
  * Proxy-bypassing (`ProxyHandler({})`), redirect-blocking, IP-verified loopback opener for `/api/chat`
  * Chat tool-calling defaults to read-only (`allow_ledger_writes=False`) unless explicitly opted in
"""
from __future__ import annotations

import hmac
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

from . import __version__, get_default_ledger_path, get_default_rag_db_path
from .calc import TOOL_DEFINITIONS as CALC_TOOLS, dispatch_calc, to_bool
from .classifier import assert_allowed_llm_url, calibration_report, classify_uncovered_payees
from .ledger import (
    _safe_rollback,
    _utc_now_iso,
    budget_vs_actual,
    encumber,
    export_beancount,
    export_csv,
    export_trial_balance_md,
    gasb34_bridge_from_ledger,
    init_ledger,
    post_budget,
    post_entry,
    to_cents,
    trial_balance,
    validate_iso_date,
    verify_chain,
)
from .mcp_server import LEDGER_WRITE_TOOLS, MCP_TOOLS, handle_tool_call, load_system_prompt
from .net_guard import (
    _NoRedirectHandler,
    build_pinned_opener,
    is_loopback_host,
    resolve_and_validate_ip,
    resolve_and_validate_ips,
)
from .packet import build_year_end_packet
from .preferences import (
    get_client_context,
    load_preferences,
    normalize_lan_server_url,
    save_preferences,
    update_client_context,
)
from .writeup_brief import (
    generate_writeup_brief,
    get_saved_writeup_brief,
    parse_client_ramble_to_config,
    save_writeup_brief,
)
from .prior_book_audit import audit_prior_bookkeeper, render_prior_book_audit_md
from .rag import rag_stats, search_index
from .reconcile import (
    compute_reconciliation,
    finalize_reconciliation,
    list_reconciliations,
    save_draft_reconciliation,
    signoff_reconciliation,
)
from .reports import (
    balance_sheet,
    cash_flow_direct,
    entity_lead_sheet,
    estimate_1040_es_safe_harbor,
    firm_overview_dashboard,
    general_ledger_detail,
    profit_and_loss,
    schedule_c_lead_sheet,
)
from .review import (
    approve_transactions,
    exclude_duplicate,
    flag_ask_client,
    get_review_queue,
    import_ask_client_answers,
    is_auto_approve_blocked,
    list_rules,
    list_vendors,
    mark_owner_draw,
    mark_transfer,
    post_ready_transactions,
    reclass_posted_entry,
    resolve_client_answer,
    reverse_and_reopen_txn,
    signoff_review_transactions,
    split_transaction,
    upsert_rule,
    upsert_vendor,
)
from .schema_smb import (
    ensure_smb_schema,
    get_active_period_lock,
    get_workspace_policy,
    has_smb_schema,
    set_period_lock,
    set_workspace_policy,
)
from .setup_wizard import (
    CloudEgressPermissionError,
    configure_mcp_client,
    detect_local_llm_endpoints,
    run_doctor,
)
from .local_llm_runtime import LocalAIRuntimeManager
from .local_voice_runtime import MAX_WAV_BYTES, LocalVoiceRuntimeManager
from .smb_chat_tools import (
    SMB_ASK_TOOLS,
    SMB_SMALL_MODEL_SYSTEM_PROMPT,
    dispatch_smb_ask_tool,
    seed_demo_workspace,
)
from .app_help import (
    APP_HELP_HYBRID_ADDENDUM,
    APP_HELP_PURE_SYSTEM_PROMPT,
    format_app_help_context,
    is_pure_app_help_question,
)
from .client_qa import (
    import_client_answers,
    list_client_qa_history,
    promote_client_answer_to_rule,
)
from .doc_vault import (
    file_supporting_document,
    list_workspace_documents,
    load_workspace_document_file,
    update_document_tags,
)
from .pdf_intake import (
    PDF_MAGIC,
    PdfIntakeDependencyError,
    PdfStatementIdentityMismatchError,
    classify_pdf_for_routing,
    detect_supporting_pdf,
    import_bank_pdf,
    resolve_or_create_routed_account,
)
from .receipt_ocr import DEFAULT_OLLAMA_URL, ocr_receipt
from .roll_forward import roll_forward_workspace
from .receipts import (
    ALLOWED_RECEIPT_MIMES,
    attach_receipt,
    detect_receipt_mime,
    list_receipts,
    match_receipts,
)
from .smb_intake import import_bank_csv, list_bank_csv_presets, list_import_batches, pair_transfers
from .tax_1099 import compute_1099_nec_worksheet, export_ask_client_sheet
from .workspaces import (
    VALID_FILING_STATUSES,
    add_bank_account,
    create_workspace,
    delete_workspace,
    get_workspace,
    list_bank_accounts,
    list_workspaces,
    open_workspace_ledger,
    open_workspace_ledger_ro,
    resolve_workspace_paths,
    validate_workspace_slug,
)

MAX_BODY_BYTES = 1_048_576  # 1 MiB for JSON API calls
MAX_DESKTOP_SAVE_BYTES = 64 * 1024 * 1024  # 64 MiB aligned with desktop_launcher.MAX_SAVE_FILE_BYTES
_DESKTOP_SAVE_KEEPALIVE_SEC = 10.0
MAX_UPLOAD_BYTES = 26_214_400  # 25 MiB strictly for CSV statement uploads

STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_FILES: Dict[str, str] = {
    "styles.css": "text/css; charset=utf-8",
    "app.js": "application/javascript; charset=utf-8",
    "favicon.ico": "image/x-icon",
}
STRICT_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'"
)
SAFE_BULK_SOURCES = frozenset({"client_rule", "firm_rule", "history"})

CALC_EXAMPLES: Dict[str, Dict[str, Any]] = {
    "calc_single_audit": {
        "total_federal_awards": 30000000,
        "low_risk_auditee": True,
        "post_2024_rules": True,
        "programs": [
            {"aln": "20.205", "name": "Highway Planning & Construction", "expenditures": 1400000},
            {"aln": "14.218", "name": "CDBG Entitlement Grants", "expenditures": 420000},
        ],
    },
    "calc_gasb34": {
        "fund_change": 125000,
        "cap_outlay": 480000,
        "depr": 190000,
        "bond_proceeds": 300000,
        "principal_repaid": 85000,
        "unavail_rev_delta": 22000,
    },
    "calc_lease": {"pmt": 75000, "years": 5, "rate": 0.06, "due": True, "idc": 4000, "incentive": 1500, "std": "ASC 842", "schedule": True},
    "calc_sbita": {"pmt": 60000, "years": 4, "rate": 0.05, "prelim": 10000, "impl": 28000, "training": 7500},
    "calc_asc805_ppa": {"purchase_price": 5000000, "fair_value_assets": 4800000, "assumed_liabilities": 900000, "acquisition_fees": 150000},
    "calc_asc740_tax": {"pretax_book_income": 500000, "statutory_rate": 0.21, "perm_favorable": 20000, "perm_unfavorable": 30000, "temp_taxable": 40000, "temp_deductible": 10000},
    "calc_asc606_ssp": {
        "transaction_price": 90000,
        "obligations": [
            {"name": "Software License", "ssp": 60000, "pct_complete": 1.0},
            {"name": "12-Month Support", "ssp": 40000, "pct_complete": 0.25},
        ],
    },
    "calc_tax1040": {"agi": 240000, "year": 2026, "status": "mfj", "itemized_other": 18000, "salt_paid": 32000},
    "calc_macrs": {"cost": 250000, "recovery_years": 5, "year": 1, "convention": "MQ", "quarter": 4},
    "calc_bond": {"face": 1000000, "stated_rate": 0.06, "market_rate": 0.08, "years": 5, "freq": 2, "period": 1},
    "calc_gasb_tax": {"gross_levy": 2000000, "allowance": 40000, "collected_fy": 1700000, "collected_60d": 120000},
    "calc_bank_recon": {"bank_bal": 50000, "book_bal": 52000, "dit": 8000, "osc": 4500, "bank_fee": 150, "unrecorded_deposit": 1650},
    "calc_cecl": {"buckets": [{"amount": 150000, "rate": 0.01}, {"amount": 40000, "rate": 0.05}], "unadj_bal": 1200, "unadj_side": "credit"},
    "calc_asc230": {"net_income": 210000, "depr": 45000, "gain_sale": 12000, "loss_sale": 3000, "ar_delta": 18000, "ap_delta": 9000},
    "calc_depreciation": {"cost": 100000, "salvage": 10000, "useful_life": 5, "method": "ddb", "year": 1},
    "calc_schedule_se": {"net_schedule_c_profit": 140000, "w2_ss_wages": 80000, "year": 2026, "status": "single"},
    "calc_cap_gains": {"ordinary_taxable_income": 90000, "preferential_income": 60000, "year": 2026, "status": "mfj", "magi": 280000},
    "calc_qbi_199a": {"qbi": 180000, "taxable_income_before_qbi": 230000, "w2_wages": 60000, "ubia": 100000, "is_sstb": False, "year": 2026, "status": "single"},
    "calc_scorp_comp": {"net_business_profit_before_salary": 300000, "year": 2026, "status": "mfj", "reasonable_comp_floor": 110000, "is_sstb": False, "health_insurance_premiums": 18000, "want_solo_401k": True},
    "calc_scorp_basis": {"beginning_stock_basis": 25000, "income_items": 10000, "distributions": 20000, "nondeductible_expenses": 3000, "current_year_losses": {"ordinary_loss": 40000}, "beginning_debt_basis": 15000, "bank_guaranteed_loans": 50000},
    "calc_marginal_cliffs": {"agi": 525000, "year": 2026, "status": "mfj", "salt_paid": 45000, "itemized_other": 22000, "charitable_cash": 6000, "pretax_ira_balance": 25000},
    "calc_estimated_penalty": {"current_year_tax": 48000, "prior_year_tax": 40000, "prior_year_agi": 220000, "status": "mfj", "year": 2026, "total_withholding": 16000, "as_of_date": "2026-12-15"},
    "calc_audit_sample": {"book_value": 2500000, "tolerable_misstatement": 125000, "confidence_level": 95, "findings": [{"book_value": 10000, "audit_value": 8500}]},
    "calc_inventory": {"layers": [{"units": 100, "unit_cost": 40}, {"units": 150, "unit_cost": 50}], "units_sold": 140, "method": "fifo", "nrv_per_unit": 48},
    "calc_payroll_je": {"gross_wages": 5000, "federal_withholding": 650, "state_withholding": 200, "ytd_wages_prior": 2000, "suta_rate": "2.7%", "year": 2026},
    "check_je": {
        "lines": [
            {"side": "DR", "account": "Right-of-Use Lease Asset", "amount": 250000},
            {"side": "CR", "account": "Lease Liability", "amount": 250000},
        ]
    },
    "calc_expr": {"expr": "pv_annuity($50,000, 0.06, 5)"},
}


class _PayloadTooLargeError(Exception):
    pass


class _UnsupportedMediaTypeError(Exception):
    pass


class _NotFoundError(Exception):
    pass


def _build_strict_loopback_opener(
    validated_ip: Optional[Union[str, Sequence[str]]] = None,
    orig_host: Optional[str] = None,
) -> urllib.request.OpenerDirector:
    """Return an opener that ignores http_proxy/https_proxy/ALL_PROXY, blocks all redirects,
    and pins TCP connections directly to `validated_ip` (or ordered IP list) when supplied."""
    if validated_ip and orig_host:
        return build_pinned_opener(validated_ip, orig_host, block_redirects=True)
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirectHandler())


def assert_strict_loopback_url(url: str) -> None:
    resolve_and_validate_ip(url, allow_private_lan=False)


def _render_workspace_workpapers_xlsx_bytes(
    slug: str,
    *,
    tax_year: int = 2026,
    data_dir: Optional[Path] = None,
) -> bytes:
    """Render `.xlsx` CPA workpapers strictly in memory (zero disk writes on HTTP GET)."""
    from .packet import get_close_readiness
    from .tax_1099 import compute_1099_nec_worksheet
    from .tax_tables import SUPPORTED_TAX_YEARS, canonical_template_name
    from .workspaces import get_workspace, get_workspace_fiscal_period, resolve_workspace_paths
    from .xlsx_export import render_workpapers_xlsx_bytes

    yr = int(tax_year)
    paths = resolve_workspace_paths(slug, data_dir=data_dir)
    ws = get_workspace(paths.slug, data_dir=data_dir)
    ws_tpl = canonical_template_name(ws.get("template") or "schedule-c-cash")
    start_date, end_date = get_workspace_fiscal_period(ws, tax_year=yr)

    readiness = get_close_readiness(paths.slug, tax_year=yr, data_dir=data_dir)
    chain = verify_chain(paths.books_db)
    lead = (
        schedule_c_lead_sheet(paths.slug, tax_year=yr, data_dir=data_dir)
        if ws_tpl == "schedule-c-cash"
        else entity_lead_sheet(paths.slug, tax_year=yr, template=ws_tpl, data_dir=data_dir)
    )
    pnl = profit_and_loss(paths.slug, start_date=start_date, end_date=end_date, data_dir=data_dir)
    bs = balance_sheet(paths.slug, as_of=end_date, fiscal_year_start=start_date, data_dir=data_dir)
    cf = cash_flow_direct(paths.slug, start_date=start_date, end_date=end_date, data_dir=data_dir)
    effective_1099_year = (
        yr
        if yr in SUPPORTED_TAX_YEARS
        else (min(SUPPORTED_TAX_YEARS) if yr < min(SUPPORTED_TAX_YEARS) else max(SUPPORTED_TAX_YEARS))
    )
    ws_1099 = compute_1099_nec_worksheet(
        paths.slug, tax_year=yr, threshold_tax_year=effective_1099_year, data_dir=data_dir
    )
    all_recons = list_reconciliations(paths.slug, data_dir=data_dir)
    recons = [
        r
        for r in all_recons
        if str(r.get("period_end") or "") >= start_date
        and str(r.get("period_start") or "") <= end_date
    ]
    gl = general_ledger_detail(paths.slug, start_date=start_date, end_date=end_date, data_dir=data_dir)

    return render_workpapers_xlsx_bytes(
        ws=ws,
        tax_year=yr,
        chain=chain,
        readiness_verdict=str(readiness["verdict"]),
        readiness_reasons=list(readiness.get("blockers") or []),
        lead=lead,
        pnl=pnl,
        bs=bs,
        cf=cf,
        ws_1099=ws_1099,
        reconciliations=recons,
        gl_lines=gl["lines"],
    )


_INSTITUTIONAL_TOOL_KEYWORDS: Dict[str, tuple[str, ...]] = {
    "calc_lease": ("lease", "842", "gasb 87", "rou", "right-of-use", "lessee", "annuity", "lessor"),
    "calc_sbita": ("sbita", "gasb 96", "subscription", "preliminary", "implementation"),
    "calc_single_audit": ("single audit", "2 cfr", "200.501", "200.518", "type a", "type b", "federal award", "sefa", "low-risk", "auditee", "omb"),
    "calc_gasb34": ("gasb 34", "gasb34", "government-wide", "governmental fund", "modified accrual", "net position", "conversion bridge"),
    "calc_gasb_tax": ("gasb 33", "60-day", "60 day", "property tax", "levy", "unavailable", "deferred inflow"),
    "calc_bond": ("bond", "835", "effective interest", "coupon", "stated rate", "market rate", "premium", "discount", "face value"),
    "calc_asc805_ppa": ("805", "ppa", "purchase price", "goodwill", "bargain purchase", "acquisition", "m&a", "business combination"),
    "calc_asc740_tax": ("740", "deferred tax", "dta", "dtl", "valuation allowance", "nol", "temporary diff", "permanent diff", "effective tax rate"),
    "calc_asc606_ssp": ("606", "ssp", "standalone selling", "performance obligation", "transaction price", "deferred revenue", "contract liability"),
    "calc_asc230": ("230", "cash flow", "operating activities", "indirect method", "working capital"),
    "calc_cecl": ("326", "cecl", "credit loss", "aging", "allowance for doubtful", "bad debt"),
    "calc_depreciation": ("360", "depreciation", "straight-line", "ddb", "double-declining", "syd", "sum-of-the-years", "salvage", "useful life", "units of production"),
    "calc_macrs": ("macrs", "168", "pub 946", "pub. 946", "half-year", "mid-quarter", "recovery period", "5-year", "7-year", "table a-"),
    "calc_inventory": ("330", "inventory", "fifo", "lifo", "weighted average", "lcnrv", "lower of cost", "cogs", "ending inventory"),
    "calc_payroll_je": ("payroll", "fica", "futa", "suta", "3101", "3111", "withholding", "gross wages", "net pay"),
    "calc_tax1040": (
        "form 1040",
        "1040",
        "ordinary-income bracket",
        "ordinary-income",
        "ordinary income",
        "taxable income",
        "tax bracket",
        "standard deduction",
        "itemized",
        "salt",
        "obbba",
        "mortgage",
        "married filing",
        "single filer",
        "filing status",
        "mfj",
        "mfs",
        "head of household",
        "bracket",
        "federal income tax",
        "senior deduction",
        "age 65",
        "charitable",
        "section 68",
        "irc 68",
    ),
    "calc_schedule_se": ("schedule se", "self-employment", "se tax", "oasdi", "92.35", "8959", "additional medicare", "schedule c"),
    "calc_cap_gains": ("capital gain", "ltcg", "qualified dividend", "8960", "niit", "3.8%", "1(h)", "preferential"),
    "calc_qbi_199a": ("199a", "qbi", "qualified business", "sstb", "ubia", "w-2 wage"),
    "calc_scorp_comp": (
        "s-corp",
        "s corp",
        "reasonable comp",
        "reasonable salary",
        "solo 401k",
        "solo 401(k)",
        "401(k)",
        "2% shareholder",
        "box 5",
        "1120-s",
        "2/7",
        "officer salary",
    ),
    "calc_scorp_basis": (
        "7203",
        "form 7203",
        "stock basis",
        "debt basis",
        "s-corp basis",
        "s corp basis",
        "1366",
        "1367",
        "1368",
        "suspended loss",
        "bank-guaranteed",
        "guaranteed loan",
        "1.1367-1(g)",
    ),
    "calc_marginal_cliffs": (
        "marginal rate",
        "emtr",
        "effective marginal",
        "salt torpedo",
        "salt phaseout",
        "year-end",
        "year end",
        "dec 31",
        "december 31",
        "aca cliff",
        "400% fpl",
        "backdoor roth",
        "pro-rata",
        "cliff",
        "deferral",
    ),
    "calc_estimated_penalty": (
        "2210",
        "form 2210",
        "6654",
        "underpayment",
        "estimated tax penalty",
        "estimated penalty",
        "withholding cure",
        "bonus withholding",
        "safe harbor",
        "1040-es",
        "6621",
    ),
    "calc_bank_recon": ("bank recon", "reconcil", "deposit in transit", "outstanding check", "nsf", "book balance", "bank balance"),
    "calc_audit_sample": ("530", "mus", "monetary unit", "audit sampl", "tolerable misstatement", "tainting", "sampling interval", "upper misstatement"),
    "audit_bank_csv": ("csv", "bank statement", "tie-out", "tie out"),
    "audit_gl_anomalies": ("240", "anomaly", "anomalies", "benford", "weekend", "journal entry test", "jet"),
    "ledger_init": ("init", "initialize ledger", "create ledger"),
    "ledger_post": ("post entry", "post journal", "record journal", "post $"),
    "ledger_reverse": ("reverse", "reversing"),
    "ledger_trial_balance": ("trial balance", "ledger balance"),
    "ledger_verify_chain": ("verify chain", "hash chain", "tamper"),
    "ledger_gasb34_bridge": ("ledger bridge", "gasb34 bridge"),
    "ledger_post_budget": ("budget", "appropriation", "estimated revenue"),
    "ledger_encumber": ("encumber", "encumbrance", "purchase order"),
    "ledger_liquidate_encumbrance": ("liquidate", "vouch"),
    "ledger_budget_vs_actual": ("budget vs actual", "budget-to-actual", "variance"),
    "ledger_export": ("beancount", "export"),
    "rag_stats": ("rag stats", "corpus stats", "indexed documents"),
}

_CORE_INSTITUTIONAL_TOOLS = ("calc_expr", "check_je", "rag_search")


def _select_institutional_tools(
    query_text: str,
    all_tools: List[Dict[str, Any]],
    *,
    max_tools: int = 10,
) -> List[Dict[str, Any]]:
    """
    Deterministically select the most relevant Institutional CPA tools (`<= max_tools`)
    for `query_text` so 4B–8B local models keep prompt prefill compact (<2K tokens)
    and never overflow default 4K context windows.
    """
    if len(all_tools) <= max_tools:
        return list(all_tools)

    q_low = (query_text or "").lower()
    q_words = set(re.findall(r"[a-z0-9]{3,}", q_low))
    by_name = {t["function"]["name"]: t for t in all_tools}

    scored: List[tuple[int, int, str]] = []
    for idx, t in enumerate(all_tools):
        name = t["function"]["name"]
        if name in _CORE_INSTITUTIONAL_TOOLS:
            continue
        score = 0
        if name.lower() in q_low:
            score += 20
        for kw in _INSTITUTIONAL_TOOL_KEYWORDS.get(name, ()):
            if kw in q_low:
                score += 8 if " " in kw or len(kw) >= 4 else 5
        desc_words = set(re.findall(r"[a-z0-9]{4,}", (t["function"].get("description") or "").lower()))
        overlap = len(q_words & desc_words)
        score += min(overlap, 4)
        if score > 0:
            scored.append((score, -idx, name))

    scored.sort(reverse=True)
    chosen_names: List[str] = []
    budget_specific = max(1, max_tools - len(_CORE_INSTITUTIONAL_TOOLS))
    for _, _, name in scored[:budget_specific]:
        if name not in chosen_names:
            chosen_names.append(name)

    # Always include lightweight universal helpers (`calc_expr`, `check_je`, `rag_search`)
    for core_name in _CORE_INSTITUTIONAL_TOOLS:
        if core_name in by_name and core_name not in chosen_names and len(chosen_names) < max_tools:
            chosen_names.append(core_name)

    # If the prompt was completely generic (0 specific hits), add common core calculators up to max_tools
    if len(chosen_names) <= len(_CORE_INSTITUTIONAL_TOOLS):
        for fallback_name in ("calc_tax1040", "calc_schedule_se", "calc_qbi_199a", "calc_lease", "calc_single_audit", "ledger_trial_balance"):
            if fallback_name in by_name and fallback_name not in chosen_names and len(chosen_names) < max_tools:
                chosen_names.append(fallback_name)

    return [by_name[n] for n in chosen_names if n in by_name]


def _format_tool_trace_fallback(tool_trace: List[Dict[str, Any]]) -> str:
    """Format verified tool outputs deterministically if a small model emits an empty final prose turn."""
    lines = ["**Verified Deterministic Tool Results:**", ""]
    for item in tool_trace:
        res = item.get("result")
        lines.append(f"### `{item['tool']}`")
        if isinstance(res, dict):
            for k, v in list(res.items())[:16]:
                if isinstance(v, (dict, list)):
                    lines.append(f"- **{k}:** `{json.dumps(v)}`")
                else:
                    lines.append(f"- **{k}:** {v}")
        else:
            lines.append(f"- {res}")
        lines.append("")
    return "\n".join(lines).strip()


def _openai_tool_schemas(allow_ledger_writes: bool) -> List[Dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["inputSchema"],
            },
        }
        for t in MCP_TOOLS
        if allow_ledger_writes or t["name"] not in LEDGER_WRITE_TOOLS
    ]


_THINK_TAG_RE = re.compile(r"<think>(.*?)</think>", flags=re.DOTALL | re.IGNORECASE)
_CLOSE_THINK_RE = re.compile(r"^(.*?)</think>", flags=re.DOTALL | re.IGNORECASE)
_OPEN_THINK_RE = re.compile(r"<think>(.*)$", flags=re.DOTALL | re.IGNORECASE)


def _extract_think_blocks(content: str) -> tuple[str, List[str]]:
    """Strip `<think>...</think>` blocks (including prefix-injected `...</think>` and unclosed `<think>...`) from prose."""
    raw = str(content or "")
    thoughts = [m.strip() for m in _THINK_TAG_RE.findall(raw) if m.strip()]
    cleaned = _THINK_TAG_RE.sub("", raw)
    m_close = _CLOSE_THINK_RE.search(cleaned)
    if m_close:
        prefix = m_close.group(1).strip()
        if prefix:
            thoughts.insert(0, prefix)
        cleaned = cleaned[m_close.end():]
    m_open = _OPEN_THINK_RE.search(cleaned)
    if m_open:
        tail = m_open.group(1).strip()
        if tail:
            thoughts.append(tail)
        cleaned = cleaned[:m_open.start()]
    return cleaned.strip(), thoughts


def _ollama_native_chat_url(base_url: str) -> Optional[str]:
    """Return Ollama's native `/api/chat` URL when `base_url` targets an Ollama port (`:11434`) or `/api` root."""
    parsed = urllib.parse.urlparse(base_url.strip())
    path_clean = parsed.path.rstrip("/")
    if parsed.port != 11434 and not path_clean.endswith("/api"):
        return None
    root = f"{parsed.scheme}://{parsed.netloc}{path_clean}"
    if root.endswith("/v1"):
        root = root[:-3]
    if root.endswith("/api"):
        return root + "/chat"
    return root + "/api/chat"


def run_local_llm_chat(
    base_url: str,
    model: str,
    user_message: str,
    history: Optional[List[Dict[str, Any]]] = None,
    ledger_path: Optional[Path] = None,
    rag_path: Optional[Path] = None,
    allow_ledger_writes: bool = False,
    max_turns: int = 4,
    max_tokens: int = 4096,
    system_prompt: Optional[str] = None,
    *,
    workspace_slug: Optional[str] = None,
    data_dir: Optional[Path] = None,
    allow_private_lan: bool = False,
    no_think: bool = False,
    tool_scope: Optional[str] = None,
    on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """
    Run a proxy-free, redirect-blocked, loopback-only (or opt-in RFC-1918 LAN) multi-turn
    tool-calling chat.

    When `workspace_slug` is provided (and `tool_scope != "institutional"`), defaults to
    the compact 8-tool read-only `SMB_ASK_TOOLS` + `SMB_SMALL_MODEL_SYSTEM_PROMPT` bound
    server-side to `workspace_slug` so 4B–8B laptop models remain fast and accurate.
    """
    def _emit(ev: Dict[str, Any]) -> None:
        if on_event is not None:
            on_event(ev)

    validated_ips, orig_host, _port = resolve_and_validate_ips(base_url, allow_private_lan=allow_private_lan)

    scope_norm = (tool_scope or "").strip().lower()
    use_smb_scope = bool(workspace_slug) and scope_norm != "institutional"
    clean_slug = validate_workspace_slug(workspace_slug) if workspace_slug else None

    endpoint = base_url.rstrip("/") + "/chat/completions"
    ollama_url = _ollama_native_chat_url(base_url) if (no_think or on_event is not None) else None
    use_ollama_native = ollama_url is not None

    if use_smb_scope:
        sys_prompt = SMB_SMALL_MODEL_SYSTEM_PROMPT if system_prompt is None else system_prompt
        tools = list(SMB_ASK_TOOLS)
    else:
        sys_prompt = load_system_prompt() if system_prompt is None else system_prompt
        all_inst_tools = _openai_tool_schemas(allow_ledger_writes=allow_ledger_writes)
        hist_tail = " ".join(
            str(h.get("content", ""))
            for h in (history or [])[-2:]
            if isinstance(h.get("content"), str)
        )
        tools = _select_institutional_tools(f"{hist_tail}\n{user_message}", all_inst_tools, max_tools=10)
        # Nudge local models (4B-35B) when a federal tax calculator is top-ranked so they
        # pass raw statutory inputs to the deterministic engine instead of attempting stale mental tax math.
        _TAX_ROUTING_TOOLS = {
            "calc_tax1040": (
                "For Form 1040 / ordinary tax calculations, you MUST call `calc_tax1040` first. "
                "When AGI is given, pass `agi` and raw inputs (`year`, `status`, `salt_paid`, `itemized_other`, "
                "`charitable_cash`, `seniors_65_plus`, `mortgage_interest`, `mortgage_acquisition_debt`, `apply_irc_68`) "
                "directly — NEVER pre-compute taxable income or standard deductions from memory."
            ),
            "calc_scorp_comp": (
                "For S-Corp salary, Solo 401(k), >2% health insurance Box 5, or Sole Prop comparison, you MUST call "
                "`calc_scorp_comp` first with raw inputs. NEVER invent `reasonable_comp_floor` or `is_sstb` if omitted."
            ),
            "calc_scorp_basis": (
                "For Form 7203 S-Corp stock/debt basis, debt restoration, loan repayments, or suspended losses, "
                "you MUST call `calc_scorp_basis` first. Put existing loan face value in `debt_face_value` (not `new_direct_shareholder_loans`)."
            ),
            "calc_marginal_cliffs": (
                "For year-end effective marginal tax rate (EMTR), SALT phaseout torpedo, $10k deferral savings, "
                "or ACA 400% FPL cliff questions, you MUST call `calc_marginal_cliffs` first with `agi`, `year`, `status`, "
                "and any `salt_paid`, `itemized_other`, `charitable_cash`, `aca_marketplace_plan`, `household_size`."
            ),
            "calc_estimated_penalty": (
                "For Form 2210 / IRC § 6654 estimated tax underpayment penalty or December W-2/IRA withholding cure, "
                "you MUST call `calc_estimated_penalty` first with `current_year_tax`, `prior_year_tax`, `prior_year_agi`, "
                "`total_withholding`, `estimated_payments`, and `as_of_date`."
            ),
            "calc_qbi_199a": (
                "For IRC § 199A QBI deduction, you MUST call `calc_qbi_199a` first. NEVER invent `is_sstb` if the prompt omits it."
            ),
            "calc_cap_gains": (
                "For LTCG / Qualified Dividends + 3.8% NIIT, you MUST call `calc_cap_gains` first and pass `magi` whenever given."
            ),
        }
        top_tool_name = tools[0].get("function", {}).get("name") if tools else None
        if top_tool_name in _TAX_ROUTING_TOOLS:
            nudge = (
                "\n\nMANDATORY TOOL ROUTING: "
                + _TAX_ROUTING_TOOLS[top_tool_name]
                + " NEVER compute federal tax brackets, phaseouts, or penalties from memory."
            )
            if "MANDATORY TOOL ROUTING" not in (sys_prompt or ""):
                sys_prompt = (sys_prompt or "") + nudge

    # Deterministic LocalCPA product-help grounding (zero schema-token bloat on SMB_ASK_TOOLS).
    # Pure app-usage questions answer directly from exact UI snippets without spurious SQL tool calls;
    # hybrid questions ("how do I bulk approve my 39 ready payees?") keep tools + inject exact UI steps.
    app_help_ctx = format_app_help_context(user_message)
    if app_help_ctx:
        if system_prompt is None and is_pure_app_help_question(user_message):
            sys_prompt = APP_HELP_PURE_SYSTEM_PROMPT + "\n\n" + app_help_ctx
            tools = []
        else:
            sys_prompt = (sys_prompt or "") + APP_HELP_HYBRID_ADDENDUM + "\n\n" + app_help_ctx

    _emit({
        "event": "start",
        "model": model,
        "tool_scope": "smb" if use_smb_scope else "institutional",
        "tool_count": len(tools),
        "no_think": bool(no_think),
    })

    openai_sys_prompt = sys_prompt
    if no_think and openai_sys_prompt and not openai_sys_prompt.lstrip().startswith("/no_think"):
        openai_sys_prompt = "/no_think\n" + openai_sys_prompt

    messages: List[Dict[str, Any]] = []
    ollama_messages: List[Dict[str, Any]] = []
    if openai_sys_prompt:
        messages.append({"role": "system", "content": openai_sys_prompt})
    if sys_prompt:
        ollama_messages.append({"role": "system", "content": sys_prompt})
    for h in (history or [])[-8:]:
        if h.get("role") in ("user", "assistant") and isinstance(h.get("content"), str):
            messages.append({"role": h["role"], "content": h["content"]})
            ollama_messages.append({"role": h["role"], "content": h["content"]})
    messages.append({"role": "user", "content": user_message})
    ollama_messages.append({"role": "user", "content": user_message})

    opener = _build_strict_loopback_opener(validated_ips, orig_host)
    tool_trace: List[Dict[str, Any]] = []
    reasoning_trace: List[str] = []

    for turn_zero in range(max_turns):
        turn_num = turn_zero + 1
        _emit({"event": "llm_turn", "turn": turn_num, "model": model})
        msg: Dict[str, Any] = {}
        used_native_this_turn = False

        if use_ollama_native and ollama_url is not None:
            stream_native = on_event is not None
            ollama_payload: Dict[str, Any] = {
                "model": model,
                "messages": ollama_messages,
                "think": not no_think,
                "stream": stream_native,
                "options": {
                    "temperature": 0,
                    "num_predict": max_tokens,
                    "num_ctx": 16384,
                },
            }
            if tools:
                ollama_payload["tools"] = tools
            req_native = urllib.request.Request(
                ollama_url,
                data=json.dumps(ollama_payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            try:
                with opener.open(req_native, timeout=180) as r:
                    if stream_native:
                        content_parts: List[str] = []
                        thinking_parts: List[str] = []
                        streamed_tcalls: List[Dict[str, Any]] = []
                        thinking_chars = 0
                        last_reported_thinking = 0
                        stream_bytes = 0
                        max_stream_bytes = 16 * 1024 * 1024
                        while True:
                            remaining = max_stream_bytes - stream_bytes
                            raw_line = r.readline(remaining + 1)
                            if not raw_line:
                                break
                            stream_bytes += len(raw_line)
                            if stream_bytes > max_stream_bytes:
                                raise ValueError("Streaming LLM response exceeded 16 MiB safety limit.")
                            line_str = raw_line.decode("utf-8", errors="replace").strip()
                            if not line_str:
                                continue
                            chunk = json.loads(line_str)
                            cmsg = chunk.get("message") or {}
                            th_piece = cmsg.get("thinking") or ""
                            if th_piece:
                                thinking_parts.append(th_piece)
                                thinking_chars += len(th_piece)
                                if last_reported_thinking == 0 or (thinking_chars - last_reported_thinking) >= 120:
                                    last_reported_thinking = thinking_chars
                                    _emit({"event": "thinking", "chars": thinking_chars, "turn": turn_num})
                            ct_piece = cmsg.get("content") or ""
                            if ct_piece:
                                content_parts.append(ct_piece)
                                _emit({"event": "delta", "text": ct_piece, "turn": turn_num})
                            if cmsg.get("tool_calls"):
                                streamed_tcalls.extend(cmsg["tool_calls"])
                        msg = {
                            "role": "assistant",
                            "content": "".join(content_parts),
                            "thinking": "".join(thinking_parts),
                            "tool_calls": streamed_tcalls,
                        }
                    else:
                        resp = json.loads(_read_bounded_resp(r).decode("utf-8"))
                        msg = resp.get("message") or {}
                used_native_this_turn = True
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    use_ollama_native = False
                else:
                    raise

        if not used_native_this_turn:
            stream_openai = on_event is not None
            payload: Dict[str, Any] = {
                "model": model,
                "messages": messages,
                "temperature": 0,
                "dry_multiplier": 0.0,
                "max_tokens": max_tokens,
            }
            if tools:
                payload["tools"] = tools
            if stream_openai:
                payload["stream"] = True
            if no_think:
                # Preserve reasoning_effort="low" alongside enable_thinking=False so
                # Muse-Glimmer-1.5 Jinja never resets to xhigh when per-request kwargs override server defaults.
                payload["chat_template_kwargs"] = {
                    "enable_thinking": False,
                    "reasoning_effort": "low",
                }
            req = urllib.request.Request(
                endpoint,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with opener.open(req, timeout=180) as r:
                hdrs = getattr(r, "headers", None)
                ctype = (hdrs.get("Content-Type") or "").lower() if hdrs is not None else ""
                if stream_openai and "text/event-stream" in ctype:
                    content_parts_oa: List[str] = []
                    thinking_parts_oa: List[str] = []
                    tc_by_idx: Dict[int, Dict[str, Any]] = {}
                    thinking_chars_oa = 0
                    last_reported_thinking_oa = 0
                    stream_bytes_oa = 0
                    max_stream_bytes_oa = 16 * 1024 * 1024
                    while True:
                        remaining_oa = max_stream_bytes_oa - stream_bytes_oa
                        raw_line_oa = r.readline(remaining_oa + 1)
                        if not raw_line_oa:
                            break
                        stream_bytes_oa += len(raw_line_oa)
                        if stream_bytes_oa > max_stream_bytes_oa:
                            raise ValueError("Streaming LLM response exceeded 16 MiB safety limit.")
                        line_str_oa = raw_line_oa.decode("utf-8", errors="replace").strip()
                        if not line_str_oa or line_str_oa.startswith(":"):
                            continue
                        if not line_str_oa.startswith("data:"):
                            continue
                        data_str_oa = line_str_oa[5:].strip()
                        if not data_str_oa:
                            continue
                        if data_str_oa == "[DONE]":
                            break
                        chunk_oa = json.loads(data_str_oa)
                        choices_oa = chunk_oa.get("choices") or []
                        if not choices_oa or not isinstance(choices_oa[0], dict):
                            continue
                        delta_oa = choices_oa[0].get("delta") or {}
                        th_piece_oa = (
                            delta_oa.get("reasoning_content")
                            or delta_oa.get("reasoning")
                            or delta_oa.get("thinking")
                            or ""
                        )
                        if th_piece_oa:
                            thinking_parts_oa.append(th_piece_oa)
                            thinking_chars_oa += len(th_piece_oa)
                            if (
                                last_reported_thinking_oa == 0
                                or (thinking_chars_oa - last_reported_thinking_oa) >= 120
                            ):
                                last_reported_thinking_oa = thinking_chars_oa
                                _emit({"event": "thinking", "chars": thinking_chars_oa, "turn": turn_num})
                        ct_piece_oa = delta_oa.get("content") or ""
                        if ct_piece_oa:
                            content_parts_oa.append(ct_piece_oa)
                            _emit({"event": "delta", "text": ct_piece_oa, "turn": turn_num})
                        for tc_delta in delta_oa.get("tool_calls") or []:
                            if not isinstance(tc_delta, dict):
                                continue
                            tc_idx = int(tc_delta.get("index", 0))
                            tc_entry = tc_by_idx.setdefault(
                                tc_idx,
                                {
                                    "id": "",
                                    "type": "function",
                                    "function": {"name": "", "arguments": ""},
                                },
                            )
                            if tc_delta.get("id"):
                                tc_entry["id"] = str(tc_delta["id"])
                            if tc_delta.get("type"):
                                tc_entry["type"] = str(tc_delta["type"])
                            fn_delta = tc_delta.get("function") or {}
                            if isinstance(fn_delta, dict):
                                if fn_delta.get("name"):
                                    tc_entry["function"]["name"] += str(fn_delta["name"])
                                if fn_delta.get("arguments"):
                                    tc_entry["function"]["arguments"] += str(fn_delta["arguments"])
                    msg = {
                        "role": "assistant",
                        "content": "".join(content_parts_oa),
                        "reasoning_content": "".join(thinking_parts_oa),
                        "tool_calls": [tc_by_idx[k] for k in sorted(tc_by_idx)],
                    }
                else:
                    resp = json.loads(_read_bounded_resp(r).decode("utf-8"))
                    msg = resp["choices"][0]["message"]

        turn_thoughts: List[str] = []
        extra_reasoning = msg.get("thinking") or msg.get("reasoning_content") or msg.get("reasoning")
        if isinstance(extra_reasoning, str) and extra_reasoning.strip():
            turn_thoughts.append(extra_reasoning.strip())

        raw_content = msg.get("content") or ""
        clean_content, think_blocks = _extract_think_blocks(raw_content)
        for tb in think_blocks:
            if tb and tb not in turn_thoughts:
                turn_thoughts.append(tb)
        if turn_thoughts:
            reasoning_trace.extend(turn_thoughts)

        tcalls = msg.get("tool_calls") or []
        if not tcalls:
            if not clean_content:
                if tool_trace:
                    clean_content = _format_tool_trace_fallback(tool_trace)
                else:
                    raise RuntimeError(
                        f"The offline AI assistant ('{model}') returned an empty reply — "
                        "try asking again or check that Private Offline AI is still running in Setup & Connections."
                    )
            out: Dict[str, Any] = {
                "reply": clean_content,
                "tool_trace": tool_trace,
                "reasoning_trace": reasoning_trace,
                "tool_scope": "smb" if use_smb_scope else "institutional",
            }
            if clean_slug:
                out["workspace_slug"] = clean_slug
            _emit({"event": "done", "result": out})
            return out

        openai_tcalls: List[Dict[str, Any]] = []
        ollama_tcalls: List[Dict[str, Any]] = []
        parsed_calls: List[tuple[str, Dict[str, Any], str]] = []

        for idx, tc in enumerate(tcalls):
            fn_obj = tc.get("function") or {}
            fn = str(fn_obj.get("name") or "")
            raw_args = fn_obj.get("arguments")
            if isinstance(raw_args, dict):
                parsed_args: Any = dict(raw_args)
            elif isinstance(raw_args, str):
                try:
                    parsed_args = json.loads(raw_args) if raw_args.strip() else {}
                except json.JSONDecodeError:
                    parsed_args = {}
            else:
                parsed_args = {}
            if not isinstance(parsed_args, dict):
                parsed_args = {}
            call_id = str(tc.get("id") or f"{fn}_{idx}")
            openai_tcalls.append({
                "id": call_id,
                "type": "function",
                "function": {"name": fn, "arguments": json.dumps(parsed_args)},
            })
            ollama_tcalls.append({
                "id": call_id,
                "function": {"index": idx, "name": fn, "arguments": dict(parsed_args)},
            })
            parsed_calls.append((fn, parsed_args, call_id))

        asst_openai_msg: Dict[str, Any] = {
            "role": "assistant",
            "content": clean_content,
            "tool_calls": openai_tcalls,
        }
        asst_ollama_msg: Dict[str, Any] = {
            "role": "assistant",
            "content": clean_content,
            "tool_calls": ollama_tcalls,
        }
        if turn_thoughts and not no_think:
            joined_thoughts = "\n\n".join(turn_thoughts)
            asst_openai_msg["reasoning_content"] = joined_thoughts
            asst_ollama_msg["thinking"] = joined_thoughts
        messages.append(asst_openai_msg)
        ollama_messages.append(asst_ollama_msg)

        for fn, parsed_args, call_id in parsed_calls:
            # Strip model-supplied db_path and slug so chat strictly uses the server's configured workspace DBs
            parsed_args.pop("db_path", None)
            if use_smb_scope:
                parsed_args.pop("slug", None)
            _emit({"event": "tool_start", "tool": fn, "args": dict(parsed_args), "turn": turn_num})
            t_tool0 = time.perf_counter()
            try:
                if use_smb_scope:
                    assert clean_slug is not None
                    result = dispatch_smb_ask_tool(
                        fn,
                        parsed_args,
                        slug=clean_slug,
                        data_dir=data_dir,
                        rag_path=rag_path,
                    )
                else:
                    result = handle_tool_call(
                        fn,
                        parsed_args,
                        allow_ledger_writes=allow_ledger_writes,
                        default_ledger_path=ledger_path,
                        default_rag_path=rag_path,
                        data_dir=data_dir,
                    )
            except Exception as exc:
                result = {"error": f"{type(exc).__name__}: {exc}"}
            tool_ms = int(round((time.perf_counter() - t_tool0) * 1000))
            _emit({
                "event": "tool_done",
                "tool": fn,
                "elapsed_ms": tool_ms,
                "has_error": isinstance(result, dict) and "error" in result,
                "turn": turn_num,
            })
            tool_trace.append({"tool": fn, "args": parsed_args, "result": result})
            result_json = json.dumps(result, default=str)
            messages.append({"role": "tool", "tool_call_id": call_id, "content": result_json})
            ollama_messages.append({"role": "tool", "tool_name": fn, "content": result_json})

    out = {
        "reply": "Reached maximum tool-call turns; inspect tool_trace above.",
        "tool_trace": tool_trace,
        "reasoning_trace": reasoning_trace,
        "tool_scope": "smb" if use_smb_scope else "institutional",
    }
    if clean_slug:
        out["workspace_slug"] = clean_slug
    _emit({"event": "done", "result": out})
    return out


def _parse_int_strict(val: Any, field: str) -> int:
    if isinstance(val, bool):
        raise ValueError(f"{field} must be an integer, got boolean")
    if isinstance(val, int):
        return val
    if isinstance(val, str) and re.fullmatch(r"-?\d+", val.strip()):
        return int(val.strip())
    raise ValueError(f"{field} must be an integer, got {val!r}")


def _parse_optional_int(val: Any, field: str) -> Optional[int]:
    if val is None or val == "":
        return None
    return _parse_int_strict(val, field)


def _parse_cents_field(
    data: Dict[str, Any],
    cents_key: str,
    dollars_key: Optional[str] = None,
    *,
    default: Optional[int] = None,
    required: bool = False,
) -> Optional[int]:
    if cents_key in data and data[cents_key] is not None and data[cents_key] != "":
        return _parse_int_strict(data[cents_key], cents_key)
    if dollars_key and dollars_key in data and data[dollars_key] is not None and data[dollars_key] != "":
        return to_cents(data[dollars_key])
    if required:
        label = f"{cents_key} or {dollars_key}" if dollars_key else cents_key
        raise ValueError(f"Missing required monetary field: {label}")
    return default


def _qs_first(qs: Dict[str, List[str]], key: str, default: Optional[str] = None) -> Optional[str]:
    vals = qs.get(key)
    if not vals:
        return default
    v = vals[0].strip()
    return v if v != "" else default


def _require_slug_from_qs(qs: Dict[str, List[str]]) -> str:
    raw = _qs_first(qs, "slug")
    if not raw:
        raise ValueError("Missing required query parameter 'slug'.")
    return validate_workspace_slug(raw)


def _require_slug_from_body(body: Dict[str, Any]) -> str:
    raw = body.get("slug")
    if not raw or not isinstance(raw, str):
        raise ValueError("Missing required field 'slug'.")
    return validate_workspace_slug(raw)


def _effective_allow_private_lan(requested: bool, *, data_dir: Optional[Path] = None) -> bool:
    """Permit private LAN egress only when BOTH requested AND explicitly enabled in preferences."""
    if not requested:
        return False
    return load_preferences(data_dir=data_dir).get("lan_server_enabled") is True


_GITHUB_LATEST_RELEASE_API_URL = "https://api.github.com/repos/mozap01/localcpa/releases/latest"
_GITHUB_LATEST_RELEASE_WEB_URL = "https://github.com/mozap01/localcpa/releases/latest"
_GITHUB_ALLOWED_RELEASE_PREFIX = "https://github.com/mozap01/localcpa/releases/"


def _parse_semver_parts(ver: str) -> Optional[Tuple[Tuple[int, ...], int]]:
    clean = str(ver or "").strip().lstrip("vV")
    m = re.match(r"^(\d+(?:\.\d+)*)(.*)$", clean)
    if not m:
        return None
    nums = tuple(int(p) for p in m.group(1).split("."))
    rest = m.group(2).strip()
    is_prerelease = 0 if rest.startswith("-") else 1
    return (nums, is_prerelease)


def _is_newer_version(current_ver: str, latest_ver: str) -> bool:
    cur = _parse_semver_parts(current_ver)
    lat = _parse_semver_parts(latest_ver)
    if cur is None or lat is None:
        return False
    max_len = max(len(cur[0]), len(lat[0]))
    cur_pad = cur[0] + (0,) * (max_len - len(cur[0]))
    lat_pad = lat[0] + (0,) * (max_len - len(lat[0]))
    return (lat_pad, lat[1]) > (cur_pad, cur[1])


def _build_updates_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    sys_pem = Path("/etc/ssl/cert.pem")
    if sys_pem.is_file():
        try:
            ctx.load_verify_locations(cafile=str(sys_pem))
        except ssl.SSLError:
            pass
    try:
        import certifi  # type: ignore[import-not-found]

        ca_path = certifi.where()
        if ca_path and Path(ca_path).is_file():
            ctx.load_verify_locations(cafile=ca_path)
    except Exception:
        pass
    return ctx


def _is_updates_ssl_cert_error(exc: BaseException) -> bool:
    if isinstance(exc, ssl.SSLCertVerificationError):
        return True
    if isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, ssl.SSLCertVerificationError):
        return True
    return "CERTIFICATE_VERIFY_FAILED" in str(exc)


def _find_os_curl_binary() -> Optional[str]:
    if os.name == "nt":
        sys_root = Path(os.environ.get("SystemRoot") or r"C:\Windows")
        win_curl = sys_root / "System32" / "curl.exe"
        if win_curl.is_file():
            return str(win_curl)
    for cand in ("/usr/bin/curl", shutil.which("curl") or ""):
        if cand and Path(cand).is_file():
            return cand
    return None


def _fetch_latest_release_json(*, timeout: float = 6.0) -> Dict[str, Any]:
    """
    Fetch strictly allowlisted GitHub Releases latest metadata with zero cookies/telemetry.
    Uses verified TLS (`certifi` + OS roots) with OS-native `curl` fallback on cert errors.
    """
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "LocalCPA",
    }
    req = urllib.request.Request(_GITHUB_LATEST_RELEASE_API_URL, headers=headers, method="GET")
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=_build_updates_ssl_context()),
        _NoRedirectHandler(),
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read(262_144)
        parsed = json.loads(raw.decode("utf-8", errors="replace"))
        if not isinstance(parsed, dict):
            raise ValueError("Unexpected response from GitHub Releases.")
        return parsed
    except Exception as exc:
        if not _is_updates_ssl_cert_error(exc):
            raise
        curl_bin = _find_os_curl_binary()
        if not curl_bin:
            raise
        cmd = [
            curl_bin,
            "-fsS",
            "--proto",
            "=https",
            "--max-redirs",
            "0",
            "--max-time",
            str(max(1, int(timeout))),
            "-H",
            "Accept: application/vnd.github+json",
            "-H",
            "User-Agent: LocalCPA",
            _GITHUB_LATEST_RELEASE_API_URL,
        ]
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout + 2.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
        if proc.returncode != 0:
            raise urllib.error.URLError(proc.stderr.decode("utf-8", errors="replace").strip() or "curl failed")
        parsed = json.loads(proc.stdout[:262_144].decode("utf-8", errors="replace"))
        if not isinstance(parsed, dict):
            raise ValueError("Unexpected response from GitHub Releases.")
        return parsed


def check_for_updates(*, timeout: float = 6.0) -> Dict[str, Any]:
    """
    Opt-in manual update check against GitHub Releases (`mozap01/localcpa`).
    Never runs in the background; sends zero client/telemetry data; fails cleanly offline.
    """
    current_ver = str(__version__).strip().lstrip("vV")
    try:
        data = _fetch_latest_release_json(timeout=timeout)
        tag = str(data.get("tag_name") or "").strip()
        latest_ver = tag.lstrip("vV")
        if not latest_ver or _parse_semver_parts(latest_ver) is None:
            raise ValueError("Missing or invalid release tag_name.")
        raw_url = str(data.get("html_url") or "").strip()
        release_url = (
            raw_url
            if raw_url.startswith(_GITHUB_ALLOWED_RELEASE_PREFIX)
            else _GITHUB_LATEST_RELEASE_WEB_URL
        )
        published_at = str(data.get("published_at") or "").strip()
        raw_summary = str(data.get("body") or data.get("name") or "").strip()
        summary = " ".join(raw_summary.split())[:300]
        return {
            "current_version": current_ver,
            "latest_version": latest_ver,
            "update_available": _is_newer_version(current_ver, latest_ver),
            "release_url": release_url,
            "published_at": published_at,
            "summary": summary,
        }
    except Exception:
        return {
            "current_version": current_ver,
            "update_available": False,
            "offline": True,
            "error": "Could not reach GitHub Releases (computer appears offline).",
        }


def _probe_lan_llm_endpoint(base_url: str, *, timeout: float = 2.0) -> Dict[str, Any]:
    """
    Probe a private Office LAN (RFC-1918 / loopback) OpenAI-compatible or Ollama LLM endpoint
    via pinned IP, proxy-free, redirect-blocked opener. Strictly rejects public & cloud metadata IPs.
    """
    clean_url = normalize_lan_server_url(base_url)
    validated_ips, orig_host, port = resolve_and_validate_ips(clean_url, allow_private_lan=True)
    opener = build_pinned_opener(validated_ips, orig_host)
    parsed = urllib.parse.urlparse(clean_url)
    root_url = f"{parsed.scheme}://{parsed.netloc}"

    models: List[str] = []
    last_err = ""
    for probe_url, kind in ((f"{clean_url.rstrip('/')}/models", "openai"), (f"{root_url}/api/tags", "ollama")):
        req = urllib.request.Request(probe_url, method="GET")
        try:
            with opener.open(req, timeout=timeout) as resp:
                raw = resp.read(262_144)
                data = json.loads(raw.decode("utf-8", errors="replace"))
                if kind == "openai" and isinstance(data, dict) and isinstance(data.get("data"), list):
                    for item in data["data"]:
                        if isinstance(item, dict) and item.get("id"):
                            models.append(str(item["id"]).strip())
                elif kind == "ollama" and isinstance(data, dict) and isinstance(data.get("models"), list):
                    for item in data["models"]:
                        if isinstance(item, dict) and item.get("name"):
                            models.append(str(item["name"]).strip())
                return {
                    "reachable": True,
                    "base_url": clean_url,
                    "host": orig_host,
                    "port": port,
                    "models": list(dict.fromkeys([m for m in models if m])),
                }
        except Exception as exc:
            last_err = str(exc)

    return {
        "reachable": False,
        "base_url": clean_url,
        "host": orig_host,
        "port": port,
        "models": [],
        "error": last_err or "Could not reach LAN LLM server.",
    }


def _load_workspace_detail(slug: str, data_dir: Optional[Path] = None) -> Dict[str, Any]:
    paths = resolve_workspace_paths(slug, data_dir=data_dir)
    ws = get_workspace(paths.slug, data_dir=data_dir)
    bank_accounts = list_bank_accounts(paths.slug, data_dir=data_dir)
    batches = list_import_batches(paths.slug, data_dir=data_dir)
    chain = verify_chain(paths.books_db)

    accounts: List[Dict[str, Any]] = []
    active_lock: Optional[Dict[str, Any]] = None
    tax_profile: Optional[Dict[str, Any]] = None
    est_payments: List[Dict[str, Any]] = []
    documents_count = 0

    con = open_workspace_ledger_ro(paths.slug, data_dir=data_dir)
    try:
        smb = has_smb_schema(con)
        if smb:
            doc_cnt_row = con.execute("SELECT COUNT(*) AS cnt FROM source_documents").fetchone()
            documents_count = int(doc_cnt_row["cnt"]) if doc_cnt_row is not None else 0
            rows = con.execute(
                """
                SELECT a.code, a.name, a.acct_type, a.normal_side,
                       m.tax_form, m.tax_line, m.report_section, m.deductibility_bps, m.track_1099
                FROM accounts a
                LEFT JOIN account_tax_map m ON m.account_code = a.code
                ORDER BY a.code ASC
                """
            ).fetchall()
            accounts = [dict(r) for r in rows]
            active_lock = get_active_period_lock(con)
            prow = con.execute(
                "SELECT * FROM tax_profile WHERE tax_year = ?",
                (ws["tax_year"],),
            ).fetchone()
            if prow is None:
                prow = con.execute(
                    "SELECT * FROM tax_profile ORDER BY tax_year DESC LIMIT 1"
                ).fetchone()
            tax_profile = dict(prow) if prow is not None else None
            pay_rows = con.execute(
                """
                SELECT id, tax_year, quarter, paid_date, amount_cents, jurisdiction, reference
                FROM est_tax_payments
                ORDER BY tax_year DESC, quarter ASC, paid_date ASC, id ASC
                """
            ).fetchall()
            est_payments = [dict(r) for r in pay_rows]
        else:
            rows = con.execute(
                "SELECT code, name, acct_type, normal_side FROM accounts ORDER BY code ASC"
            ).fetchall()
            accounts = [dict(r) for r in rows]
    finally:
        con.close()

    return {
        "workspace": ws,
        "accounts": accounts,
        "bank_accounts": bank_accounts,
        "batches": batches,
        "chain": chain,
        "active_lock": active_lock,
        "tax_profile": tax_profile,
        "est_tax_payments": est_payments,
        "documents_count": documents_count,
        "client_context": get_client_context(slug, data_dir=data_dir),
        "writeup_brief": get_saved_writeup_brief(slug, data_dir=data_dir),
    }


def _update_tax_profile(
    slug: str,
    body: Dict[str, Any],
    *,
    data_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    clean_slug = validate_workspace_slug(slug)
    tax_year = _parse_int_strict(body.get("tax_year", 2026), "tax_year")
    if not (2000 <= tax_year <= 2100):
        raise ValueError(f"Invalid tax_year: {tax_year}")
    filing_status = str(body.get("filing_status", "single")).strip().lower()
    if filing_status not in VALID_FILING_STATUSES:
        raise ValueError(f"Invalid filing_status: {filing_status!r}")
    prior_tax_cents = _parse_cents_field(body, "prior_year_tax_cents", "prior_year_tax", default=0)
    prior_agi_cents = _parse_cents_field(body, "prior_year_agi_cents", "prior_year_agi", default=0)
    w2_wages_cents = _parse_cents_field(body, "w2_wages_cents", "w2_wages", default=0)
    is_sstb = 1 if to_bool(body.get("is_sstb", False)) else 0
    entity_type = str(body.get("entity_type", "schedule_c")).strip() or "schedule_c"
    basis = str(body.get("accounting_basis", "cash")).strip() or "cash"
    now = _utc_now_iso()

    con = open_workspace_ledger(clean_slug, data_dir=data_dir)
    in_tx = False
    try:
        con.execute("BEGIN IMMEDIATE")
        in_tx = True
        ensure_smb_schema(con)
        con.execute(
            """
            INSERT OR REPLACE INTO tax_profile(
                tax_year, entity_type, filing_status, accounting_basis,
                prior_year_tax_cents, prior_year_agi_cents, w2_wages_cents,
                is_sstb, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tax_year,
                entity_type,
                filing_status,
                basis,
                prior_tax_cents,
                prior_agi_cents,
                w2_wages_cents,
                is_sstb,
                now,
            ),
        )
        con.execute("COMMIT")
        in_tx = False
    except Exception:
        _safe_rollback(con, in_tx)
        raise
    finally:
        con.close()

    return {
        "slug": clean_slug,
        "tax_year": tax_year,
        "filing_status": filing_status,
        "prior_year_tax_cents": prior_tax_cents,
        "prior_year_agi_cents": prior_agi_cents,
        "w2_wages_cents": w2_wages_cents,
        "is_sstb": bool(is_sstb),
        "updated_at": now,
    }


def _add_est_tax_payment(
    slug: str,
    body: Dict[str, Any],
    *,
    data_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    clean_slug = validate_workspace_slug(slug)
    tax_year = _parse_int_strict(body.get("tax_year", 2026), "tax_year")
    quarter = _parse_int_strict(body.get("quarter"), "quarter")
    if quarter not in (1, 2, 3, 4):
        raise ValueError("quarter must be 1, 2, 3, or 4")
    paid_date = validate_iso_date(str(body.get("paid_date", "")), "paid_date")
    amount_cents = _parse_cents_field(body, "amount_cents", "amount", required=True)
    assert amount_cents is not None
    if amount_cents <= 0:
        raise ValueError("amount must be > 0")
    jurisdiction = str(body.get("jurisdiction", "federal")).strip().lower() or "federal"
    reference = str(body.get("reference", "")).strip()
    now = _utc_now_iso()

    con = open_workspace_ledger(clean_slug, data_dir=data_dir)
    in_tx = False
    try:
        con.execute("BEGIN IMMEDIATE")
        in_tx = True
        ensure_smb_schema(con)
        cur = con.execute(
            """
            INSERT INTO est_tax_payments(
                tax_year, quarter, paid_date, amount_cents, jurisdiction, reference, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (tax_year, quarter, paid_date, amount_cents, jurisdiction, reference, now),
        )
        pay_id = int(cur.lastrowid)
        con.execute("COMMIT")
        in_tx = False
    except Exception:
        _safe_rollback(con, in_tx)
        raise
    finally:
        con.close()

    return {
        "id": pay_id,
        "slug": clean_slug,
        "tax_year": tax_year,
        "quarter": quarter,
        "paid_date": paid_date,
        "amount_cents": amount_cents,
        "jurisdiction": jurisdiction,
        "reference": reference,
        "created_at": now,
    }


def _bulk_approve_safe(
    slug: str,
    *,
    bank_account_id: Optional[int] = None,
    actor: str = "cpa",
    data_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Bulk-approve ONLY deterministic `client_rule`, `firm_rule`, and `history` groups
    whose payee is not on the guardrail auto-approve blocklist.
    NEVER bulk-approves `llm`, `merchant_pack`, or `guardrail` groups.
    """
    queue = get_review_queue(
        slug,
        status_filter="needs_review",
        bank_account_id=bank_account_id,
        data_dir=data_dir,
    )
    approved_groups = 0
    approved_txn_count = 0
    skipped_groups = 0

    for grp in queue["groups"]:
        src = grp.get("suggestion_source")
        acct = grp.get("suggested_account_code")
        if (
            src not in SAFE_BULK_SOURCES
            or not acct
            or grp.get("category_drift")
            or grp.get("guardrail_flags")
            or grp.get("has_de_minimis_flag")
        ):
            skipped_groups += 1
            continue
        blocked, _reason = is_auto_approve_blocked(grp.get("norm_payee", ""))
        if blocked:
            skipped_groups += 1
            continue
        # Also verify every individual transaction in the group has a safe source
        txns = grp.get("transactions") or []
        if any(
            t.get("suggestion_source") not in SAFE_BULK_SOURCES
            or is_auto_approve_blocked(t.get("norm_payee", ""), t.get("raw_description", ""))[0]
            for t in txns
        ):
            skipped_groups += 1
            continue
        res = approve_transactions(
            slug,
            grp["bank_txn_ids"],
            target_account_code=acct,
            actor=actor,
            data_dir=data_dir,
        )
        approved_groups += 1
        approved_txn_count += int(res["updated_count"])

    return {
        "slug": slug,
        "approved_groups": approved_groups,
        "approved_txn_count": approved_txn_count,
        "skipped_groups": skipped_groups,
        "allowed_sources": sorted(SAFE_BULK_SOURCES),
    }


def _read_bounded_resp(r: Any, limit: int = 16 * 1024 * 1024) -> bytes:
    try:
        raw_resp = r.read(limit + 1)
    except TypeError:
        raw_resp = r.read()
    if len(raw_resp) > limit:
        raise ValueError("LLM response exceeded 16 MiB safety limit.")
    return raw_resp


class LocalCPAServer(ThreadingHTTPServer):
    allow_reuse_address = (os.name != "nt")
    daemon_threads = True
    session_token: str = ""
    allowed_hosts: set[str] = set()
    local_llm_manager: Optional[LocalAIRuntimeManager] = None
    local_voice_manager: Optional[LocalVoiceRuntimeManager] = None
    native_save_handler: Optional[Any] = None

    def server_close(self) -> None:
        mgr = self.local_llm_manager
        if mgr is not None:
            try:
                mgr.stop()
            except Exception:
                pass
        super().server_close()


def create_server(
    host: str = "127.0.0.1",
    port: int = 8742,
    ledger_path: Optional[Path] = None,
    rag_path: Optional[Path] = None,
    allow_remote_unsafe: bool = False,
    data_dir: Optional[Path] = None,
    allow_shutdown: bool = False,
) -> LocalCPAServer:
    if not allow_remote_unsafe and not is_loopback_host(host):
        raise ValueError(
            f"Refusing to bind non-loopback address '{host}' without explicit --allow-remote-unsafe. "
            "LocalCPA is designed for 127.0.0.1 loopback use."
        )

    ddir = Path(data_dir).expanduser().resolve() if data_dir is not None else None
    ldb = Path(ledger_path) if ledger_path else (ddir / "ledger.sqlite" if ddir is not None else get_default_ledger_path())
    rdb = Path(rag_path) if rag_path else (ddir / "rag_index.sqlite" if ddir is not None else get_default_rag_db_path())
    token = secrets.token_urlsafe(32)
    static_root = STATIC_DIR.resolve()

    class LocalCPAHandler(BaseHTTPRequestHandler):
        timeout = 30

        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _drain_small_body_on_error(self) -> None:
            if getattr(self, "command", "") != "POST" or getattr(self, "_body_consumed", True):
                return
            raw_len = (self.headers.get("Content-Length") or "").strip()
            if raw_len.isdigit():
                clen = int(raw_len)
                if 0 < clen <= 65536:
                    try:
                        _ = self.rfile.read(clen)
                    except Exception:
                        pass
            self._body_consumed = True

        def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
            if int(status) >= 400:
                self._drain_small_body_on_error()
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _send_bytes(
            self,
            raw: bytes,
            content_type: str,
            status: int = HTTPStatus.OK,
            extra_headers: Optional[Dict[str, str]] = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def _check_host_and_origin(self) -> bool:
            srv: LocalCPAServer = self.server  # type: ignore[assignment]
            host_hdr = (self.headers.get("Host") or "").strip().lower()
            if host_hdr not in srv.allowed_hosts:
                self._send_json({"error": "Forbidden: invalid Host header"}, HTTPStatus.FORBIDDEN)
                return False
            origin = (self.headers.get("Origin") or "").strip().lower()
            if origin:
                allowed_origins = {f"http://{h}" for h in srv.allowed_hosts}
                if origin not in allowed_origins:
                    self._send_json({"error": "Forbidden: cross-origin request rejected"}, HTTPStatus.FORBIDDEN)
                    return False
            return True

        def _check_token(self) -> bool:
            srv: LocalCPAServer = self.server  # type: ignore[assignment]
            got = (self.headers.get("X-LocalCPA-Token") or "").strip()
            if not hmac.compare_digest(got.encode("utf-8", errors="surrogateescape"), srv.session_token.encode("utf-8")):
                self._send_json({"error": "Forbidden: missing or invalid X-LocalCPA-Token"}, HTTPStatus.FORBIDDEN)
                return False
            return True

        def _parse_content_length(self, max_bytes: int) -> int:
            raw_len = (self.headers.get("Content-Length") or "").strip()
            if not raw_len or not re.fullmatch(r"\d+", raw_len):
                raise ValueError("Missing or invalid Content-Length header")
            clen = int(raw_len)
            if clen <= 0:
                raise ValueError("Request body must be non-empty")
            if clen > max_bytes:
                raise _PayloadTooLargeError(f"Payload exceeds limit of {max_bytes} bytes")
            return clen

        def _read_json(self) -> Dict[str, Any]:
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ctype != "application/json":
                raise _UnsupportedMediaTypeError("Content-Type must be application/json")
            clen = self._parse_content_length(MAX_BODY_BYTES)
            self._body_consumed = True
            obj = json.loads(self.rfile.read(clen).decode("utf-8"))
            if not isinstance(obj, dict):
                raise ValueError("JSON request body must be an object")
            return obj

        def _serve_static(self, req_path: str) -> None:
            # Strict allowlist — blocks any path traversal (`../`, URL-encoded `%2e%2e`, subdirs)
            if not req_path.startswith("/static/"):
                self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
                return
            rel = req_path[len("/static/"):]
            if rel not in STATIC_FILES:
                self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
                return
            file_path = (static_root / rel).resolve()
            try:
                file_path.relative_to(static_root)
            except ValueError:
                self._send_json({"error": "Forbidden"}, HTTPStatus.FORBIDDEN)
                return
            if not file_path.is_file():
                self._send_json({"error": "Static asset missing"}, HTTPStatus.NOT_FOUND)
                return
            self._send_bytes(file_path.read_bytes(), STATIC_FILES[rel])

        def do_GET(self) -> None:  # noqa: N802
            if not self._check_host_and_origin():
                return
            parsed = urllib.parse.urlparse(self.path)
            p = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)
            srv: LocalCPAServer = self.server  # type: ignore[assignment]
            try:
                if p == "/":
                    idx_path = (static_root / "index.html").resolve()
                    html_str = idx_path.read_text(encoding="utf-8")
                    is_native = "1" if getattr(self.server, "native_save_handler", None) is not None else "0"
                    token_meta = f'<meta name="local-cpa-token" content="{srv.session_token}" />'
                    native_meta = f'<meta name="local-cpa-native-window" content="{is_native}" />'
                    html_str = html_str.replace(
                        '<meta name="local-cpa-token" content="__LOCAL_CPA_TOKEN__" />',
                        f"{token_meta}\n{native_meta}",
                        1,
                    )
                    html_str = html_str.replace("__LOCAL_CPA_TOKEN__", srv.session_token)
                    if 'name="local-cpa-native-window"' not in html_str:
                        html_str = html_str.replace("</head>", f"{native_meta}\n</head>", 1)
                    html = html_str.encode("utf-8")
                    self._send_bytes(
                        html,
                        "text/html; charset=utf-8",
                        extra_headers={
                            "X-Frame-Options": "DENY",
                            "Content-Security-Policy": STRICT_CSP,
                            "Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
                        },
                    )
                    return
                if p.startswith("/static/"):
                    self._serve_static(p)
                    return
                if p == "/api/health":
                    self._send_json(
                        {
                            "ok": True,
                            "name": "local-cpa",
                            "version": __version__,
                            "allow_shutdown": bool(allow_shutdown),
                            "native_window": bool(getattr(self.server, "native_save_handler", None) is not None),
                        }
                    )
                    return
                if not self._check_token():
                    return

                # --- Legacy v0.2 institutional & calculator routes ---
                if p == "/api/calc/list":
                    tools = [
                        {"name": t["name"], "description": t["description"], "example": CALC_EXAMPLES.get(t["name"], {})}
                        for t in CALC_TOOLS
                    ]
                    self._send_json({"tools": tools})
                elif p == "/api/ledger/summary":
                    if not ldb.is_file():
                        self._send_json({"initialized": False, "chain": None, "trial_balance": None})
                    else:
                        self._send_json(
                            {"initialized": True, "chain": verify_chain(ldb), "trial_balance": trial_balance(ldb)}
                        )
                elif p == "/api/ledger/export":
                    fmt = (qs.get("format", ["beancount"])[0]).lower()
                    if fmt == "beancount":
                        content = export_beancount(ldb)
                    elif fmt == "csv":
                        content = export_csv(ldb)
                    elif fmt == "markdown":
                        content = export_trial_balance_md(ldb)
                    else:
                        self._send_json({"error": f"Unknown format: {fmt}"}, HTTPStatus.BAD_REQUEST)
                        return
                    self._send_json({"format": fmt, "content": content})
                elif p == "/api/rag/stats":
                    self._send_json(rag_stats(rdb))
                elif p == "/api/llms":
                    endpoints = detect_local_llm_endpoints()
                    mgr = getattr(self.server, "local_llm_manager", None)
                    if mgr is not None:
                        try:
                            st = mgr.get_status()
                        except Exception:
                            st = {}
                        managed_url = str(st.get("base_url") or "").strip()
                        if st.get("state") == "running" and managed_url:
                            existing_urls = {str(e.get("base_url") or "").rstrip("/") for e in endpoints}
                            if managed_url.rstrip("/") not in existing_urls:
                                parsed_m = urllib.parse.urlparse(managed_url)
                                root_url = f"{parsed_m.scheme}://{parsed_m.netloc}"
                                ep_name = (
                                    f"LocalCPA Managed AI ({parsed_m.port})"
                                    if parsed_m.port
                                    else "LocalCPA Managed AI"
                                )
                                probed = detect_local_llm_endpoints(
                                    candidates=[
                                        {
                                            "name": ep_name,
                                            "base_url": managed_url,
                                            "health_url": f"{root_url}/health",
                                            "models_url": f"{managed_url.rstrip('/')}/models",
                                        }
                                    ],
                                    timeout=0.6,
                                )
                                if probed:
                                    endpoints = probed + endpoints
                                else:
                                    active_alias = str(st.get("active_model") or "localcpa")
                                    endpoints = [
                                        {
                                            "name": ep_name,
                                            "base_url": managed_url,
                                            "status": "online",
                                            "models": [active_alias],
                                        }
                                    ] + endpoints
                    prefs = load_preferences(data_dir=ddir)
                    if prefs.get("lan_server_enabled") and prefs.get("lan_server_url"):
                        try:
                            lan_probe = _probe_lan_llm_endpoint(str(prefs["lan_server_url"]), timeout=1.5)
                        except Exception:
                            lan_probe = {"reachable": False}
                        if lan_probe.get("reachable"):
                            existing_urls = {str(e.get("base_url") or "").rstrip("/") for e in endpoints}
                            lan_base = str(lan_probe["base_url"]).rstrip("/")
                            if lan_base not in existing_urls:
                                lan_models = list(lan_probe.get("models") or [])
                                pref_m = str(prefs.get("lan_server_model") or "").strip()
                                if pref_m and pref_m in lan_models:
                                    lan_models = [pref_m] + [m for m in lan_models if m != pref_m]
                                elif pref_m and not lan_models:
                                    lan_models = [pref_m]
                                endpoints = [
                                    {
                                        "name": f"Office LAN GPU Server ({lan_probe.get('host', 'LAN')})",
                                        "base_url": lan_probe["base_url"],
                                        "status": "online",
                                        "reachable": True,
                                        "is_lan": True,
                                        "allow_private_lan": True,
                                        "models": lan_models,
                                    }
                                ] + endpoints
                    self._send_json({"endpoints": endpoints})
                elif p == "/api/doctor":
                    doc = run_doctor(probe_llms=True, data_dir=ddir)
                    doc["allow_shutdown"] = bool(allow_shutdown)
                    doc["native_window"] = bool(getattr(self.server, "native_save_handler", None) is not None)
                    self._send_json(doc)
                elif p == "/api/setup/local-ai":
                    mgr = self.server.local_llm_manager  # type: ignore[attr-defined]
                    vmgr = self.server.local_voice_manager  # type: ignore[attr-defined]
                    st = mgr.get_status()
                    if vmgr is not None:
                        st["voice"] = vmgr.get_status()
                    self._send_json(st)
                elif p == "/api/setup/local-voice":
                    vmgr = self.server.local_voice_manager  # type: ignore[attr-defined]
                    self._send_json(vmgr.get_status())

                # --- v0.3 SMB CPA Workbench routes (strictly slug-confined) ---
                elif p == "/api/smb/firm-overview":
                    self._send_json(firm_overview_dashboard(data_dir=ddir))
                elif p == "/api/smb/workspaces":
                    self._send_json({"workspaces": list_workspaces(data_dir=ddir)})
                elif p == "/api/smb/workspace":
                    slug = _require_slug_from_qs(qs)
                    self._send_json(_load_workspace_detail(slug, data_dir=ddir))
                elif p == "/api/smb/bank-accounts":
                    slug = _require_slug_from_qs(qs)
                    self._send_json({"bank_accounts": list_bank_accounts(slug, data_dir=ddir)})
                elif p == "/api/smb/batches":
                    slug = _require_slug_from_qs(qs)
                    ba_id = _parse_optional_int(_qs_first(qs, "bank_account_id"), "bank_account_id")
                    self._send_json({"batches": list_import_batches(slug, bank_account_id=ba_id, data_dir=ddir)})
                elif p == "/api/preferences":
                    self._send_json(load_preferences(data_dir=ddir))
                elif p == "/api/smb/documents":
                    slug = _require_slug_from_qs(qs)
                    q_str = _qs_first(qs, "q")
                    tag_str = _qs_first(qs, "tag")
                    self._send_json(
                        list_workspace_documents(
                            slug,
                            q=q_str,
                            tag=tag_str,
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/documents/file":
                    slug = _require_slug_from_qs(qs)
                    doc_id = _parse_int_strict(_qs_first(qs, "document_id"), "document_id")
                    try:
                        finfo = load_workspace_document_file(slug, doc_id, data_dir=ddir)
                    except FileNotFoundError as exc:
                        raise _NotFoundError(str(exc)) from exc
                    safe_fname = re.sub(r"[^A-Za-z0-9._-]", "_", str(finfo["filename"] or f"document_{doc_id}"))
                    self._send_bytes(
                        finfo["content"],
                        finfo["mime_type"],
                        extra_headers={
                            "Content-Disposition": f'attachment; filename="{safe_fname}"',
                            "Content-Security-Policy": "default-src 'none'; sandbox",
                            "X-Frame-Options": "DENY",
                        },
                    )
                elif p == "/api/smb/review-queue":
                    slug = _require_slug_from_qs(qs)
                    st = _qs_first(qs, "status")
                    if st == "all":
                        st = None
                    ba_id = _parse_optional_int(_qs_first(qs, "bank_account_id"), "bank_account_id")
                    self._send_json(get_review_queue(slug, status_filter=st, bank_account_id=ba_id, data_dir=ddir))
                elif p == "/api/smb/rules":
                    slug = _require_slug_from_qs(qs)
                    self._send_json({"rules": list_rules(slug, include_firm=True, data_dir=ddir)})
                elif p == "/api/smb/vendors":
                    slug = _require_slug_from_qs(qs)
                    self._send_json({"vendors": list_vendors(slug, data_dir=ddir)})
                elif p == "/api/smb/policy":
                    slug = _require_slug_from_qs(qs)
                    con = open_workspace_ledger_ro(slug, data_dir=ddir)
                    try:
                        pol = get_workspace_policy(con)
                    finally:
                        con.close()
                    self._send_json({"slug": slug, **pol})
                elif p == "/api/smb/reconciliations":
                    slug = _require_slug_from_qs(qs)
                    ba_id = _parse_optional_int(_qs_first(qs, "bank_account_id"), "bank_account_id")
                    self._send_json({"reconciliations": list_reconciliations(slug, bank_account_id=ba_id, data_dir=ddir)})
                elif p == "/api/smb/reports/schedule-c":
                    slug = _require_slug_from_qs(qs)
                    ty = _parse_int_strict(_qs_first(qs, "tax_year", "2026"), "tax_year")
                    self._send_json(schedule_c_lead_sheet(slug, tax_year=ty, data_dir=ddir))
                elif p in ("/api/smb/reports/lead-sheet", "/api/smb/lead-sheet"):
                    slug = _require_slug_from_qs(qs)
                    ty = _parse_int_strict(_qs_first(qs, "tax_year", "2026"), "tax_year")
                    fund = _qs_first(qs, "fund_code") or None
                    tpl = _qs_first(qs, "template") or None
                    self._send_json(
                        entity_lead_sheet(slug, tax_year=ty, fund_code=fund, template=tpl, data_dir=ddir)
                    )
                elif p == "/api/smb/reports/pnl":
                    slug = _require_slug_from_qs(qs)
                    sdate = _qs_first(qs, "start_date") or None
                    edate = _qs_first(qs, "end_date") or None
                    if sdate is None and edate is None and _qs_first(qs, "tax_year") is not None:
                        ty = _parse_int_strict(_qs_first(qs, "tax_year"), "tax_year")
                        ws = get_workspace(slug, data_dir=ddir)
                        from .workspaces import get_workspace_fiscal_period
                        sdate, edate = get_workspace_fiscal_period(ws, tax_year=ty)
                    self._send_json(profit_and_loss(slug, start_date=sdate, end_date=edate, data_dir=ddir))
                elif p == "/api/smb/reports/balance-sheet":
                    slug = _require_slug_from_qs(qs)
                    as_of = _qs_first(qs, "as_of") or None
                    fy_start = _qs_first(qs, "fiscal_year_start") or None
                    if as_of is None and _qs_first(qs, "tax_year") is not None:
                        ty = _parse_int_strict(_qs_first(qs, "tax_year"), "tax_year")
                        ws = get_workspace(slug, data_dir=ddir)
                        from .workspaces import get_workspace_fiscal_period
                        ws_start, ws_end = get_workspace_fiscal_period(ws, tax_year=ty)
                        as_of = ws_end
                        if fy_start is None:
                            fy_start = ws_start
                    self._send_json(balance_sheet(slug, as_of=as_of, fiscal_year_start=fy_start, data_dir=ddir))
                elif p in ("/api/smb/reports/cash-flow", "/api/smb/cash-flow"):
                    slug = _require_slug_from_qs(qs)
                    sdate = _qs_first(qs, "start_date") or None
                    edate = _qs_first(qs, "end_date") or None
                    if sdate is None and edate is None and _qs_first(qs, "tax_year") is not None:
                        ty = _parse_int_strict(_qs_first(qs, "tax_year"), "tax_year")
                        ws = get_workspace(slug, data_dir=ddir)
                        from .workspaces import get_workspace_fiscal_period
                        sdate, edate = get_workspace_fiscal_period(ws, tax_year=ty)
                    fund = _qs_first(qs, "fund_code")
                    self._send_json(
                        cash_flow_direct(
                            slug,
                            start_date=sdate,
                            end_date=edate,
                            fund_code=fund,
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/reports/trial-balance":
                    slug = _require_slug_from_qs(qs)
                    as_of = _qs_first(qs, "as_of")
                    paths = resolve_workspace_paths(slug, data_dir=ddir)
                    self._send_json(trial_balance(paths.books_db, as_of=as_of))
                elif p == "/api/smb/reports/gl":
                    slug = _require_slug_from_qs(qs)
                    end_d = _qs_first(qs, "end_date") or _qs_first(qs, "as_of")
                    self._send_json(
                        general_ledger_detail(
                            slug,
                            start_date=_qs_first(qs, "start_date"),
                            end_date=end_d,
                            account_code=_qs_first(qs, "account_code"),
                            tax_line=_qs_first(qs, "tax_line"),
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/reports/1099-nec":
                    slug = _require_slug_from_qs(qs)
                    ty = _parse_int_strict(_qs_first(qs, "tax_year", "2026"), "tax_year")
                    self._send_json(compute_1099_nec_worksheet(slug, tax_year=ty, data_dir=ddir))
                elif p == "/api/smb/reports/1040-es":
                    slug = _require_slug_from_qs(qs)
                    ty = _parse_int_strict(_qs_first(qs, "tax_year", "2026"), "tax_year")
                    ann = _qs_first(qs, "annualization_factor", "1") or "1"
                    self._send_json(
                        estimate_1040_es_safe_harbor(slug, tax_year=ty, annualization_factor=ann, data_dir=ddir)
                    )
                elif p == "/api/smb/ask-client/export":
                    slug = _require_slug_from_qs(qs)
                    fmt = (_qs_first(qs, "format", "markdown") or "markdown").lower()
                    content = export_ask_client_sheet(slug, fmt=fmt, data_dir=ddir)
                    self._send_json({"slug": slug, "format": fmt, "content": content})
                elif p == "/api/smb/qa/history":
                    slug = _require_slug_from_qs(qs)
                    payee_key = _qs_first(qs, "payee_key") or None
                    rows = list_client_qa_history(slug, payee_key=payee_key, data_dir=ddir)
                    self._send_json({"slug": slug, "history": rows, "count": len(rows)})
                elif p == "/api/smb/reports/workpapers.xlsx":
                    slug = _require_slug_from_qs(qs)
                    ty = _parse_int_strict(_qs_first(qs, "tax_year", "2026"), "tax_year")
                    raw_xlsx = _render_workspace_workpapers_xlsx_bytes(slug, tax_year=ty, data_dir=ddir)
                    self._send_bytes(
                        raw_xlsx,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        extra_headers={
                            "Content-Disposition": f'attachment; filename="{slug}_ty{ty}_workpapers.xlsx"'
                        },
                    )
                elif p == "/api/smb/calibration":
                    slug = _require_slug_from_qs(qs)
                    min_dec = _parse_int_strict(_qs_first(qs, "min_decisions", "1"), "min_decisions")
                    self._send_json(calibration_report(slug, min_decisions=min_dec, data_dir=ddir))
                elif p == "/api/smb/csv-presets":
                    self._send_json({"presets": list_bank_csv_presets()})
                elif p == "/api/smb/receipts":
                    slug = _require_slug_from_qs(qs)
                    raw_tid = _qs_first(qs, "bank_txn_id")
                    tid = _parse_int_strict(raw_tid, "bank_txn_id") if raw_tid is not None else None
                    unmatched_only = to_bool(_qs_first(qs, "unmatched_only", "false"))
                    self._send_json(
                        {
                            "slug": slug,
                            "receipts": list_receipts(
                                slug,
                                bank_txn_id=tid,
                                unmatched_only=unmatched_only,
                                data_dir=ddir,
                            ),
                        }
                    )
                elif p == "/api/smb/receipts/file":
                    slug = _require_slug_from_qs(qs)
                    rid = _parse_int_strict(_qs_first(qs, "receipt_id"), "receipt_id")
                    paths = resolve_workspace_paths(slug, data_dir=ddir)
                    con = open_workspace_ledger_ro(paths.slug, data_dir=ddir)
                    try:
                        if not has_smb_schema(con):
                            raise _NotFoundError("Receipt not found.")
                        row = con.execute(
                            """
                            SELECT sd.filename, sd.mime_type, sd.rel_path
                            FROM receipt_attachments ra
                            JOIN source_documents sd ON sd.id = ra.source_document_id
                            WHERE ra.id = ?
                            """,
                            (rid,),
                        ).fetchone()
                    finally:
                        con.close()
                    if row is None:
                        raise _NotFoundError(f"Receipt #{rid} not found.")
                    mime_type = str(row["mime_type"] or "application/octet-stream").strip().lower()
                    if mime_type not in ("application/pdf", "image/png", "image/jpeg"):
                        mime_type = "application/octet-stream"
                    docs_root = paths.documents_dir.resolve()
                    file_path = (docs_root / str(row["rel_path"])).resolve()
                    try:
                        file_path.relative_to(docs_root)
                    except ValueError as exc:
                        raise ValueError("Receipt path escaped workspace documents directory") from exc
                    if not file_path.is_file():
                        raise _NotFoundError(f"Receipt file missing on disk for receipt #{rid}.")
                    safe_fname = re.sub(r'[^A-Za-z0-9._-]', "_", str(row["filename"] or f"receipt_{rid}"))
                    disposition = (
                        "attachment"
                        if mime_type in ("application/pdf", "application/octet-stream")
                        else "inline"
                    )
                    self._send_bytes(
                        file_path.read_bytes(),
                        mime_type,
                        extra_headers={
                            "Content-Disposition": f'{disposition}; filename="{safe_fname}"',
                            "Content-Security-Policy": "default-src 'none'; sandbox",
                            "X-Frame-Options": "DENY",
                        },
                    )
                elif p == "/api/smb/receipts/match":
                    slug = _require_slug_from_qs(qs)
                    raw_rid = _qs_first(qs, "receipt_id")
                    rid = _parse_int_strict(raw_rid, "receipt_id") if raw_rid is not None else None
                    amt_cents = _parse_cents_field(
                        {"amount_cents": _qs_first(qs, "amount_cents"), "amount": _qs_first(qs, "amount")},
                        "amount_cents",
                        "amount",
                    )
                    r_date = _qs_first(qs, "receipt_date")
                    vendor_hint = _qs_first(qs, "vendor_hint", "") or ""
                    win = _parse_int_strict(_qs_first(qs, "window_days", "7"), "window_days")
                    self._send_json(
                        match_receipts(
                            slug,
                            receipt_id=rid,
                            amount_cents=amt_cents,
                            receipt_date=r_date,
                            vendor_hint=vendor_hint,
                            window_days=win,
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/packet/download":
                    slug = _require_slug_from_qs(qs)
                    ty = _parse_int_strict(_qs_first(qs, "tax_year", "2026"), "tax_year")
                    if not (2000 <= ty <= 2100):
                        raise ValueError(f"Invalid tax_year: {ty}")
                    paths = resolve_workspace_paths(slug, data_dir=ddir)
                    fname = f"{paths.slug}_ty{ty}_cpa_packet.zip"
                    exports_root = paths.exports_dir.resolve()
                    packet_path = (exports_root / fname).resolve()
                    try:
                        packet_path.relative_to(exports_root)
                    except ValueError as exc:
                        raise ValueError("Packet path escaped workspace exports directory") from exc
                    if not packet_path.is_file():
                        raise _NotFoundError(f"Workpaper packet not built yet for {paths.slug} TY{ty}.")
                    self._send_bytes(
                        packet_path.read_bytes(),
                        "application/zip",
                        extra_headers={"Content-Disposition": f'attachment; filename="{fname}"'},
                    )
                else:
                    self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
            except _NotFoundError as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.NOT_FOUND)
            except FileNotFoundError as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.NOT_FOUND)
            except Exception as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

        def do_POST(self) -> None:  # noqa: N802
            self._body_consumed = False
            if not self._check_host_and_origin():
                return
            if not self._check_token():
                return
            parsed = urllib.parse.urlparse(self.path)
            p = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)
            try:
                # Dedicated strict-CSP-safe native Save File dialog endpoint (only active in native desktop window)
                if p == "/api/desktop/save-file":
                    save_handler = getattr(self.server, "native_save_handler", None)
                    if save_handler is None:
                        self._send_json(
                            {"ok": False, "saved": False, "error": "Native desktop Save dialog is unavailable in browser mode."},
                            HTTPStatus.FORBIDDEN,
                        )
                        return
                    ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                    if ctype != "application/octet-stream":
                        raise _UnsupportedMediaTypeError(
                            "Content-Type for native Save dialog must be application/octet-stream"
                        )
                    clen = self._parse_content_length(MAX_DESKTOP_SAVE_BYTES)
                    filename = _qs_first(qs, "filename", "localcpa_export.bin") or "localcpa_export.bin"
                    req_tok = (self.headers.get("X-LocalCPA-Token") or "").strip()
                    self._body_consumed = True
                    raw_bytes = self.rfile.read(clen)
                    if len(raw_bytes) != clen:
                        self._send_json(
                            {"ok": False, "saved": False, "error": "Truncated upload payload (short read)."},
                            HTTPStatus.BAD_REQUEST,
                        )
                        return

                    done_evt = threading.Event()
                    box: Dict[str, Any] = {}

                    def _run_save() -> None:
                        try:
                            box["res"] = save_handler(filename, raw_bytes, req_tok)
                        except Exception as exc:
                            box["res"] = {"ok": False, "saved": False, "error": str(exc)}
                        finally:
                            done_evt.set()

                    threading.Thread(target=_run_save, name="localcpa-save-dialog", daemon=True).start()
                    keepalive_sec = max(0.01, float(_DESKTOP_SAVE_KEEPALIVE_SEC))
                    if done_evt.wait(timeout=keepalive_sec):
                        res = box.get("res") or {"ok": False, "saved": False, "error": "Save dialog failed."}
                        if res.get("busy"):
                            status = HTTPStatus.CONFLICT
                        elif res.get("ok"):
                            status = HTTPStatus.OK
                        else:
                            status = HTTPStatus.BAD_REQUEST
                        self._send_json(res, status)
                        return

                    # User is still browsing Finder/Explorer: stream leading JSON whitespace keepalives
                    # so WKWebView's 60s fetch inactivity timeout never aborts an open Save dialog.
                    self.close_connection = True
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    try:
                        self.wfile.write(b" ")
                        self.wfile.flush()
                        while not done_evt.wait(timeout=keepalive_sec):
                            self.wfile.write(b" ")
                            self.wfile.flush()
                        res = box.get("res") or {"ok": False, "saved": False, "error": "Save dialog failed."}
                        self.wfile.write(json.dumps(res).encode("utf-8"))
                        self.wfile.flush()
                    except OSError:
                        pass
                    return

                # Dedicated offline voice-note WAV transcription endpoint (returns editable draft text only; zero auto-post)
                if p == "/api/voice/transcribe":
                    ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                    if ctype not in ("audio/wav", "audio/wave", "audio/x-wav", "application/octet-stream"):
                        raise _UnsupportedMediaTypeError(
                            "Content-Type for offline voice transcription must be audio/wav or application/octet-stream"
                        )
                    clen = self._parse_content_length(MAX_WAV_BYTES)
                    self._body_consumed = True
                    wav_bytes = self.rfile.read(clen)
                    vmgr = self.server.local_voice_manager  # type: ignore[attr-defined]
                    res = vmgr.transcribe_wav_bytes(wav_bytes, voice_id=_qs_first(qs, "voice_id"))
                    self._send_json(res)
                    return

                # Dedicated binary/CSV upload endpoint capped at 25 MiB
                if p == "/api/smb/import-csv":
                    ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                    if ctype not in ("text/csv", "application/octet-stream"):
                        raise _UnsupportedMediaTypeError(
                            "Content-Type for CSV upload must be text/csv or application/octet-stream"
                        )
                    clen = self._parse_content_length(MAX_UPLOAD_BYTES)
                    slug = _require_slug_from_qs(qs)
                    ba_raw = (_qs_first(qs, "bank_account_id") or "").strip()
                    auto_route = (_qs_first(qs, "auto_route", "") or "").strip().lower() in ("1", "true", "yes") or ba_raw == "auto"
                    save_supporting = (_qs_first(qs, "save_supporting", "") or "").strip().lower() in ("1", "true", "yes")
                    filename = _qs_first(qs, "filename", "statement.csv") or "statement.csv"
                    opening_cents = _parse_cents_field(
                        {"opening_cents": _qs_first(qs, "opening_cents"), "opening": _qs_first(qs, "opening")},
                        "opening_cents",
                        "opening",
                    )
                    closing_cents = _parse_cents_field(
                        {"closing_cents": _qs_first(qs, "closing_cents"), "closing": _qs_first(qs, "closing")},
                        "closing_cents",
                        "closing",
                    )
                    period_start = _qs_first(qs, "period_start")
                    period_end = _qs_first(qs, "period_end")
                    csv_preset = _qs_first(qs, "csv_preset", "auto") or "auto"
                    self._body_consumed = True
                    csv_bytes = self.rfile.read(clen)

                    head_txt_full = csv_bytes[:4096].decode("utf-8", errors="ignore")
                    head_txt = head_txt_full[:2048].lower()
                    if (
                        ("balances for account" in head_txt and "account value" in head_txt)
                        or ("market value" in head_txt and "cash" in head_txt)
                    ):
                        if save_supporting:
                            filed = file_supporting_document(
                                slug,
                                csv_bytes,
                                filename=filename,
                                mime_type="text/csv",
                                detected_label="Account Balance Snapshot CSV",
                                extracted_text=head_txt_full,
                                data_dir=ddir,
                            )
                            self._send_json(filed)
                            return
                        if auto_route:
                            raise ValueError(
                                "Detected Account Balance Snapshot CSV (not a transaction history export). "
                                "Export a Transactions / Activity CSV from your bank or brokerage instead."
                            )

                    routed_meta: Optional[Dict[str, Any]] = None
                    if auto_route:
                        from .pdf_intake import _detect_institution_display, _extract_last4_from_filename
                        fn_l4 = _extract_last4_from_filename(filename)
                        fn_low = filename.lower()
                        first_line = next((ln.strip() for ln in head_txt.splitlines() if ln.strip()), "")
                        first_line_compact = re.sub(r"[\ufeff\s\"']+", "", first_line)
                        amex_cue = any(
                            cue in fn_low or cue in head_txt
                            for cue in ("amex", "american express", "americanexpress")
                        )
                        looks_cc = (
                            ("transaction date" in head_txt and "post date" in head_txt and "category" in head_txt)
                            or "card member" in head_txt
                            or "card no." in head_txt
                            or ("date" in head_txt and "category" in head_txt and "original description" in head_txt)
                            or ("posted date" in head_txt and "payee" in head_txt)
                            or ("date,description,amount" in first_line_compact and amex_cue)
                        )
                        desired_kind = "credit_card" if looks_cc else "checking"
                        existing_accts = list_bank_accounts(slug, data_dir=ddir)
                        matched = None
                        if fn_l4:
                            for a in existing_accts:
                                a_l4 = re.sub(r"\D", "", str(a.get("last4") or ""))[-4:]
                                a_kind = str(a.get("kind") or "checking").strip().lower()
                                if a_l4 == fn_l4 and a_kind == desired_kind:
                                    matched = a
                                    break
                        if matched is not None:
                            ba_id = int(matched["id"])
                            auto_created = False
                            routed_acct = matched
                        else:
                            routed_acct, auto_created = resolve_or_create_routed_account(
                                slug,
                                kind=desired_kind,
                                institution=_detect_institution_display("", filename),
                                last4=fn_l4,
                                data_dir=ddir,
                            )
                            ba_id = int(routed_acct["id"])
                        lbl_inst = routed_acct.get("institution") or ("Credit Card" if routed_acct.get("kind") == "credit_card" else "Checking")
                        lbl_l4 = f" ····{routed_acct['last4']}" if routed_acct.get("last4") else ""
                        routed_meta = {
                            "id": ba_id,
                            "account_code": routed_acct.get("account_code", ""),
                            "kind": routed_acct.get("kind", "checking"),
                            "label": f"{routed_acct.get('account_code', '')} · {lbl_inst}{lbl_l4}".strip(),
                            "auto_created": auto_created,
                        }
                    else:
                        ba_id = _parse_int_strict(ba_raw, "bank_account_id")

                    res = import_bank_csv(
                        slug,
                        ba_id,
                        csv_bytes,
                        filename=filename,
                        opening_balance_cents=opening_cents,
                        closing_balance_cents=closing_cents,
                        period_start=period_start,
                        period_end=period_end,
                        csv_preset=csv_preset,
                        data_dir=ddir,
                    )
                    if routed_meta is not None:
                        res["routed_account"] = routed_meta
                    self._send_json(res)
                    return

                # Dedicated digital PDF statement upload endpoint capped at 25 MiB
                if p == "/api/smb/import-pdf":
                    ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                    if ctype not in ("application/pdf", "application/octet-stream"):
                        raise _UnsupportedMediaTypeError(
                            "Content-Type for PDF upload must be application/pdf or application/octet-stream"
                        )
                    clen = self._parse_content_length(MAX_UPLOAD_BYTES)
                    slug = _require_slug_from_qs(qs)
                    ba_raw = (_qs_first(qs, "bank_account_id") or "").strip()
                    auto_route = (_qs_first(qs, "auto_route", "") or "").strip().lower() in ("1", "true", "yes") or ba_raw == "auto"
                    save_supporting = (_qs_first(qs, "save_supporting", "") or "").strip().lower() in ("1", "true", "yes")
                    filename = _qs_first(qs, "filename", "statement.pdf") or "statement.pdf"
                    opening_cents = _parse_cents_field(
                        {"opening_cents": _qs_first(qs, "opening_cents"), "opening": _qs_first(qs, "opening")},
                        "opening_cents",
                        "opening",
                    )
                    closing_cents = _parse_cents_field(
                        {"closing_cents": _qs_first(qs, "closing_cents"), "closing": _qs_first(qs, "closing")},
                        "closing_cents",
                        "closing",
                    )
                    period_start = _qs_first(qs, "period_start")
                    period_end = _qs_first(qs, "period_end")
                    bank_hint = _qs_first(qs, "bank_hint", "auto") or "auto"
                    allow_mismatch_raw = (_qs_first(qs, "allow_identity_mismatch", "") or "").strip().lower()
                    allow_identity_mismatch = allow_mismatch_raw in ("1", "true", "yes")
                    vision_fb_raw = (_qs_first(qs, "vision_fallback", "") or "").strip().lower()
                    vision_fallback = vision_fb_raw in ("1", "true", "yes")
                    vision_url = _qs_first(qs, "vision_url")
                    vision_model = _qs_first(qs, "vision_model")
                    vision_backend = _qs_first(qs, "vision_backend", "auto") or "auto"
                    lan_raw = (_qs_first(qs, "allow_private_lan", "") or "").strip().lower()
                    allow_private_lan = _effective_allow_private_lan(
                        lan_raw in ("1", "true", "yes"), data_dir=ddir
                    )
                    self._body_consumed = True
                    pdf_bytes = self.rfile.read(clen)
                    if not pdf_bytes[:5] == PDF_MAGIC:
                        raise _UnsupportedMediaTypeError(
                            "That file does not appear to be a valid PDF document. Please select a standard PDF statement downloaded from your bank."
                        )

                    if save_supporting:
                        supporting_info = detect_supporting_pdf(pdf_bytes, filename=filename)
                        if supporting_info is not None:
                            filed = file_supporting_document(
                                slug,
                                pdf_bytes,
                                filename=filename,
                                mime_type="application/pdf",
                                detected_label=supporting_info["label"],
                                extracted_text=supporting_info.get("text", ""),
                                data_dir=ddir,
                            )
                            self._send_json(filed)
                            return

                    routed_meta_pdf: Optional[Dict[str, Any]] = None
                    if auto_route:
                        route_info = classify_pdf_for_routing(pdf_bytes, filename=filename)
                        routed_acct, auto_created = resolve_or_create_routed_account(
                            slug,
                            kind=route_info["kind"],
                            institution=route_info["institution"],
                            last4=route_info["last4"],
                            data_dir=ddir,
                        )
                        ba_id = int(routed_acct["id"])
                        lbl_inst = routed_acct.get("institution") or ("Credit Card" if routed_acct.get("kind") == "credit_card" else "Checking")
                        lbl_l4 = f" ····{routed_acct['last4']}" if routed_acct.get("last4") else ""
                        routed_meta_pdf = {
                            "id": ba_id,
                            "account_code": routed_acct.get("account_code", ""),
                            "kind": routed_acct.get("kind", "checking"),
                            "label": f"{routed_acct.get('account_code', '')} · {lbl_inst}{lbl_l4}".strip(),
                            "auto_created": auto_created,
                        }
                    else:
                        ba_id = _parse_int_strict(ba_raw, "bank_account_id")

                    res = import_bank_pdf(
                        slug,
                        ba_id,
                        pdf_bytes,
                        filename=filename,
                        opening_balance_cents=opening_cents,
                        closing_balance_cents=closing_cents,
                        period_start=period_start,
                        period_end=period_end,
                        bank_hint=bank_hint,
                        allow_identity_mismatch=allow_identity_mismatch,
                        vision_fallback=vision_fallback,
                        vision_base_url=vision_url,
                        vision_model=vision_model,
                        vision_backend=vision_backend,
                        allow_private_lan=allow_private_lan,
                        data_dir=ddir,
                    )
                    if routed_meta_pdf is not None:
                        res["routed_account"] = routed_meta_pdf
                    self._send_json(res)
                    return

                # Dedicated receipt upload endpoint (PDF / PNG / JPEG) capped at 25 MiB
                if p == "/api/smb/receipts/upload":
                    ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                    if ctype not in (ALLOWED_RECEIPT_MIMES | {"application/octet-stream"}):
                        raise _UnsupportedMediaTypeError(
                            "Content-Type for receipt upload must be application/pdf, image/png, image/jpeg, or application/octet-stream"
                        )
                    clen = self._parse_content_length(MAX_UPLOAD_BYTES)
                    slug = _require_slug_from_qs(qs)
                    filename = _qs_first(qs, "filename", "receipt.pdf") or "receipt.pdf"
                    raw_tid = _qs_first(qs, "bank_txn_id")
                    tid = _parse_int_strict(raw_tid, "bank_txn_id") if raw_tid is not None else None
                    raw_eid = _qs_first(qs, "entry_id")
                    eid = _parse_int_strict(raw_eid, "entry_id") if raw_eid is not None else None
                    amt_cents = _parse_cents_field(
                        {"amount_cents": _qs_first(qs, "amount_cents"), "amount": _qs_first(qs, "amount")},
                        "amount_cents",
                        "amount",
                    )
                    r_date = _qs_first(qs, "receipt_date")
                    vendor_hint = _qs_first(qs, "vendor_hint", "") or ""
                    note = _qs_first(qs, "note", "") or ""
                    self._body_consumed = True
                    rcpt_bytes = self.rfile.read(clen)
                    try:
                        detect_receipt_mime(rcpt_bytes)
                    except ValueError as exc:
                        raise _UnsupportedMediaTypeError(str(exc)) from exc
                    res = attach_receipt(
                        slug,
                        file_bytes=rcpt_bytes,
                        filename=filename,
                        bank_txn_id=tid,
                        entry_id=eid,
                        amount_cents=amt_cents,
                        receipt_date=r_date,
                        vendor_hint=vendor_hint,
                        note=note,
                        data_dir=ddir,
                    )
                    self._send_json(res)
                    return

                body = self._read_json()

                # --- Legacy v0.2 routes ---
                if p == "/api/calc/run":
                    res = dispatch_calc(body["op"], body.get("params") or {})
                    status = HTTPStatus.BAD_REQUEST if "error" in res else HTTPStatus.OK
                    self._send_json(res, status)
                elif p == "/api/ledger/init":
                    self._send_json(init_ledger(ldb, template=body.get("template", "gasb-municipal")))
                elif p == "/api/ledger/post":
                    self._send_json(
                        post_entry(
                            ldb,
                            body["entry_date"],
                            body["fund_code"],
                            body["description"],
                            body["lines"],
                            reference=body.get("reference", ""),
                        )
                    )
                elif p == "/api/ledger/budget":
                    self._send_json(
                        post_budget(ldb, body["entry_date"], body.get("fund_code", "GF"), body["estimated_revenues"], body["appropriations"])
                    )
                elif p == "/api/ledger/encumber":
                    self._send_json(
                        encumber(ldb, body["entry_date"], body.get("fund_code", "GF"), body["amount"], body["po_number"], body["description"])
                    )
                elif p == "/api/ledger/budget-vs-actual":
                    self._send_json(
                        budget_vs_actual(ldb, fund_code=body.get("fund_code", "GF"), start_date=body.get("start_date"), end_date=body.get("end_date"))
                    )
                elif p == "/api/ledger/gasb34-bridge":
                    self._send_json(
                        gasb34_bridge_from_ledger(
                            ldb,
                            body.get("depreciation", "0"),
                            body.get("prior_unavail_inflow", "0"),
                            start_date=body.get("start_date"),
                            end_date=body.get("end_date"),
                        )
                    )
                elif p == "/api/rag/search":
                    hits = search_index(body["query"], db_path=rdb, top_k=int(body.get("top_k", 6)), domain=body.get("domain", "all"))
                    self._send_json({"hits": hits, "count": len(hits)})
                elif p == "/api/chat":
                    chat_ldb = ldb
                    ws_slug: Optional[str] = None
                    if body.get("slug"):
                        ws_slug = validate_workspace_slug(str(body["slug"]))
                        chat_ldb = resolve_workspace_paths(ws_slug, data_dir=ddir).books_db
                    res = run_local_llm_chat(
                        base_url=body["base_url"],
                        model=body.get("model", "qwen3:8b"),
                        user_message=body["message"],
                        history=body.get("history"),
                        ledger_path=chat_ldb,
                        rag_path=rdb,
                        allow_ledger_writes=to_bool(body.get("allow_ledger_writes", False)),
                        workspace_slug=ws_slug,
                        data_dir=ddir,
                        allow_private_lan=_effective_allow_private_lan(
                            to_bool(body.get("allow_private_lan", False)), data_dir=ddir
                        ),
                        no_think=to_bool(body.get("no_think", False)),
                        tool_scope=body.get("tool_scope"),
                    )
                    self._send_json(res)
                elif p == "/api/chat/stream":
                    chat_ldb = ldb
                    ws_slug_stream: Optional[str] = None
                    if body.get("slug"):
                        ws_slug_stream = validate_workspace_slug(str(body["slug"]))
                        chat_ldb = resolve_workspace_paths(ws_slug_stream, data_dir=ddir).books_db
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()

                    def _write_ndjson(ev: Dict[str, Any]) -> None:
                        try:
                            self.wfile.write((json.dumps(ev) + "\n").encode("utf-8"))
                            self.wfile.flush()
                        except BrokenPipeError:
                            pass

                    try:
                        run_local_llm_chat(
                            base_url=body["base_url"],
                            model=body.get("model", "qwen3:8b"),
                            user_message=body["message"],
                            history=body.get("history"),
                            ledger_path=chat_ldb,
                            rag_path=rdb,
                            allow_ledger_writes=to_bool(body.get("allow_ledger_writes", False)),
                            workspace_slug=ws_slug_stream,
                            data_dir=ddir,
                            allow_private_lan=_effective_allow_private_lan(
                                to_bool(body.get("allow_private_lan", False)), data_dir=ddir
                            ),
                            no_think=to_bool(body.get("no_think", False)),
                            tool_scope=body.get("tool_scope"),
                            on_event=_write_ndjson,
                        )
                    except Exception as exc:
                        _write_ndjson({"event": "error", "error": str(exc)})

                # --- v0.3 SMB CPA Workbench POST routes ---
                elif p == "/api/smb/seed-demo":
                    demo_slug = str(body.get("slug") or "apex-plumbing-demo").strip() or "apex-plumbing-demo"
                    res = seed_demo_workspace(
                        slug=demo_slug,
                        overwrite=to_bool(body.get("overwrite", False)),
                        data_dir=ddir,
                        auto_post_core=to_bool(body.get("auto_post_core", True)),
                    )
                    self._send_json(res)
                elif p == "/api/smb/workspaces":
                    slug = _require_slug_from_body(body)
                    res = create_workspace(
                        slug,
                        str(body.get("display_name", "")),
                        template=str(body.get("template", "schedule-c-cash")),
                        tax_year=_parse_int_strict(body.get("tax_year", 2026), "tax_year"),
                        filing_status=str(body.get("filing_status", "single")),
                        industry=str(body.get("industry", "")),
                        ein_last4=str(body.get("ein_last4", "")),
                        fiscal_year_start=body.get("fiscal_year_start") or None,
                        fiscal_year_end=body.get("fiscal_year_end") or None,
                        seed_default_bank=to_bool(body.get("seed_default_bank", False)),
                        data_dir=ddir,
                    )
                    if body.get("account_mix") is not None or body.get("business_summary") is not None:
                        update_client_context(
                            slug,
                            account_mix=body.get("account_mix"),
                            industry=str(body.get("industry", "")),
                            business_summary=body.get("business_summary"),
                            data_dir=ddir,
                        )
                    self._send_json(res)
                elif p == "/api/smb/roll-forward":
                    src_slug = str(body.get("source_slug") or body.get("slug") or "").strip()
                    if not src_slug:
                        raise ValueError("source_slug (or slug) is required.")
                    raw_ty = body.get("target_tax_year")
                    tgt_ty = _parse_int_strict(raw_ty, "target_tax_year") if raw_ty is not None else None
                    self._send_json(
                        roll_forward_workspace(
                            src_slug,
                            target_slug=body.get("target_slug") or None,
                            target_tax_year=tgt_ty,
                            fiscal_year_start=body.get("fiscal_year_start") or None,
                            fiscal_year_end=body.get("fiscal_year_end") or None,
                            actor=str(body.get("actor", "cpa")),
                            require_closed=to_bool(body.get("require_closed", False)),
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/qa/import":
                    slug = _require_slug_from_body(body)
                    csv_content = body.get("csv_content")
                    if csv_content is None:
                        csv_content = body.get("csv_text")
                    if csv_content is None:
                        raise ValueError("csv_content (or csv_text) is required.")
                    self._send_json(
                        import_client_answers(
                            slug,
                            str(csv_content),
                            actor=str(body.get("actor", "cpa")),
                            source_filename=str(body.get("source_filename") or "client_answers.csv"),
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/qa/promote":
                    slug = _require_slug_from_body(body)
                    qa_id = _parse_int_strict(body.get("qa_id"), "qa_id")
                    account_code = str(body.get("account_code") or "").strip()
                    if not account_code:
                        raise ValueError("account_code is required.")
                    self._send_json(
                        promote_client_answer_to_rule(
                            slug,
                            qa_id,
                            account_code,
                            actor=str(body.get("actor", "cpa")),
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/documents/tags":
                    slug = _require_slug_from_body(body)
                    doc_id = _parse_int_strict(body.get("document_id"), "document_id")
                    add_raw = body.get("add")
                    remove_raw = body.get("remove")
                    replace_raw = body.get("tags")
                    add_list: List[str] = []
                    if isinstance(add_raw, list):
                        add_list.extend(str(x) for x in add_raw)
                    elif isinstance(add_raw, str) and add_raw.strip():
                        add_list.append(add_raw)
                    if body.get("add_tag"):
                        add_list.append(str(body.get("add_tag")))
                    rem_list: List[str] = []
                    if isinstance(remove_raw, list):
                        rem_list.extend(str(x) for x in remove_raw)
                    elif isinstance(remove_raw, str) and remove_raw.strip():
                        rem_list.append(remove_raw)
                    if body.get("remove_tag"):
                        rem_list.append(str(body.get("remove_tag")))
                    rep_list: Optional[List[str]] = None
                    if isinstance(replace_raw, list):
                        rep_list = [str(x) for x in replace_raw]
                    self._send_json(
                        update_document_tags(
                            slug,
                            doc_id,
                            add=add_list,
                            remove=rem_list,
                            replace=rep_list,
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/bank-accounts":
                    slug = _require_slug_from_body(body)
                    opening_cents = _parse_cents_field(body, "opening_balance_cents", "opening_balance", default=0)
                    assert opening_cents is not None
                    res = add_bank_account(
                        slug,
                        account_code=str(body.get("account_code", "")),
                        account_name=body.get("account_name"),
                        institution=str(body.get("institution", "")),
                        last4=str(body.get("last4", "")),
                        kind=str(body.get("kind", "checking")),
                        sign_convention=str(body.get("sign_convention", "positive_inflow")),
                        opening_balance_cents=opening_cents,
                        opening_date=body.get("opening_date") or None,
                        data_dir=ddir,
                    )
                    self._send_json(res)
                elif p == "/api/smb/pair-transfers":
                    slug = _require_slug_from_body(body)
                    window_days = _parse_int_strict(body.get("window_days", 4), "window_days")
                    self._send_json(pair_transfers(slug, window_days=window_days, data_dir=ddir))
                elif p == "/api/preferences":
                    self._send_json(save_preferences(body, data_dir=ddir))
                elif p == "/api/llms/test-lan":
                    raw_url = str(body.get("base_url") or body.get("lan_server_url") or "").strip()
                    if not raw_url:
                        raise ValueError("base_url is required (e.g., http://192.168.1.50:18090/v1).")
                    norm_url = normalize_lan_server_url(raw_url)
                    self._send_json(_probe_lan_llm_endpoint(norm_url, timeout=2.5))
                elif p == "/api/smb/workspace/delete":
                    slug = _require_slug_from_body(body)
                    confirm_slug = str(body.get("confirm_slug") or "").strip()
                    self._send_json(delete_workspace(slug, confirm_slug=confirm_slug, data_dir=ddir))
                elif p == "/api/smb/client-context/parse-note":
                    self._send_json(
                        parse_client_ramble_to_config(
                            str(body.get("ramble_text") or body.get("text") or ""),
                            client_name=str(body.get("client_name") or "").strip(),
                            base_url=str(body.get("base_url") or "").strip() or None,
                            model=str(body.get("model") or "").strip() or None,
                            allow_private_lan=_effective_allow_private_lan(
                                to_bool(body.get("allow_private_lan", False)), data_dir=ddir
                            ),
                        )
                    )
                elif p == "/api/smb/client-context":
                    slug = _require_slug_from_body(body)
                    self._send_json(
                        update_client_context(
                            slug,
                            account_mix=body.get("account_mix"),
                            industry=body.get("industry"),
                            business_summary=body.get("business_summary"),
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/writeup-brief/generate":
                    slug = _require_slug_from_body(body)
                    self._send_json(
                        generate_writeup_brief(
                            slug,
                            base_url=str(body.get("base_url") or "").strip() or None,
                            model=str(body.get("model") or "").strip() or None,
                            allow_private_lan=_effective_allow_private_lan(
                                to_bool(body.get("allow_private_lan", False)), data_dir=ddir
                            ),
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/writeup-brief/save":
                    slug = _require_slug_from_body(body)
                    self._send_json(
                        save_writeup_brief(
                            slug,
                            str(body.get("text") or ""),
                            source="cpa_edited",
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/review/approve-batch":
                    slug = _require_slug_from_body(body)
                    items = body.get("items")
                    if not isinstance(items, list) or not items:
                        raise ValueError("items must be a non-empty list.")
                    actor = str(body.get("actor", "cpa"))
                    approved_groups = 0
                    approved_txns = 0
                    errors_list: List[str] = []
                    for item in items:
                        if not isinstance(item, dict):
                            errors_list.append("Each batch item must be a JSON object.")
                            continue
                        act = str(item.get("action", "approve")).strip().lower()
                        if act not in ("approve", "owner_draw", "transfer"):
                            errors_list.append(
                                f"Unsupported batch action {act!r}; expected 'approve', 'owner_draw', or 'transfer'."
                            )
                            continue
                        try:
                            if act == "owner_draw":
                                tids = [_parse_int_strict(x, "bank_txn_ids") for x in (item.get("bank_txn_ids") or [])]
                                if tids:
                                    res_od = mark_owner_draw(slug, tids, actor=actor, data_dir=ddir)
                                    cnt = int(res_od.get("updated_count", 0))
                                    if cnt > 0:
                                        approved_groups += 1
                                        approved_txns += cnt
                            elif act == "transfer":
                                tx_entries = item.get("transactions") or []
                                cnt_here = 0
                                try:
                                    for te in tx_entries:
                                        if not isinstance(te, dict):
                                            continue
                                        tid = _parse_int_strict(te.get("bank_txn_id"), "bank_txn_id")
                                        pid = _parse_optional_int(te.get("paired_bank_txn_id"), "paired_bank_txn_id")
                                        mark_transfer(slug, tid, paired_bank_txn_id=pid, actor=actor, data_dir=ddir)
                                        cnt_here += 1
                                finally:
                                    if cnt_here > 0:
                                        approved_groups += 1
                                        approved_txns += cnt_here
                            else:
                                tids = [_parse_int_strict(x, "bank_txn_ids") for x in (item.get("bank_txn_ids") or [])]
                                tgt = str(item.get("target_account_code", "")).strip()
                                if tids and not tgt:
                                    raise ValueError("target_account_code is required for action 'approve'.")
                                if tids and tgt:
                                    res_ap = approve_transactions(
                                        slug,
                                        tids,
                                        target_account_code=tgt,
                                        actor=actor,
                                        data_dir=ddir,
                                    )
                                    cnt = int(res_ap.get("updated_count", 0))
                                    if cnt > 0:
                                        approved_groups += 1
                                        approved_txns += cnt
                        except Exception as exc:
                            errors_list.append(str(exc))
                    batch_payload: Dict[str, Any] = {
                        "slug": slug,
                        "approved_groups": approved_groups,
                        "approved_txns": approved_txns,
                        "errors": errors_list,
                    }
                    if approved_groups == 0 and errors_list:
                        batch_payload["error"] = errors_list[0]
                        self._send_json(batch_payload, HTTPStatus.BAD_REQUEST)
                    else:
                        self._send_json(batch_payload)
                elif p == "/api/smb/review/approve":
                    slug = _require_slug_from_body(body)
                    txn_ids = [_parse_int_strict(x, "bank_txn_ids") for x in (body.get("bank_txn_ids") or [])]
                    res = approve_transactions(
                        slug,
                        txn_ids,
                        target_account_code=str(body.get("target_account_code", "")),
                        vendor_id=_parse_optional_int(body.get("vendor_id"), "vendor_id"),
                        create_rule=to_bool(body.get("create_rule", False)),
                        rule_scope=str(body.get("rule_scope", "client")),
                        auto_approve_rule=to_bool(body.get("auto_approve_rule", False)),
                        rule_pattern=body.get("rule_pattern") or None,
                        actor=str(body.get("actor", "cpa")),
                        data_dir=ddir,
                    )
                    self._send_json(res)
                elif p == "/api/smb/review/bulk-approve-safe":
                    slug = _require_slug_from_body(body)
                    ba_id = _parse_optional_int(body.get("bank_account_id"), "bank_account_id")
                    self._send_json(
                        _bulk_approve_safe(
                            slug,
                            bank_account_id=ba_id,
                            actor=str(body.get("actor", "cpa")),
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/review/owner-draw":
                    slug = _require_slug_from_body(body)
                    txn_ids = [_parse_int_strict(x, "bank_txn_ids") for x in (body.get("bank_txn_ids") or [])]
                    self._send_json(
                        mark_owner_draw(slug, txn_ids, actor=str(body.get("actor", "cpa")), data_dir=ddir)
                    )
                elif p == "/api/smb/review/transfer":
                    slug = _require_slug_from_body(body)
                    tid = _parse_int_strict(body.get("bank_txn_id"), "bank_txn_id")
                    paired_id = _parse_optional_int(body.get("paired_bank_txn_id"), "paired_bank_txn_id")
                    self._send_json(
                        mark_transfer(
                            slug,
                            tid,
                            paired_bank_txn_id=paired_id,
                            actor=str(body.get("actor", "cpa")),
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/review/split":
                    slug = _require_slug_from_body(body)
                    tid = _parse_int_strict(body.get("bank_txn_id"), "bank_txn_id")
                    raw_splits = body.get("splits") or []
                    norm_splits: List[Dict[str, Any]] = []
                    for item in raw_splits:
                        if not isinstance(item, dict):
                            raise ValueError("Each split item must be an object")
                        sc = _parse_cents_field(item, "signed_cents", "signed_dollars", required=True)
                        norm_splits.append(
                            {
                                "account_code": str(item.get("account_code", "")),
                                "signed_cents": sc,
                                "memo": str(item.get("memo", "")),
                                "vendor_id": _parse_optional_int(item.get("vendor_id"), "vendor_id"),
                            }
                        )
                    self._send_json(
                        split_transaction(
                            slug,
                            tid,
                            norm_splits,
                            actor=str(body.get("actor", "cpa")),
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/review/ask-client":
                    slug = _require_slug_from_body(body)
                    txn_ids = [_parse_int_strict(x, "bank_txn_ids") for x in (body.get("bank_txn_ids") or [])]
                    self._send_json(
                        flag_ask_client(
                            slug,
                            txn_ids,
                            str(body.get("question", "")),
                            actor=str(body.get("actor", "cpa")),
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/review/resolve-answer":
                    slug = _require_slug_from_body(body)
                    tid = _parse_int_strict(body.get("bank_txn_id"), "bank_txn_id")
                    self._send_json(
                        resolve_client_answer(
                            slug,
                            tid,
                            str(body.get("answer", "")),
                            target_account_code=body.get("target_account_code") or None,
                            vendor_id=_parse_optional_int(body.get("vendor_id"), "vendor_id"),
                            actor=str(body.get("actor", "cpa")),
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/review/import-client-answers":
                    slug = _require_slug_from_body(body)
                    self._send_json(
                        import_ask_client_answers(
                            slug,
                            csv_text=body.get("csv_text"),
                            answers=body.get("answers"),
                            actor=str(body.get("actor", "cpa")),
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/review/exclude-dup":
                    slug = _require_slug_from_body(body)
                    txn_ids = [_parse_int_strict(x, "bank_txn_ids") for x in (body.get("bank_txn_ids") or [])]
                    self._send_json(
                        exclude_duplicate(
                            slug,
                            txn_ids,
                            str(body.get("reason", "")),
                            actor=str(body.get("actor", "cpa")),
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/review/signoff":
                    slug = _require_slug_from_body(body)
                    raw_ids = body.get("bank_txn_ids")
                    if not isinstance(raw_ids, list) or not raw_ids:
                        raise ValueError("bank_txn_ids must be a non-empty array of integers.")
                    txn_ids = [_parse_int_strict(x, "bank_txn_ids") for x in raw_ids]
                    self._send_json(
                        signoff_review_transactions(
                            slug,
                            txn_ids,
                            reviewer=str(body.get("reviewer", "")),
                            note=str(body.get("note", "")),
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/post-ready":
                    slug = _require_slug_from_body(body)
                    batch_id = _parse_optional_int(body.get("batch_id"), "batch_id")
                    raw_ids = body.get("bank_txn_ids")
                    txn_ids = [_parse_int_strict(x, "bank_txn_ids") for x in raw_ids] if raw_ids else None
                    self._send_json(
                        post_ready_transactions(
                            slug,
                            batch_id=batch_id,
                            bank_txn_ids=txn_ids,
                            actor=str(body.get("actor", "cpa")),
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/reclass":
                    slug = _require_slug_from_body(body)
                    amt_cents = _parse_cents_field(body, "amount_cents", "amount", required=True)
                    assert amt_cents is not None
                    reviewed_by = body.get("reviewed_by")
                    self._send_json(
                        reclass_posted_entry(
                            slug,
                            _parse_int_strict(body.get("entry_id"), "entry_id"),
                            from_account_code=str(body.get("from_account_code", "")),
                            to_account_code=str(body.get("to_account_code", "")),
                            amount_cents=amt_cents,
                            reclass_date=str(body.get("reclass_date", "")),
                            reason=str(body.get("reason", "")),
                            side_to_move=body.get("side_to_move") or None,
                            vendor_id=_parse_optional_int(body.get("vendor_id"), "vendor_id"),
                            actor=str(body.get("actor", "cpa")),
                            reviewed_by=str(reviewed_by) if reviewed_by is not None else None,
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/reverse-reopen":
                    slug = _require_slug_from_body(body)
                    reviewed_by = body.get("reviewed_by")
                    self._send_json(
                        reverse_and_reopen_txn(
                            slug,
                            _parse_int_strict(body.get("bank_txn_id"), "bank_txn_id"),
                            reversal_date=str(body.get("reversal_date", "")),
                            reason=str(body.get("reason", "")),
                            actor=str(body.get("actor", "cpa")),
                            reviewed_by=str(reviewed_by) if reviewed_by is not None else None,
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/rules":
                    slug = _require_slug_from_body(body)
                    self._send_json(
                        upsert_rule(
                            slug,
                            pattern=str(body.get("pattern", "")),
                            target_account_code=str(body.get("target_account_code", "")),
                            match_type=str(body.get("match_type", "contains")),
                            scope=str(body.get("scope", "client")),
                            vendor_id=_parse_optional_int(body.get("vendor_id"), "vendor_id"),
                            vendor_name=str(body.get("vendor_name", "")),
                            auto_approve=to_bool(body.get("auto_approve", False)),
                            priority=_parse_int_strict(body.get("priority", 100), "priority"),
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/vendors":
                    slug = _require_slug_from_body(body)
                    aliases = body.get("aliases")
                    if isinstance(aliases, str):
                        aliases = [a.strip() for a in aliases.split(",") if a.strip()]
                    self._send_json(
                        upsert_vendor(
                            slug,
                            name=str(body.get("name", "")),
                            tax_classification=str(body.get("tax_classification", "unknown")),
                            w9_status=str(body.get("w9_status", "missing")),
                            tin_last4=str(body.get("tin_last4", "")),
                            is_legal_or_medical=to_bool(body.get("is_legal_or_medical", False)),
                            default_account_code=body.get("default_account_code") or None,
                            aliases=aliases,
                            notes=str(body.get("notes", "")),
                            data_dir=ddir,
                        )
                    )
                elif p in ("/api/smb/reconcile/compute", "/api/smb/reconcile/draft", "/api/smb/reconcile/finalize"):
                    slug = _require_slug_from_body(body)
                    ba_id = _parse_int_strict(body.get("bank_account_id"), "bank_account_id")
                    opening_cents = _parse_cents_field(body, "opening_cents", "opening", required=True)
                    closing_cents = _parse_cents_field(body, "closing_cents", "closing", required=True)
                    assert opening_cents is not None and closing_cents is not None
                    batch_id = _parse_optional_int(body.get("batch_id"), "batch_id")
                    common = dict(
                        period_start=str(body.get("period_start", "")),
                        period_end=str(body.get("period_end", "")),
                        opening_cents=opening_cents,
                        closing_cents=closing_cents,
                        batch_id=batch_id,
                        data_dir=ddir,
                    )
                    if p == "/api/smb/reconcile/compute":
                        self._send_json(compute_reconciliation(slug, ba_id, **common))
                    elif p == "/api/smb/reconcile/draft":
                        self._send_json(
                            save_draft_reconciliation(
                                slug,
                                ba_id,
                                reconciled_by=str(body.get("reconciled_by", "cpa")),
                                prepared_by=body.get("prepared_by"),
                                note=str(body.get("note", "")),
                                **common,
                            )
                        )
                    else:
                        self._send_json(
                            finalize_reconciliation(
                                slug,
                                ba_id,
                                reconciled_by=str(body.get("reconciled_by", "cpa")),
                                note=str(body.get("note", "")),
                                **common,
                            )
                        )
                elif p == "/api/smb/reconcile/signoff":
                    slug = _require_slug_from_body(body)
                    ba_id = _parse_int_strict(body.get("bank_account_id"), "bank_account_id")
                    self._send_json(
                        signoff_reconciliation(
                            slug,
                            ba_id,
                            period_start=str(body.get("period_start", "")),
                            period_end=str(body.get("period_end", "")),
                            reviewer=str(body.get("reviewer", "")),
                            note=str(body.get("note", "")),
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/policy":
                    slug = _require_slug_from_body(body)
                    paths = resolve_workspace_paths(slug, data_dir=ddir)
                    req_flag = to_bool(body.get("require_two_step_signoff", False))
                    self._send_json(
                        set_workspace_policy(
                            paths.books_db,
                            require_two_step_signoff=req_flag,
                            actor=str(body.get("actor", "cpa")),
                        )
                    )
                elif p == "/api/smb/period-lock":
                    slug = _require_slug_from_body(body)
                    paths = resolve_workspace_paths(slug, data_dir=ddir)
                    self._send_json(
                        set_period_lock(
                            paths.books_db,
                            str(body.get("event_type", "")),
                            str(body.get("lock_through_date", "")),
                            str(body.get("reason", "")),
                            actor=str(body.get("actor", "cpa")),
                        )
                    )
                elif p == "/api/smb/tax-profile":
                    slug = _require_slug_from_body(body)
                    self._send_json(_update_tax_profile(slug, body, data_dir=ddir))
                elif p == "/api/smb/est-tax-payment":
                    slug = _require_slug_from_body(body)
                    self._send_json(_add_est_tax_payment(slug, body, data_dir=ddir))
                elif p == "/api/smb/classify":
                    slug = _require_slug_from_body(body)
                    raw_max_g = body.get("max_groups")
                    max_g = None if raw_max_g is None else _parse_int_strict(raw_max_g, "max_groups")
                    self._send_json(
                        classify_uncovered_payees(
                            slug,
                            base_url=str(body.get("base_url", "http://127.0.0.1:11434/v1")),
                            model=str(body.get("model", "qwen3:8b")),
                            max_groups=max_g,
                            strictness=str(body.get("strictness") or "").strip() or None,
                            escalation_base_url=str(body.get("escalation_base_url") or "").strip() or None,
                            escalation_model=str(body.get("escalation_model") or "").strip() or None,
                            allow_private_lan=_effective_allow_private_lan(
                                to_bool(body.get("allow_private_lan", False)), data_dir=ddir
                            ),
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/classify/stream":
                    slug = _require_slug_from_body(body)
                    raw_max_g = body.get("max_groups")
                    max_g = None if raw_max_g is None else _parse_int_strict(raw_max_g, "max_groups")
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()

                    def _write_cls_ndjson(ev: Dict[str, Any]) -> None:
                        try:
                            self.wfile.write((json.dumps(ev) + "\n").encode("utf-8"))
                            self.wfile.flush()
                        except BrokenPipeError:
                            pass

                    try:
                        cls_res = classify_uncovered_payees(
                            slug,
                            base_url=str(body.get("base_url", "http://127.0.0.1:11434/v1")),
                            model=str(body.get("model", "qwen3:8b")),
                            max_groups=max_g,
                            strictness=str(body.get("strictness") or "").strip() or None,
                            escalation_base_url=str(body.get("escalation_base_url") or "").strip() or None,
                            escalation_model=str(body.get("escalation_model") or "").strip() or None,
                            allow_private_lan=_effective_allow_private_lan(
                                to_bool(body.get("allow_private_lan", False)), data_dir=ddir
                            ),
                            data_dir=ddir,
                            on_progress=_write_cls_ndjson,
                        )
                        _write_cls_ndjson({"type": "done", "result": cls_res})
                    except Exception as exc:
                        _write_cls_ndjson({"type": "error", "error": str(exc)})
                elif p == "/api/smb/packet":
                    slug = _require_slug_from_body(body)
                    ty = _parse_int_strict(body.get("tax_year", 2026), "tax_year")
                    self._send_json(build_year_end_packet(slug, tax_year=ty, data_dir=ddir))
                elif p == "/api/smb/audit-prior-books":
                    slug = _require_slug_from_body(body)
                    ty = _parse_optional_int(body.get("tax_year"), "tax_year")
                    rep_tax = _parse_cents_field(
                        body,
                        "prior_reported_tax_income_cents",
                        "prior_reported_tax_income",
                        required=False,
                    )
                    mat_cents = _parse_cents_field(
                        body,
                        "materiality_threshold_cents",
                        "materiality_threshold",
                        required=False,
                    )
                    prior_accts = body.get("prior_accounts")
                    if prior_accts is not None and not isinstance(prior_accts, list):
                        raise ValueError("prior_accounts must be a list of account objects")
                    res = audit_prior_bookkeeper(
                        slug,
                        tax_year=ty,
                        start_date=str(body["start_date"]).strip() if body.get("start_date") else None,
                        end_date=str(body["end_date"]).strip() if body.get("end_date") else None,
                        prior_tb_csv=str(body["prior_tb_csv"]) if body.get("prior_tb_csv") else None,
                        prior_accounts=prior_accts,
                        prior_gl_csv=str(body["prior_gl_csv"]) if body.get("prior_gl_csv") else None,
                        prior_reported_tax_income_cents=rep_tax,
                        materiality_threshold_cents=mat_cents if mat_cents is not None else 50_000,
                        data_dir=ddir,
                    )
                    self._send_json({**res, "markdown": render_prior_book_audit_md(res)})
                elif p == "/api/smb/receipts/attach":
                    slug = _require_slug_from_body(body)
                    rid = _parse_int_strict(body.get("receipt_id"), "receipt_id")
                    tid = (
                        _parse_int_strict(body.get("bank_txn_id"), "bank_txn_id")
                        if body.get("bank_txn_id") is not None
                        else None
                    )
                    eid = (
                        _parse_int_strict(body.get("entry_id"), "entry_id")
                        if body.get("entry_id") is not None
                        else None
                    )
                    self._send_json(
                        attach_receipt(
                            slug,
                            receipt_id=rid,
                            bank_txn_id=tid,
                            entry_id=eid,
                            note=str(body.get("note", "")),
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/smb/receipts/ocr":
                    slug = _require_slug_from_body(body)
                    rid = _parse_int_strict(body.get("receipt_id"), "receipt_id")
                    model = str(body.get("model") or "").strip() or None
                    base_url = str(body.get("base_url") or DEFAULT_OLLAMA_URL).strip()
                    backend = str(body.get("backend") or "auto").strip().lower()
                    allow_private_lan = _effective_allow_private_lan(
                        to_bool(body.get("allow_private_lan", False)), data_dir=ddir
                    )
                    win = _parse_int_strict(body.get("window_days", 7), "window_days")
                    self._send_json(
                        ocr_receipt(
                            slug,
                            rid,
                            model=model,
                            base_url=base_url,
                            backend=backend,
                            allow_private_lan=allow_private_lan,
                            window_days=win,
                            data_dir=ddir,
                        )
                    )
                elif p == "/api/setup/claude":
                    res = configure_mcp_client(
                        "claude",
                        dry_run=bool(body.get("dry_run", False)),
                        acknowledge_cloud_egress=bool(body.get("acknowledge_cloud_egress", False)),
                        data_dir=ddir,
                    )
                    self._send_json(res)
                elif p == "/api/setup/claude-code":
                    res = configure_mcp_client(
                        "claude-code",
                        dry_run=bool(body.get("dry_run", False)),
                        acknowledge_cloud_egress=bool(body.get("acknowledge_cloud_egress", False)),
                        data_dir=ddir,
                    )
                    self._send_json(res)
                elif p == "/api/setup/local-ai/enable":
                    mgr = self.server.local_llm_manager  # type: ignore[attr-defined]
                    res = mgr.enable_async(
                        tier_id=str(body.get("tier_id") or "").strip() or None,
                        custom_filename=str(body.get("custom_filename") or "").strip() or None,
                        install_engine_only=bool(body.get("install_engine_only", False)),
                        consent_download=bool(body.get("consent_download", False)),
                    )
                    self._send_json(res)
                elif p == "/api/setup/local-ai/cancel":
                    mgr = self.server.local_llm_manager  # type: ignore[attr-defined]
                    self._send_json(mgr.cancel_download())
                elif p == "/api/setup/local-ai/stop":
                    mgr = self.server.local_llm_manager  # type: ignore[attr-defined]
                    self._send_json(mgr.stop(user_requested=True))
                elif p == "/api/setup/local-voice/install":
                    vmgr = self.server.local_voice_manager  # type: ignore[attr-defined]
                    res = vmgr.install_async(
                        voice_id=str(body.get("voice_id") or "").strip() or None,
                        consent_download=bool(body.get("consent_download", False)),
                    )
                    self._send_json(res)
                elif p == "/api/setup/local-voice/cancel":
                    vmgr = self.server.local_voice_manager  # type: ignore[attr-defined]
                    self._send_json(vmgr.cancel_download())
                elif p == "/api/setup/local-voice/remove":
                    vmgr = self.server.local_voice_manager  # type: ignore[attr-defined]
                    self._send_json(vmgr.remove_downloads())
                elif p == "/api/check-updates":
                    self._send_json(check_for_updates())
                elif p == "/api/shutdown":
                    if not allow_shutdown:
                        self._send_json(
                            {"error": "Shutdown is only enabled when launched via the LocalCPA Desktop App."},
                            HTTPStatus.FORBIDDEN,
                        )
                        return
                    self._send_json({"ok": True, "stopping": True})
                    threading.Timer(0.15, self.server.shutdown).start()
                    return
                else:
                    self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
            except _PayloadTooLargeError as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            except (CloudEgressPermissionError, PermissionError) as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.FORBIDDEN)
            except _UnsupportedMediaTypeError as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            except PdfStatementIdentityMismatchError as exc:
                self._send_json(
                    {
                        "error": str(exc),
                        "identity_mismatch": exc.details,
                    },
                    HTTPStatus.CONFLICT,
                )
            except PdfIntakeDependencyError as exc:
                self._send_json(
                    {
                        "error": str(exc),
                        "missing_optional_dependency": "pdfplumber",
                        "install_hint": "pip install 'localcpa[pdf-intake]'",
                    },
                    HTTPStatus.NOT_IMPLEMENTED,
                )
            except RuntimeError as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.SERVICE_UNAVAILABLE)
            except FileNotFoundError as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.NOT_FOUND)
            except Exception as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    srv = LocalCPAServer((host, port), LocalCPAHandler)
    actual_port = srv.server_address[1]
    srv.session_token = token
    srv.local_llm_manager = LocalAIRuntimeManager(data_dir=ddir)
    srv.local_voice_manager = LocalVoiceRuntimeManager(data_dir=ddir)
    srv.allowed_hosts = {
        f"127.0.0.1:{actual_port}",
        f"localhost:{actual_port}",
        f"[::1]:{actual_port}",
    }
    if allow_remote_unsafe and host not in ("0.0.0.0", "::"):
        srv.allowed_hosts.add(f"{host.lower()}:{actual_port}")
    return srv


def serve_web(
    host: str = "127.0.0.1",
    port: int = 8742,
    open_browser: bool = True,
    ledger_path: Optional[Path] = None,
    rag_path: Optional[Path] = None,
    allow_remote_unsafe: bool = False,
    data_dir: Optional[Path] = None,
) -> None:
    if allow_remote_unsafe and not is_loopback_host(host):
        print(
            f"WARNING: Binding LocalCPA web UI to non-loopback address {host}:{port}. "
            "Do NOT expose LocalCPA to untrusted networks without TLS and authentication.",
            file=sys.stderr,
        )
    srv = create_server(
        host=host,
        port=port,
        ledger_path=ledger_path,
        rag_path=rag_path,
        allow_remote_unsafe=allow_remote_unsafe,
        data_dir=data_dir,
    )
    url = f"http://{host}:{srv.server_address[1]}"
    print(f"LocalCPA Workbench running at {url} (100% local · Ctrl+C to stop)", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped LocalCPA Workbench.")
    finally:
        srv.server_close()
