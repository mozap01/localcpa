from __future__ import annotations

import contextlib
import http.client
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from local_cpa.doc_vault import (  # noqa: E402
    classify_supporting_doc,
    file_supporting_document,
    list_workspace_documents,
    normalize_doc_tag,
    update_document_tags,
)
from local_cpa.receipts import attach_receipt  # noqa: E402
from local_cpa.smb_intake import import_bank_csv  # noqa: E402
from local_cpa.web import create_server  # noqa: E402
from local_cpa.workspaces import (  # noqa: E402
    add_bank_account,
    create_workspace,
    open_workspace_ledger,
    resolve_workspace_paths,
    store_source_document,
    validate_workspace_slug,
)


class _FakePdfPage:
    def __init__(self, text: str = "", tables: Optional[List[List[List[str]]]] = None):
        self._text = text
        self._tables = tables or []

    def extract_text(self) -> str:
        return self._text

    def extract_tables(self) -> List[List[List[str]]]:
        return self._tables


class _FakePdfDoc:
    def __init__(self, pages: List[_FakePdfPage]):
        self.pages = pages

    def __enter__(self) -> "_FakePdfDoc":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


class _FakePdfPlumber:
    def __init__(self, pages: List[_FakePdfPage]):
        self._pages = pages

    def open(self, fp: Any) -> _FakePdfDoc:
        return _FakePdfDoc(self._pages)


@contextlib.contextmanager
def _mock_pdfplumber(pages: List[_FakePdfPage]):
    with patch("local_cpa.pdf_intake._require_pdfplumber", return_value=_FakePdfPlumber(pages)):
        yield


