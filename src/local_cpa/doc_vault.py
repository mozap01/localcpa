"""
Auto-tagged, searchable local Documents Vault for LocalCPA workspaces.

Keeps `source_documents` strictly append-only (Schema v2 / SMB v1 NoCRUD invariant)
while storing mutable document classification metadata, auto-generated `display_title`s,
and user-editable tags in sidecar tables (`source_document_meta`, `source_document_tags`).

Zero external dependencies, zero cloud egress, 0600 path-confined local storage.
"""
from __future__ import annotations

import datetime
import re
import sqlite3
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .ledger import _safe_rollback, _utc_now_iso
from .primitives import fmt_money, strict_int
from .schema_smb import (
    ensure_smb_schema,
    has_receipt_attachments_table,
    has_smb_schema,
    has_source_document_tags_table,
)
from .workspaces import (
    open_workspace_ledger,
    open_workspace_ledger_ro,
    resolve_workspace_paths,
    store_source_document,
)

DOC_KIND_LABELS: Dict[str, str] = {
    "bank_statement": "Bank Statement",
    "credit_card": "Credit Card Statement",
    "insurance": "Insurance Policy / Renewal",
    "mortgage": "Mortgage Statement",
    "cd_notice": "CD Maturity Notice",
    "retirement": "401(k) / Retirement Summary",
    "brokerage": "Brokerage Balance Snapshot",
    "tax_form": "Tax Form",
    "receipt": "Receipt",
    "supporting_doc": "Supporting Document",
}

TAG_DISPLAY_LABELS: Dict[str, str] = {
    "bank-statement": "Bank Statement",
    "credit-card": "Credit Card",
    "insurance": "Insurance",
    "mortgage": "Mortgage",
    "cd-notice": "CD Notice",
    "retirement": "Retirement",
    "brokerage": "Brokerage",
    "tax-form": "Tax Form",
    "receipt": "Receipt",
    "supporting-doc": "Supporting Docs",
}

_TAG_INVALID_RE = re.compile(r"[^a-z0-9-]+")
_TAG_SEP_RE = re.compile(r"[\s_/]+")
_MULTI_DASH_RE = re.compile(r"-{2,}")
_YEAR_RE = re.compile(r"\b(20[1-3]\d)\b")
_RETIREMENT_DOC_RE = re.compile(
    r"(?<![a-z0-9])(?:401\s*\(?k\)?|ira|roth|retirement|pension)(?![a-z0-9])"
)
_GENERIC_FILENAME_RE = re.compile(
    r"^(?:getdocument|document(?:-?pdf)?|doc|download|file|scan|statement|stmt|"
    r"activity|transactions|export|untitled|attachment|image|img|photo|receipt|"
    r"\d{6,}(?:[-_][a-z0-9]+)*|[0-9a-f]{8,})$",
    re.IGNORECASE,
)

_SUPPORTING_INSTITUTIONS: Tuple[Tuple[str, str], ...] = (
    ("apple federal credit union", "Apple FCU"),
    ("applefcu", "Apple FCU"),
    ("usaa", "USAA"),
    ("jpmorgan chase", "Chase"),
    ("chase.com", "Chase"),
    ("chase ", "Chase"),
    ("american express", "American Express"),
    ("amex", "American Express"),
    ("bank of america", "Bank of America"),
    ("wells fargo", "Wells Fargo"),
    ("capital one", "Capital One"),
    ("citibank", "Citi"),
    ("fidelity", "Fidelity"),
    ("vanguard", "Vanguard"),
    ("charles schwab", "Charles Schwab"),
    ("schwab", "Charles Schwab"),
    ("geico", "GEICO"),
    ("progressive", "Progressive"),
    ("state farm", "State Farm"),
    ("allstate", "Allstate"),
    ("liberty mutual", "Liberty Mutual"),
    ("travelers", "Travelers"),
    ("nationwide", "Nationwide"),
    ("empower", "Empower"),
    ("principal", "Principal"),
    ("t. rowe price", "T. Rowe Price"),
    ("mercury", "Mercury"),
    ("rocket mortgage", "Rocket Mortgage"),
    ("mr. cooper", "Mr. Cooper"),
    ("pennymac", "PennyMac"),
)

_MONTH_ABBR = (
    "",
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)


def normalize_doc_tag(tag: str) -> str:
    """Normalize a document tag to lowercase kebab-case (1-40 chars)."""
    raw = str(tag or "").strip().lower()
    raw = _TAG_SEP_RE.sub("-", raw)
    raw = _TAG_INVALID_RE.sub("", raw)
    raw = _MULTI_DASH_RE.sub("-", raw).strip("-")
    if not raw:
        raise ValueError("Tag must contain at least one letter or digit.")
    return raw[:40]


def _format_period_label(period_start: str = "", period_end: str = "") -> str:
    """Format ISO dates into a concise human period label like 'Dec 2026' or 'Nov–Dec 2026'."""
    p_start = str(period_start or "").strip()
    p_end = str(period_end or "").strip()
    d_start: Optional[datetime.date] = None
    d_end: Optional[datetime.date] = None
    try:
        if len(p_start) >= 10:
            d_start = datetime.date.fromisoformat(p_start[:10])
    except ValueError:
        d_start = None
    try:
        if len(p_end) >= 10:
            d_end = datetime.date.fromisoformat(p_end[:10])
    except ValueError:
        d_end = None

    if d_start and d_end:
        if d_start.year == d_end.year and d_start.month == d_end.month:
            return f"{_MONTH_ABBR[d_end.month]} {d_end.year}"
        if d_start.year == d_end.year:
            return f"{_MONTH_ABBR[d_start.month]}-{_MONTH_ABBR[d_end.month]} {d_end.year}"
        return f"{_MONTH_ABBR[d_start.month]} {d_start.year}-{_MONTH_ABBR[d_end.month]} {d_end.year}"
    if d_end:
        return f"{_MONTH_ABBR[d_end.month]} {d_end.year}"
    if d_start:
        return f"{_MONTH_ABBR[d_start.month]} {d_start.year}"
    return ""


def _extract_supporting_institution(text: str = "", filename: str = "") -> str:
    scopes = ((text or "")[:2000].lower(), (filename or "").lower())
    for scope in scopes:
        if not scope:
            continue
        for needle, display in _SUPPORTING_INSTITUTIONS:
            if needle in scope:
                return display
    return ""


def _extract_year_hint(text: str = "", filename: str = "", fallback_iso: str = "") -> str:
    for src in ((text or "")[:2500], filename or ""):
        m = _YEAR_RE.search(src)
        if m:
            return m.group(1)
    if fallback_iso and len(fallback_iso) >= 4 and fallback_iso[:4].isdigit():
        return fallback_iso[:4]
    return ""


def _clean_stem_title(filename: str) -> str:
    stem = Path(str(filename or "")).stem.strip()
    if not stem or _GENERIC_FILENAME_RE.match(stem):
        return ""
    cleaned = re.sub(r"[_\-]+", " ", stem)
    cleaned = " ".join(cleaned.split())
    return cleaned[:80]


def build_statement_display_title(
    *,
    institution: str = "",
    kind: str = "checking",
    last4: str = "",
    period_start: str = "",
    period_end: str = "",
    filename: str = "",
) -> str:
    """Build a crisp readable title for an imported bank or credit-card statement."""
    eff_kind = str(kind or "checking").strip().lower()
    if eff_kind == "credit_card":
        kind_label = "Credit Card Statement"
    elif eff_kind == "savings":
        kind_label = "Savings Statement"
    else:
        kind_label = "Checking Statement"

    inst = str(institution or "").strip()
    if not inst:
        inst = _extract_supporting_institution("", filename)

    base = f"{inst} — {kind_label}" if inst else kind_label
    clean_l4 = re.sub(r"\D", "", str(last4 or ""))[-4:]
    if clean_l4:
        base = f"{base} ····{clean_l4}"

    period_lbl = _format_period_label(period_start, period_end)
    if period_lbl:
        base = f"{base} ({period_lbl})"
    return base