def _http_req(
    host: str,
    port: int,
    method: str,
    path: str,
    *,
    token: Optional[str] = None,
    body: Optional[bytes] = None,
    json_body: Optional[Dict[str, Any]] = None,
    content_type: Optional[str] = None,
) -> Tuple[int, Dict[str, str], bytes]:
    headers: Dict[str, str] = {}
    if token:
        headers["X-LocalCPA-Token"] = token
    payload = body
    if json_body is not None:
        payload = json.dumps(json_body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif content_type:
        headers["Content-Type"] = content_type
    if payload is not None:
        headers["Content-Length"] = str(len(payload))
    conn = http.client.HTTPConnection(host, port, timeout=10)
    try:
        conn.request(method, path, body=payload, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        hdrs = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, hdrs, raw
    finally:
        conn.close()


class TestDocumentsVault(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name) / "data"
        create_workspace(
            "vault-client",
            display_name="Vault Test LLC",
            tax_year=2026,
            data_dir=self.data_dir,
        )
        self.chk = add_bank_account(
            "vault-client",
            account_code="1010",
            account_name="Apple FCU Checking",
            institution="Apple FCU",
            last4="0481",
            kind="checking",
            sign_convention="positive_inflow",
            data_dir=self.data_dir,
        )
        self.cc = add_bank_account(
            "vault-client",
            account_code="2110",
            account_name="Chase Ink Card",
            institution="Chase",
            last4="8951",
            kind="credit_card",
            sign_convention="positive_outflow",
            data_dir=self.data_dir,
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_schema_preserves_append_only_source_documents_and_no_documents_table(self) -> None:
        file_supporting_document(
            "vault-client",
            b"%PDF-1.7\n%insurance",
            filename="GetDocument.pdf",
            mime_type="application/pdf",
            detected_label="Insurance Policy / Renewal",
            extracted_text="USAA Automobile Policy Renewal 2026 Policy Number AUTO-1234",
            data_dir=self.data_dir,
        )
        con = open_workspace_ledger("vault-client", data_dir=self.data_dir)
        try:
            tables = {
                r[0]
                for r in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            self.assertNotIn("documents", tables)
            self.assertIn("source_document_meta", tables)
            self.assertIn("source_document_tags", tables)

            with self.assertRaises(sqlite3.IntegrityError):
                con.execute("UPDATE source_documents SET filename = 'tampered.pdf' WHERE id = 1")
            with self.assertRaises(sqlite3.IntegrityError):
                con.execute("DELETE FROM source_documents WHERE id = 1")
        finally:
            con.close()

    def test_auto_tags_display_titles_and_search_across_statements_receipts_and_supporting(self) -> None:
        # 1. Checking CSV statement with generic filename -> clean display_title + bank-statement tag
        chk_csv = (
            "Date,Description,Amount\n"
            "2026-12-05,CLIENT PAYMENT,1500.00\n"
            "2026-12-12,WAWA 8662,-45.00\n"
        ).encode("utf-8")
        import_bank_csv(
            "vault-client",
            self.chk["id"],
            chk_csv,
            filename="GetDocument.pdf",
            opening_balance_cents=100000,
            closing_balance_cents=245500,
            data_dir=self.data_dir,
        )

        # 2. Credit card CSV statement -> credit-card tag
        cc_csv = (
            "Date,Description,Amount\n"
            "2026-12-10,MCDONALD'S F1638,14.50\n"
        ).encode("utf-8")
        import_bank_csv(
            "vault-client",
            self.cc["id"],
            cc_csv,
            filename="20261212-statements-8951-.csv",
            data_dir=self.data_dir,
        )

        # 3. Receipt attachment -> receipt tag
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        attach_receipt(
            "vault-client",
            file_bytes=png_bytes,
            filename="IMG_0012.png",
            receipt_date="2026-12-14",
            amount_cents=4500,
            vendor_hint="Home Depot",
            data_dir=self.data_dir,
        )

        # 4. Supporting insurance doc with generic filename -> display_title + raw filename preserved
        filed = file_supporting_document(
            "vault-client",
            b"%PDF-1.7\n%auto-policy",
            filename="document-pdf.pdf",
            mime_type="application/pdf",
            detected_label="Insurance Policy / Renewal",
            extracted_text="USAA Auto and Property Insurance Policy Renewal 2026",
            data_dir=self.data_dir,
        )
        self.assertTrue(filed["filed_as_supporting"])
        self.assertEqual(filed["doc_kind"], "insurance")
        self.assertEqual(set(filed["tags"]), {"supporting-doc", "insurance"})
        self.assertEqual(filed["filename"], "document-pdf.pdf")
        self.assertIn("USAA", filed["display_title"])
        self.assertIn("Insurance Policy / Renewal", filed["display_title"])
        self.assertIn("2026", filed["display_title"])

        # Verify 0600 permissions on stored file (POSIX)
        paths = resolve_workspace_paths("vault-client", data_dir=self.data_dir)
        stored_files = list(paths.documents_dir.rglob("*document-pdf.pdf"))
        self.assertEqual(len(stored_files), 1)
        if os.name == "posix":
            self.assertEqual(stored_files[0].stat().st_mode & 0o777, 0o600)

        # List all
        listed = list_workspace_documents("vault-client", data_dir=self.data_dir)
        self.assertEqual(listed["total_count"], 4)
        self.assertEqual(listed["filtered_count"], 4)
        by_fname = {d["filename"]: d for d in listed["documents"]}

        chk_doc = by_fname["GetDocument.pdf"]
        self.assertEqual(chk_doc["doc_kind"], "bank_statement")
        self.assertEqual(chk_doc["tags"], ["bank-statement"])
        self.assertEqual(chk_doc["tie_out_status"], "tied")
        self.assertEqual(chk_doc["row_count"], 2)
        self.assertIn("Apple FCU — Checking Statement", chk_doc["display_title"])
        self.assertIn("0481", chk_doc["display_title"])
        self.assertEqual(len(chk_doc["sha256_prefix"]), 12)

        cc_doc = by_fname["20261212-statements-8951-.csv"]
        self.assertEqual(cc_doc["doc_kind"], "credit_card")
        self.assertEqual(cc_doc["tags"], ["credit-card"])
        self.assertEqual(cc_doc["tie_out_status"], "preview")
        self.assertIn("Chase — Credit Card Statement", cc_doc["display_title"])

        rcpt_doc = by_fname["IMG_0012.png"]
        self.assertEqual(rcpt_doc["doc_kind"], "receipt")
        self.assertEqual(rcpt_doc["tags"], ["receipt"])
        self.assertIn("Home Depot", rcpt_doc["display_title"])

        # Search by display_title / institution / raw filename / tag
        q_usaa = list_workspace_documents("vault-client", q="USAA", data_dir=self.data_dir)
        self.assertEqual(q_usaa["filtered_count"], 1)
        self.assertEqual(q_usaa["documents"][0]["doc_kind"], "insurance")

        q_raw = list_workspace_documents("vault-client", q="GetDocument.pdf", data_dir=self.data_dir)
        self.assertEqual(q_raw["filtered_count"], 1)
        self.assertEqual(q_raw["documents"][0]["doc_kind"], "bank_statement")

        # Filter by tag (available_tags keeps full workspace counts)
        t_cc = list_workspace_documents("vault-client", tag="credit-card", data_dir=self.data_dir)
        self.assertEqual(t_cc["total_count"], 4)
        self.assertEqual(t_cc["filtered_count"], 1)
        self.assertTrue(any(t["tag"] == "insurance" for t in t_cc["available_tags"]))

    def test_user_tag_edits_and_legacy_document_materialization(self) -> None:
        # Insert a legacy source_document with NO source_document_meta row
        legacy = store_source_document(
            "vault-client",
            b"legacy-doc-bytes",
            "old_lease_2025.pdf",
            mime_type="application/pdf",
            data_dir=self.data_dir,
        )
        listed = list_workspace_documents("vault-client", data_dir=self.data_dir)
        self.assertEqual(listed["total_count"], 1)
        self.assertEqual(listed["documents"][0]["tags"], ["supporting-doc"])
        self.assertIn("old lease 2025", listed["documents"][0]["display_title"].lower())

        # Add custom tags + remove auto tag -> persists cleanly
        upd = update_document_tags(
            "vault-client",
            legacy["id"],
            add=["Office Lease", "TY 2025"],
            remove=["supporting-doc"],
            data_dir=self.data_dir,
        )
        self.assertEqual(upd["tags"], ["office-lease", "ty-2025"])
        self.assertNotIn("supporting-doc", upd["tags"])

        # Re-read confirms removed auto-tag stays removed
        listed2 = list_workspace_documents("vault-client", tag="office-lease", data_dir=self.data_dir)
        self.assertEqual(listed2["filtered_count"], 1)
        self.assertEqual(listed2["documents"][0]["tags"], ["office-lease", "ty-2025"])

        with self.assertRaises(ValueError):
            normalize_doc_tag("   !!!   ")

    def test_http_endpoints_save_supporting_backward_compat_tags_and_download(self) -> None:
        srv = create_server(
            host="127.0.0.1",
            port=0,
            ledger_path=Path(self.tmp.name) / "legacy.sqlite",
            rag_path=Path(self.tmp.name) / "rag.sqlite",
            data_dir=self.data_dir,
        )
        host, port = srv.server_address
        token = srv.session_token
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            ins_page = _FakePdfPage(
                text=(
                    "USAA Auto and Property Insurance\n"
                    "Automobile Policy Renewal\n"
                    "Policy Number: AUTO-7741\n"
                    "Deductible: $500.00\n"
                    "Effective 01/01/2026\n"
                )
            )
            cd_page = _FakePdfPage(
                text=(
                    "Apple Federal Credit Union\n"
                    "Certificate Maturity Notice\n"
                    "Maturity Date: 12/26/2026\n"
                    "Maturity Balance: $10,500.00\n"
                    "Your Certificate will automatically renew.\n"
                )
            )
            w2_page = _FakePdfPage(
                text=(
                    "Form W-2 Wage and Tax Statement 2026\n"
                    "Employer Identification Number: 12-3456789\n"
                    "Wages, tips, other compensation: $95,000.00\n"
                )
            )

            # 1. Backward compatibility: WITHOUT save_supporting, non-statement PDF still returns 400
            with _mock_pdfplumber([ins_page]):
                st, _, raw = _http_req(
                    host,
                    port,
                    "POST",
                    f"/api/smb/import-pdf?slug=vault-client&bank_account_id={self.chk['id']}&filename=GetDocument.pdf",
                    token=token,
                    body=b"%PDF-1.7\n%ins-no-save",
                    content_type="application/pdf",
                )
            self.assertEqual(st, 400, raw.decode("utf-8", errors="replace"))
            self.assertIn("Insurance Policy", raw.decode("utf-8"))

            # 2. WITH save_supporting=1, Insurance Policy PDF returns 200 and files into Documents Vault!
            with _mock_pdfplumber([ins_page]):
                st, _, raw = _http_req(
                    host,
                    port,
                    "POST",
                    "/api/smb/import-pdf?slug=vault-client&bank_account_id=auto&auto_route=1&save_supporting=1&filename=GetDocument.pdf",
                    token=token,
                    body=b"%PDF-1.7\n%ins-saved",
                    content_type="application/pdf",
                )
            self.assertEqual(st, 200, raw.decode("utf-8", errors="replace"))
            ins_res = json.loads(raw.decode("utf-8"))
            self.assertTrue(ins_res["filed_as_supporting"])
            self.assertEqual(ins_res["doc_kind"], "insurance")
            self.assertEqual(set(ins_res["tags"]), {"supporting-doc", "insurance"})
            self.assertIn("Filed in Documents", ins_res["message"])
            self.assertIn("USAA", ins_res["display_title"])
            self.assertEqual(ins_res["filename"], "GetDocument.pdf")
            ins_doc_id = ins_res["document_id"]

            # 3. CD Maturity Notice + Tax Form W-2 with save_supporting=1
            with _mock_pdfplumber([cd_page]):
                st, _, raw = _http_req(
                    host,
                    port,
                    "POST",
                    "/api/smb/import-pdf?slug=vault-client&bank_account_id=auto&auto_route=1&save_supporting=1&filename=document-pdf.pdf",
                    token=token,
                    body=b"%PDF-1.7\n%cd-saved",
                    content_type="application/pdf",
                )
            self.assertEqual(st, 200)
            cd_res = json.loads(raw.decode("utf-8"))
            self.assertEqual(cd_res["doc_kind"], "cd_notice")
            self.assertEqual(set(cd_res["tags"]), {"supporting-doc", "cd-notice"})
            self.assertIn("Apple FCU", cd_res["display_title"])
            self.assertIn("CD Maturity Notice", cd_res["display_title"])

            with _mock_pdfplumber([w2_page]):
                st, _, raw = _http_req(
                    host,
                    port,
                    "POST",
                    "/api/smb/import-pdf?slug=vault-client&bank_account_id=auto&auto_route=1&save_supporting=1&filename=w2_scan.pdf",
                    token=token,
                    body=b"%PDF-1.7\n%w2-saved",
                    content_type="application/pdf",
                )
            self.assertEqual(st, 200)
            w2_res = json.loads(raw.decode("utf-8"))
            self.assertEqual(w2_res["doc_kind"], "tax_form")
            self.assertEqual(set(w2_res["tags"]), {"supporting-doc", "tax-form"})

            # 4. Brokerage Balance Snapshot CSV: 400 without save_supporting, 200 with save_supporting=1
            bal_csv = (
                '"Balances for account XXXX-1234 as of 12/31/2026"\n\n'
                'Account Value,"$50,000.00"\n'
                'Cash,"$5,000.00"\n'
            ).encode("utf-8")
            st, _, raw = _http_req(
                host,
                port,
                "POST",
                "/api/smb/import-csv?slug=vault-client&bank_account_id=auto&auto_route=1&filename=Balances_20261231.CSV",
                token=token,
                body=bal_csv,
                content_type="text/csv",
            )
            self.assertEqual(st, 400)

            st, _, raw = _http_req(
                host,
                port,
                "POST",
                "/api/smb/import-csv?slug=vault-client&bank_account_id=auto&auto_route=1&save_supporting=1&filename=Balances_20261231.CSV",
                token=token,
                body=bal_csv,
                content_type="text/csv",
            )
            self.assertEqual(st, 200, raw.decode("utf-8", errors="replace"))
            csv_res = json.loads(raw.decode("utf-8"))
            self.assertTrue(csv_res["filed_as_supporting"])
            self.assertEqual(csv_res["doc_kind"], "brokerage")
            self.assertEqual(set(csv_res["tags"]), {"supporting-doc", "brokerage"})

            # 5. GET /api/smb/documents search & tag filter
            st, _, raw = _http_req(
                host,
                port,
                "GET",
                "/api/smb/documents?slug=vault-client",
                token=token,
            )
            self.assertEqual(st, 200)
            docs_all = json.loads(raw.decode("utf-8"))
            self.assertEqual(docs_all["total_count"], 4)

            st, _, raw = _http_req(
                host,
                port,
                "GET",
                "/api/smb/documents?slug=vault-client&tag=brokerage",
                token=token,
            )
            self.assertEqual(st, 200)
            docs_brok = json.loads(raw.decode("utf-8"))
            self.assertEqual(docs_brok["filtered_count"], 1)
            self.assertEqual(docs_brok["documents"][0]["filename"], "Balances_20261231.CSV")

            # 6. POST /api/smb/documents/tags add & remove
            st, _, raw = _http_req(
                host,
                port,
                "POST",
                "/api/smb/documents/tags",
                token=token,
                json_body={
                    "slug": "vault-client",
                    "document_id": ins_doc_id,
                    "add": ["2026-auto", "Vehicle Coverage"],
                    "remove": ["supporting-doc"],
                },
            )
            self.assertEqual(st, 200, raw.decode("utf-8", errors="replace"))
            tag_res = json.loads(raw.decode("utf-8"))
            self.assertIn("2026-auto", tag_res["tags"])
            self.assertIn("vehicle-coverage", tag_res["tags"])
            self.assertNotIn("supporting-doc", tag_res["tags"])

            # 7. GET /api/smb/documents/file download with sandbox CSP + 404 on unknown id
            st, hdrs, dl_bytes = _http_req(
                host,
                port,
                "GET",
                f"/api/smb/documents/file?slug=vault-client&document_id={ins_doc_id}",
                token=token,
            )
            self.assertEqual(st, 200)
            self.assertEqual(dl_bytes, b"%PDF-1.7\n%ins-saved")
            self.assertIn("sandbox", hdrs.get("content-security-policy", ""))
            self.assertEqual(hdrs.get("x-frame-options"), "DENY")
            self.assertTrue(hdrs.get("content-disposition", "").startswith("attachment;"))

            st404, _, _ = _http_req(
                host,
                port,
                "GET",
                "/api/smb/documents/file?slug=vault-client&document_id=99999",
                token=token,
            )
            self.assertEqual(st404, 404)
        finally:
            srv.shutdown()
            srv.server_close()
            th.join(timeout=2)

    def test_documents_vault_ui_markers_strict_csp_and_js_syntax(self) -> None:
        static_dir = SRC / "local_cpa" / "static"
        html = (static_dir / "index.html").read_text(encoding="utf-8")
        js = (static_dir / "app.js").read_text(encoding="utf-8")
        css = (static_dir / "styles.css").read_text(encoding="utf-8")

        self.assertIn('id="ag-tab-documents"', html)
        self.assertIn('id="classic-documents-vault"', html)
        self.assertIn("/api/smb/documents", js)
        self.assertIn("/api/smb/documents/tags", js)
        self.assertIn("save_supporting", js)
        self.assertIn(".doc-vault-shell", css)

        self.assertIsNone(re.search(r"\son[a-z]+\s*=", html, re.IGNORECASE))
        self.assertIsNone(re.search(r"\sstyle\s*=", html, re.IGNORECASE))
        self.assertIsNone(re.search(r"\son[a-z]+\s*=", js, re.IGNORECASE))

        node = shutil.which("node")
        if node:
            proc = subprocess.run([node, "--check", str(static_dir / "app.js")], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_classification_word_boundaries_and_tax_form_label_preservation(self) -> None:
        # "ira" substring must NOT match Kira or Pirate
        kira = classify_supporting_doc("", filename="Kira_Smith_W9.pdf")
        self.assertEqual(kira["doc_kind"], "tax_form")
        self.assertNotIn("retirement", kira["tags"])

        pirate = classify_supporting_doc("", filename="Pirate_Ship_Label.pdf")
        self.assertEqual(pirate["doc_kind"], "supporting_doc")
        self.assertNotIn("retirement", pirate["tags"])

        # True retirement terms still match cleanly
        for name in ("Fidelity_IRA_2026.pdf", "401(k)_Summary.pdf", "Roth_Statement.pdf", "Pension_Notice.pdf"):
            ret = classify_supporting_doc("", filename=name)
            self.assertEqual(ret["doc_kind"], "retirement", f"Expected retirement for {name}")

        # Specific tax form labels are preserved instead of stripped to generic "Tax Form"
        nec = classify_supporting_doc("Tax Form (1099-NEC)", filename="contractor_1099.pdf")
        self.assertEqual(nec["doc_kind"], "tax_form")
        self.assertEqual(nec["doc_label"], "Tax Form (1099-NEC)")
        self.assertIn("Tax Form (1099-NEC)", nec["display_title"])

        w2 = classify_supporting_doc("Tax Form (W-2)", filename="w2_2026.pdf")
        self.assertEqual(w2["doc_label"], "Tax Form (W-2)")

    def test_workspaces_reserved_slugs_0700_shard_and_filename_sanitization(self) -> None:
        for bad_slug in ("com1", "com9", "lpt1", "lpt9"):
            with self.assertRaises(ValueError):
                validate_workspace_slug(bad_slug)

        doc = store_source_document(
            "vault-client",
            b"safe-bytes-123",
            "..\\evil/dir/\r\nreport\x00name.pdf",
            mime_type="application/pdf",
            data_dir=self.data_dir,
        )
        self.assertEqual(doc["filename"], "reportname.pdf")
        for ch in ("\x00", "\r", "\n", "/", "\\"):
            self.assertNotIn(ch, doc["filename"])

        if os.name == "posix":
            paths = resolve_workspace_paths("vault-client", data_dir=self.data_dir)
            shard_dir = paths.documents_dir / doc["sha256"][:2]
            self.assertEqual(paths.documents_dir.stat().st_mode & 0o777, 0o700)
            self.assertEqual(shard_dir.stat().st_mode & 0o777, 0o700)

    def test_get_documents_tags_removed_and_csv_auto_routing_hardening(self) -> None:
        srv = create_server(
            host="127.0.0.1",
            port=0,
            ledger_path=Path(self.tmp.name) / "legacy2.sqlite",
            rag_path=Path(self.tmp.name) / "rag2.sqlite",
            data_dir=self.data_dir,
        )
        host, port = srv.server_address
        token = srv.session_token
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            # 1. Duplicate mutating GET /api/smb/documents/tags was removed -> 404
            st_get, _, _ = _http_req(host, port, "GET", "/api/smb/documents/tags?slug=vault-client", token=token)
            self.assertEqual(st_get, 404)

            # 2. "Market Value" + "Cash" balance snapshot CSV detected and filed when save_supporting=1
            mv_csv = (
                "Account,Market Value,Cash\n"
                "Brokerage 1234,45000.00,5000.00\n"
            ).encode("utf-8")
            st_mv, _, raw_mv = _http_req(
                host,
                port,
                "POST",
                "/api/smb/import-csv?slug=vault-client&bank_account_id=auto&auto_route=1&save_supporting=1&filename=Schwab_Positions.csv",
                token=token,
                body=mv_csv,
                content_type="text/csv",
            )
            self.assertEqual(st_mv, 200, raw_mv.decode("utf-8", errors="replace"))
            mv_res = json.loads(raw_mv.decode("utf-8"))
            self.assertTrue(mv_res["filed_as_supporting"])
            self.assertEqual(mv_res["doc_kind"], "brokerage")

            # 3. Credit card CSV whose filename shares last4 ("0481") with existing CHECKING account
            # MUST NOT route to checking; must route to a credit_card account!
            capone_csv = (
                "Transaction Date,Posted Date,Card No.,Description,Category,Debit,Credit\n"
                "2026-12-01,2026-12-02,0481,OFFICE DEPOT,Office Supplies,42.00,\n"
            ).encode("utf-8")
            st_co, _, raw_co = _http_req(
                host,
                port,
                "POST",
                "/api/smb/import-csv?slug=vault-client&bank_account_id=auto&auto_route=1&filename=CapitalOne_0481.csv",
                token=token,
                body=capone_csv,
                content_type="text/csv",
            )
            self.assertEqual(st_co, 200, raw_co.decode("utf-8", errors="replace"))
            co_res = json.loads(raw_co.decode("utf-8"))
            self.assertEqual(co_res["routed_account"]["kind"], "credit_card")
            self.assertNotEqual(co_res["routed_account"]["id"], self.chk["id"])

            # 4. USAA, BofA CC, and Amex CSVs all auto-route as credit_card
            for fname, csv_body in (
                (
                    "USAA_3311.csv",
                    "Date,Description,Original Description,Category,Amount,Status\n"
                    "2026-12-03,DELTA AIR,DELTA AIR LINES,Travel,-320.00,Posted\n",
                ),
                (
                    "BofA_4422.csv",
                    "Posted Date,Reference Number,Payee,Address,Amount\n"
                    "12/04/2026,12345,STAPLES,VA,-55.00\n",
                ),
                (
                    "Amex_Activity_5533.csv",
                    "Date,Description,Amount\n"
                    "12/05/2026,AMAZON WEB SERVICES,89.00\n",
                ),
            ):
                st_cc, _, raw_cc = _http_req(
                    host,
                    port,
                    "POST",
                    f"/api/smb/import-csv?slug=vault-client&bank_account_id=auto&auto_route=1&filename={fname}",
                    token=token,
                    body=csv_body.encode("utf-8"),
                    content_type="text/csv",
                )
                self.assertEqual(st_cc, 200, f"{fname}: {raw_cc.decode('utf-8', errors='replace')}")
                cc_res = json.loads(raw_cc.decode("utf-8"))
                self.assertEqual(cc_res["routed_account"]["kind"], "credit_card", f"Expected credit_card for {fname}")
        finally:
            srv.shutdown()
            srv.server_close()
            th.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