def build_receipt_display_title(
    *,
    vendor_hint: str = "",
    receipt_date: str = "",
    filename: str = "",
) -> str:
    """Build a clean readable title for an uploaded receipt."""
    vendor = str(vendor_hint or "").strip()
    stem = _clean_stem_title(filename)
    if vendor:
        base = f"Receipt — {vendor}"
    elif stem:
        base = f"Receipt — {stem}"
    else:
        base = "Receipt"
    rdate = str(receipt_date or "").strip()
    if rdate:
        base = f"{base} ({rdate[:10]})"
    return base


def build_supporting_display_title(
    *,
    doc_kind: str,
    doc_label: str,
    filename: str = "",
    text: str = "",
) -> str:
    """Build a clean readable title for a supporting non-statement document."""
    inst = _extract_supporting_institution(text, filename)
    year = _extract_year_hint(text, filename)
    clean_label = str(doc_label or DOC_KIND_LABELS.get(doc_kind, "Supporting Document")).strip()
    if doc_kind == "supporting_doc":
        stem = _clean_stem_title(filename)
        if stem:
            clean_label = stem
    base = f"{inst} — {clean_label}" if inst else clean_label
    if year and year not in base:
        base = f"{base} ({year})"
    return base


def classify_supporting_doc(
    detected_label: str,
    *,
    filename: str = "",
    text: str = "",
) -> Dict[str, Any]:
    """
    Map a detected non-statement supporting document label into canonical
    `doc_kind`, `doc_label`, `tags`, and auto-generated `display_title`.
    """
    low = f"{detected_label or ''} {filename or ''}".lower()

    if "insurance" in low or "policy" in low or "auto id card" in low:
        doc_kind = "insurance"
        doc_label = "Insurance Policy / Renewal"
        tags = ["supporting-doc", "insurance"]
    elif "mortgage" in low:
        doc_kind = "mortgage"
        doc_label = "Mortgage Statement"
        tags = ["supporting-doc", "mortgage"]
    elif "maturity" in low or "certificate" in low or " cd " in f" {low} ":
        doc_kind = "cd_notice"
        doc_label = "CD Maturity Notice"
        tags = ["supporting-doc", "cd-notice"]
    elif _RETIREMENT_DOC_RE.search(low):
        doc_kind = "retirement"
        doc_label = "401(k) / Retirement Summary"
        tags = ["supporting-doc", "retirement"]
    elif "balance snapshot" in low or "brokerage" in low or "balances for account" in low:
        doc_kind = "brokerage"
        doc_label = "Brokerage Balance Snapshot"
        tags = ["supporting-doc", "brokerage"]
    elif any(
        k in low
        for k in ("tax form", "w-2", "w2", "1099", "1098", "k-1", "w-9", "w9", "1040")
    ):
        doc_kind = "tax_form"
        clean_det = str(detected_label or "").strip()
        doc_label = clean_det or "Tax Form"
        tags = ["supporting-doc", "tax-form"]
    else:
        doc_kind = "supporting_doc"
        doc_label = str(detected_label or "Supporting Document").strip() or "Supporting Document"
        tags = ["supporting-doc"]

    display_title = build_supporting_display_title(
        doc_kind=doc_kind,
        doc_label=doc_label,
        filename=filename,
        text=text,
    )
    return {
        "doc_kind": doc_kind,
        "doc_label": doc_label,
        "display_title": display_title,
        "tags": tags,
    }


def record_document_meta_on_con(
    con: sqlite3.Connection,
    source_document_id: int,
    *,
    doc_kind: str,
    doc_label: str,
    display_title: str,
    auto_tags: Iterable[str],
    note: str = "",
    now: Optional[str] = None,
) -> List[str]:
    """
    Record or refresh `source_document_meta` and insert auto-tags into
    `source_document_tags` using an existing open transaction connection.
    """
    doc_id = strict_int(source_document_id, "source_document_id")
    ts = now or _utc_now_iso()
    clean_kind = str(doc_kind or "supporting_doc").strip().lower() or "supporting_doc"
    clean_label = str(doc_label or DOC_KIND_LABELS.get(clean_kind, "Supporting Document")).strip()
    clean_title = str(display_title or clean_label).strip()
    clean_note = str(note or "").strip()

    con.execute(
        """
        INSERT INTO source_document_meta(
            source_document_id, doc_kind, doc_label, display_title, note, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(source_document_id) DO UPDATE SET
            doc_kind = excluded.doc_kind,
            doc_label = excluded.doc_label,
            display_title = CASE
                WHEN excluded.display_title != '' THEN excluded.display_title
                ELSE source_document_meta.display_title
            END,
            note = CASE
                WHEN excluded.note != '' THEN excluded.note
                ELSE source_document_meta.note
            END,
            updated_at = excluded.updated_at
        """,
        (doc_id, clean_kind, clean_label, clean_title, clean_note, ts),
    )

    normalized_tags: List[str] = []
    for t in auto_tags:
        nt = normalize_doc_tag(t)
        if nt not in normalized_tags:
            normalized_tags.append(nt)
        con.execute(
            """
            INSERT OR IGNORE INTO source_document_tags(
                source_document_id, tag, is_auto, created_at
            ) VALUES (?, ?, 1, ?)
            """,
            (doc_id, nt, ts),
        )

    rows = con.execute(
        "SELECT tag FROM source_document_tags WHERE source_document_id = ? ORDER BY is_auto DESC, tag ASC",
        (doc_id,),
    ).fetchall()
    return [str(r["tag"]) for r in rows]


def file_supporting_document(
    slug: str,
    content: bytes,
    *,
    filename: str,
    mime_type: str,
    detected_label: str,
    extracted_text: str = "",
    note: str = "",
    data_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Save a non-statement supporting document safely into the workspace's `0600`
    path-confined `documents/` store (`source_documents`), auto-tag it, and return
    a clean 200-ready summary payload.
    """
    doc = store_source_document(
        slug,
        bytes(content),
        filename,
        mime_type=mime_type,
        data_dir=data_dir,
    )
    info = classify_supporting_doc(
        detected_label,
        filename=doc["filename"],
        text=extracted_text,
    )
    now = _utc_now_iso()
    con = open_workspace_ledger(slug, data_dir=data_dir)
    in_tx = False
    try:
        con.execute("BEGIN IMMEDIATE")
        in_tx = True
        ensure_smb_schema(con)
        tags = record_document_meta_on_con(
            con,
            int(doc["id"]),
            doc_kind=info["doc_kind"],
            doc_label=info["doc_label"],
            display_title=info["display_title"],
            auto_tags=info["tags"],
            note=note,
            now=now,
        )
        con.execute("COMMIT")
        in_tx = False
    except Exception:
        _safe_rollback(con, in_tx)
        raise
    finally:
        con.close()

    return {
        "filed_as_supporting": True,
        "document_id": int(doc["id"]),
        "filename": doc["filename"],
        "display_title": info["display_title"],
        "doc_kind": info["doc_kind"],
        "doc_label": info["doc_label"],
        "tags": tags,
        "mime_type": doc["mime_type"],
        "byte_size": int(doc["byte_size"]),
        "uploaded_at": doc["uploaded_at"],
        "sha256": doc["sha256"],
        "sha256_prefix": str(doc["sha256"])[:12],
        "deduplicated": bool(doc.get("deduplicated", False)),
        "message": f"Filed in Documents ({info['doc_label']})",
    }


def _infer_legacy_doc_info(
    filename: str,
    batch_row: Optional[Dict[str, Any]],
    receipt_row: Optional[Dict[str, Any]],
) -> Tuple[str, str, str, List[str]]:
    """Infer `(doc_kind, doc_label, display_title, default_tags)` for legacy source_documents."""
    if batch_row is not None:
        bkind = str(batch_row.get("bank_kind") or "checking").strip().lower()
        if bkind == "credit_card":
            doc_kind = "credit_card"
            tags = ["credit-card"]
        else:
            doc_kind = "bank_statement"
            tags = ["bank-statement"]
        doc_label = DOC_KIND_LABELS[doc_kind]
        display_title = build_statement_display_title(
            institution=str(batch_row.get("institution") or ""),
            kind=bkind,
            last4=str(batch_row.get("last4") or ""),
            period_start=str(batch_row.get("period_start") or ""),
            period_end=str(batch_row.get("period_end") or ""),
            filename=filename,
        )
        return (doc_kind, doc_label, display_title, tags)

    if receipt_row is not None:
        doc_kind = "receipt"
        doc_label = DOC_KIND_LABELS[doc_kind]
        display_title = build_receipt_display_title(
            vendor_hint=str(receipt_row.get("vendor_hint") or ""),
            receipt_date=str(receipt_row.get("receipt_date") or ""),
            filename=filename,
        )
        return (doc_kind, doc_label, display_title, ["receipt"])

    info = classify_supporting_doc("", filename=filename, text="")
    return (info["doc_kind"], info["doc_label"], info["display_title"], list(info["tags"]))


def _build_document_record(
    sd_row: Dict[str, Any],
    meta_row: Optional[Dict[str, Any]],
    stored_tags: Optional[List[str]],
    batch_row: Optional[Dict[str, Any]],
    receipt_row: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    doc_id = int(sd_row["id"])
    filename = str(sd_row["filename"] or "")
    sha = str(sd_row["sha256"] or "")

    inferred_kind, inferred_label, inferred_title, inferred_tags = _infer_legacy_doc_info(
        filename, batch_row, receipt_row
    )

    if meta_row is not None:
        doc_kind = str(meta_row.get("doc_kind") or inferred_kind)
        doc_label = str(meta_row.get("doc_label") or DOC_KIND_LABELS.get(doc_kind, inferred_label))
        display_title = str(meta_row.get("display_title") or "").strip() or inferred_title
        tags = list(stored_tags) if stored_tags is not None else []
        note = str(meta_row.get("note") or "")
    else:
        doc_kind = inferred_kind
        doc_label = inferred_label
        display_title = inferred_title
        tags = list(stored_tags) if stored_tags else inferred_tags
        note = ""

    linked_account: Optional[Dict[str, Any]] = None
    batch_id: Optional[int] = None
    period_start = ""
    period_end = ""
    row_count: Optional[int] = None
    variance_cents: Optional[int] = None

    if batch_row is not None:
        batch_id = int(batch_row["id"])
        period_start = str(batch_row.get("period_start") or "")
        period_end = str(batch_row.get("period_end") or "")
        row_count = int(batch_row.get("row_count") or 0)
        bkind = str(batch_row.get("bank_kind") or "checking")
        inst = str(batch_row.get("institution") or "") or (
            "Credit Card" if bkind == "credit_card" else "Checking"
        )
        l4 = str(batch_row.get("last4") or "")
        acct_code = str(batch_row.get("account_code") or "")
        l4_part = f" ····{l4}" if l4 else ""
        linked_account = {
            "bank_account_id": int(batch_row["bank_account_id"]),
            "account_code": acct_code,
            "institution": str(batch_row.get("institution") or ""),
            "last4": l4,
            "kind": bkind,
            "label": f"{acct_code} · {inst}{l4_part}".strip(" ·"),
        }
        has_open = batch_row.get("opening_cents") is not None
        has_close = batch_row.get("closing_cents") is not None
        var_c = int(batch_row.get("variance_cents") or 0)
        variance_cents = var_c
        if not has_open or not has_close:
            tie_out_status = "preview"
            tie_out_label = "Preview"
        elif var_c == 0 and bool(batch_row.get("reconciled_tie_out")):
            tie_out_status = "tied"
            tie_out_label = "$0.00 Tie-Out"
        else:
            tie_out_status = "variance"
            tie_out_label = f"Variance {fmt_money(Decimal(var_c) / Decimal('100'))}"
    elif receipt_row is not None or doc_kind == "receipt":
        tie_out_status = "receipt"
        tie_out_label = "Matched Receipt" if (receipt_row and receipt_row.get("bank_txn_id")) else "Receipt"
    else:
        tie_out_status = "supporting"
        tie_out_label = "Supporting Doc"

    return {
        "id": doc_id,
        "filename": filename,
        "display_title": display_title,
        "doc_kind": doc_kind,
        "doc_label": doc_label,
        "tags": tags,
        "mime_type": str(sd_row.get("mime_type") or "application/octet-stream"),
        "byte_size": int(sd_row.get("byte_size") or 0),
        "uploaded_at": str(sd_row.get("uploaded_at") or ""),
        "sha256": sha,
        "sha256_prefix": sha[:12],
        "linked_account": linked_account,
        "batch_id": batch_id,
        "period_start": period_start,
        "period_end": period_end,
        "row_count": row_count,
        "tie_out_status": tie_out_status,
        "tie_out_label": tie_out_label,
        "variance_cents": variance_cents,
        "note": note,
    }


def _fetch_all_documents_on_con(con: sqlite3.Connection) -> List[Dict[str, Any]]:
    if not has_smb_schema(con):
        return []

    sd_rows = [
        dict(r)
        for r in con.execute(
            """
            SELECT id, sha256, filename, mime_type, byte_size, rel_path, uploaded_at
            FROM source_documents
            ORDER BY uploaded_at DESC, id DESC
            """
        ).fetchall()
    ]
    if not sd_rows:
        return []

    has_meta_tables = has_source_document_tags_table(con)
    meta_by_doc: Dict[int, Dict[str, Any]] = {}
    tags_by_doc: Dict[int, List[str]] = {}
    if has_meta_tables:
        for r in con.execute(
            "SELECT source_document_id, doc_kind, doc_label, display_title, note, updated_at "
            "FROM source_document_meta"
        ).fetchall():
            meta_by_doc[int(r["source_document_id"])] = dict(r)
        for r in con.execute(
            "SELECT source_document_id, tag FROM source_document_tags "
            "ORDER BY is_auto DESC, tag ASC"
        ).fetchall():
            did = int(r["source_document_id"])
            tags_by_doc.setdefault(did, []).append(str(r["tag"]))

    # Latest import_batch per source_document_id
    batch_by_doc: Dict[int, Dict[str, Any]] = {}
    for r in con.execute(
        """
        SELECT ib.id, ib.source_document_id, ib.bank_account_id,
               ba.account_code, ba.institution, ba.last4, ba.kind AS bank_kind,
               ib.period_start, ib.period_end, ib.opening_cents, ib.closing_cents,
               ib.variance_cents, ib.reconciled_tie_out, ib.row_count
        FROM import_batches ib
        JOIN bank_accounts ba ON ba.id = ib.bank_account_id
        ORDER BY ib.id ASC
        """
    ).fetchall():
        batch_by_doc[int(r["source_document_id"])] = dict(r)

    receipt_by_doc: Dict[int, Dict[str, Any]] = {}
    if has_receipt_attachments_table(con):
        for r in con.execute(
            """
            SELECT id, source_document_id, bank_txn_id, entry_id, receipt_date,
                   amount_cents, vendor_hint, note
            FROM receipt_attachments
            ORDER BY id ASC
            """
        ).fetchall():
            receipt_by_doc[int(r["source_document_id"])] = dict(r)

    records: List[Dict[str, Any]] = []
    for sd in sd_rows:
        did = int(sd["id"])
        rec = _build_document_record(
            sd,
            meta_by_doc.get(did),
            tags_by_doc.get(did) if did in meta_by_doc or did in tags_by_doc else None,
            batch_by_doc.get(did),
            receipt_by_doc.get(did),
        )
        records.append(rec)
    return records


def list_workspace_documents(
    slug: str,
    *,
    q: Optional[str] = None,
    tag: Optional[str] = None,
    data_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    List and search all uploaded source documents in a workspace (strictly read-only).
    Supports case-insensitive substring search `q` across title, filename, tags,
    account, period, and SHA-256, plus exact tag filter `tag`.
    """
    con = open_workspace_ledger_ro(slug, data_dir=data_dir)
    try:
        all_docs = _fetch_all_documents_on_con(con)
    finally:
        con.close()

    # Compute tag counts across ALL documents so filter pills stay complete
    tag_counts: Dict[str, int] = {}
    for d in all_docs:
        for t in d["tags"]:
            tag_counts[t] = tag_counts.get(t, 0) + 1

    available_tags = [
        {
            "tag": t,
            "label": TAG_DISPLAY_LABELS.get(t, t.replace("-", " ").title()),
            "count": cnt,
        }
        for t, cnt in sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    clean_q = str(q or "").strip().lower()
    clean_tag = ""
    if tag is not None and str(tag).strip():
        clean_tag = normalize_doc_tag(str(tag))

    filtered: List[Dict[str, Any]] = []
    for d in all_docs:
        if clean_tag and clean_tag not in d["tags"]:
            continue
        if clean_q:
            acct = d.get("linked_account") or {}
            haystack = " ".join(
                [
                    d["display_title"],
                    d["filename"],
                    d["doc_kind"],
                    d["doc_label"],
                    " ".join(d["tags"]),
                    str(acct.get("label") or ""),
                    str(acct.get("institution") or ""),
                    str(acct.get("last4") or ""),
                    d["period_start"],
                    d["period_end"],
                    d["tie_out_label"],
                    d["sha256"],
                    d["note"],
                ]
            ).lower()
            if clean_q not in haystack:
                continue
        filtered.append(d)

    return {
        "slug": slug,
        "documents": filtered,
        "total_count": len(all_docs),
        "filtered_count": len(filtered),
        "available_tags": available_tags,
    }


def update_document_tags(
    slug: str,
    document_id: int,
    *,
    add: Optional[Iterable[str]] = None,
    remove: Optional[Iterable[str]] = None,
    replace: Optional[Iterable[str]] = None,
    data_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Add, remove, or replace tags on an uploaded `source_documents` record.
    Materializes inferred auto-metadata first for legacy rows so edits are durable.
    """
    doc_id = strict_int(document_id, "document_id")
    add_norm = [normalize_doc_tag(t) for t in (add or []) if str(t or "").strip()]
    rem_norm = [normalize_doc_tag(t) for t in (remove or []) if str(t or "").strip()]
    rep_norm = (
        [normalize_doc_tag(t) for t in replace if str(t or "").strip()]
        if replace is not None
        else None
    )

    now = _utc_now_iso()
    con = open_workspace_ledger(slug, data_dir=data_dir)
    in_tx = False
    try:
        con.execute("BEGIN IMMEDIATE")
        in_tx = True
        ensure_smb_schema(con)

        sd_row = con.execute(
            "SELECT id, sha256, filename, mime_type, byte_size, rel_path, uploaded_at "
            "FROM source_documents WHERE id = ?",
            (doc_id,),
        ).fetchone()
        if sd_row is None:
            raise ValueError(f"Document #{doc_id} not found in workspace '{slug}'.")

        # Materialize inferred metadata & tags if this is a legacy document
        existing_meta = con.execute(
            "SELECT source_document_id FROM source_document_meta WHERE source_document_id = ?",
            (doc_id,),
        ).fetchone()
        if existing_meta is None:
            b_row = con.execute(
                """
                SELECT ib.id, ib.source_document_id, ib.bank_account_id,
                       ba.account_code, ba.institution, ba.last4, ba.kind AS bank_kind,
                       ib.period_start, ib.period_end, ib.opening_cents, ib.closing_cents,
                       ib.variance_cents, ib.reconciled_tie_out, ib.row_count
                FROM import_batches ib
                JOIN bank_accounts ba ON ba.id = ib.bank_account_id
                WHERE ib.source_document_id = ?
                ORDER BY ib.id DESC LIMIT 1
                """,
                (doc_id,),
            ).fetchone()
            r_row = con.execute(
                """
                SELECT id, source_document_id, bank_txn_id, entry_id, receipt_date,
                       amount_cents, vendor_hint, note
                FROM receipt_attachments
                WHERE source_document_id = ?
                ORDER BY id DESC LIMIT 1
                """,
                (doc_id,),
            ).fetchone()
            dkind, dlabel, dtitle, dtags = _infer_legacy_doc_info(
                str(sd_row["filename"] or ""),
                dict(b_row) if b_row is not None else None,
                dict(r_row) if r_row is not None else None,
            )
            record_document_meta_on_con(
                con,
                doc_id,
                doc_kind=dkind,
                doc_label=dlabel,
                display_title=dtitle,
                auto_tags=dtags,
                now=now,
            )

        if rep_norm is not None:
            con.execute(
                "DELETE FROM source_document_tags WHERE source_document_id = ?",
                (doc_id,),
            )
            for t in dict.fromkeys(rep_norm):
                con.execute(
                    "INSERT OR IGNORE INTO source_document_tags(source_document_id, tag, is_auto, created_at) "
                    "VALUES (?, ?, 0, ?)",
                    (doc_id, t, now),
                )
        else:
            for t in rem_norm:
                con.execute(
                    "DELETE FROM source_document_tags WHERE source_document_id = ? AND tag = ?",
                    (doc_id, t),
                )
            for t in add_norm:
                con.execute(
                    "INSERT OR IGNORE INTO source_document_tags(source_document_id, tag, is_auto, created_at) "
                    "VALUES (?, ?, 0, ?)",
                    (doc_id, t, now),
                )

        con.execute(
            "UPDATE source_document_meta SET updated_at = ? WHERE source_document_id = ?",
            (now, doc_id),
        )
        con.execute("COMMIT")
        in_tx = False
    except Exception:
        _safe_rollback(con, in_tx)
        raise
    finally:
        con.close()

    # Read back the updated document record cleanly
    listed = list_workspace_documents(slug, data_dir=data_dir)
    updated_doc = next((d for d in listed["documents"] if d["id"] == doc_id), None)
    return {
        "slug": slug,
        "document_id": doc_id,
        "tags": updated_doc["tags"] if updated_doc else [],
        "document": updated_doc,
        "available_tags": listed["available_tags"],
    }


def load_workspace_document_file(
    slug: str,
    document_id: int,
    *,
    data_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Safely load a stored workspace document's bytes with strict path confinement."""
    doc_id = strict_int(document_id, "document_id")
    paths = resolve_workspace_paths(slug, data_dir=data_dir)
    con = open_workspace_ledger_ro(paths.slug, data_dir=data_dir)
    try:
        if not has_smb_schema(con):
            raise FileNotFoundError(f"Document #{doc_id} not found.")
        row = con.execute(
            "SELECT id, filename, mime_type, rel_path, sha256 FROM source_documents WHERE id = ?",
            (doc_id,),
        ).fetchone()
    finally:
        con.close()

    if row is None:
        raise FileNotFoundError(f"Document #{doc_id} not found.")

    docs_root = paths.documents_dir.resolve()
    file_path = (docs_root / str(row["rel_path"])).resolve()
    try:
        file_path.relative_to(docs_root)
    except ValueError as exc:
        raise ValueError("Document path escaped workspace documents directory") from exc
    if not file_path.is_file():
        raise FileNotFoundError(f"Document file missing on disk for document #{doc_id}.")

    mime_type = str(row["mime_type"] or "application/octet-stream").strip().lower()
    if mime_type not in ("application/pdf", "text/csv", "image/png", "image/jpeg"):
        mime_type = "application/octet-stream"
    return {
        "id": int(row["id"]),
        "filename": str(row["filename"] or f"document_{doc_id}"),
        "mime_type": mime_type,
        "sha256": str(row["sha256"] or ""),
        "content": file_path.read_bytes(),
    }
