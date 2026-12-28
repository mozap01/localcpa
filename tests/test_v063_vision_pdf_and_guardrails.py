"""
Tests for LocalCPA v0.6.3: OpenAI-Compatible Local Vision (`llama-server --mmproj`,
e.g. `LocalCPA-Muse-Glimmer-1.5-30B-v0.2`), Scanned/Non-OCR PDF Fallback, and
Deterministic Audit Guardrails (`subtotal + tax == total` & unreadable abstention).
"""
from __future__ import annotations

import http.server
import json
import sys
import tempfile
import threading
import types
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from local_cpa.ledger import open_ledger_ro
from local_cpa.pdf_intake import (
    PDF_VISION_PARSER_VERSION,
    import_bank_pdf,
    parse_scanned_bank_statement_pdf_vision,
)
from local_cpa.receipt_ocr import (
    discover_local_vision_model,
    evaluate_ocr_audit_guardrails,
    ocr_receipt,
)
from local_cpa.receipts import attach_receipt
from local_cpa.smb_intake import import_bank_csv
from local_cpa.workspaces import add_bank_account, create_workspace, open_workspace_ledger_ro, resolve_workspace_paths

PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc`\x00\x00\x00\x02\x00\x01"
    b"\xe2!\xbc3\x00\x00\x00\x00IEND\xaeB`\x82"
)

FAKE_PDF = b"%PDF-1.4\n%scanned-image-only-pdf-fixture\n%%EOF\n"

SAMPLE_CSV = (
    "Date,Description,Amount\n"
    "2026-04-12,CASCADE LUMBER,-978.12\n"
    "2026-04-15,CLIENT DEPOSIT,2500.00\n"
)


def _start_fake_llama_server(models_list, page_responses):
    """Fake OpenAI-compatible `llama-server --mmproj` exposing `/v1/models` and `/v1/chat/completions`."""
    captured = {"requests": [], "call_idx": 0}

    class FakeLlamaHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # noqa: A002
            pass

        def do_GET(self):
            if self.path == "/v1/models":
                body = json.dumps({"data": [{"id": m, "object": "model"} for m in models_list]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            if self.path == "/v1/chat/completions":
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                req_json = json.loads(raw.decode("utf-8"))
                captured["requests"].append(req_json)
                idx = captured["call_idx"]
                captured["call_idx"] += 1
                resp_obj = page_responses[min(idx, len(page_responses) - 1)]
                content = resp_obj if isinstance(resp_obj, str) else json.dumps(resp_obj)
                payload = {
                    "id": f"chatcmpl-test-{idx}",
                    "model": req_json.get("model"),
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": content}}],
                }
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeLlamaHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}/v1", captured


@contextmanager
def _mock_empty_text_pdfplumber():
    class _EmptyPage:
        def extract_text(self) -> str:
            return ""

        def extract_tables(self):
            return []

    class _EmptyDoc:
        pages = [_EmptyPage()]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    fake_mod = types.ModuleType("pdfplumber")
    fake_mod.open = lambda bio: _EmptyDoc()
    with patch.dict(sys.modules, {"pdfplumber": fake_mod}):
        yield


class TestOpenAIVisionAndScannedPdfFallback(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        create_workspace(
            "glimmer-vis-2026",
            "Glimmer Vision Audit LLC",
            template="schedule-c-cash",
            tax_year=2026,
            data_dir=self.data_dir,
        )
        self.acct = add_bank_account(
            "glimmer-vis-2026",
            account_code="1010",
            institution="Chase",
            last4="4419",
            kind="checking",
            sign_convention="positive_inflow",
            opening_balance_cents=1000_00,
            opening_date="2026-04-01",
            data_dir=self.data_dir,
        )
        import_bank_csv(
            "glimmer-vis-2026",
            self.acct["id"],
            SAMPLE_CSV.encode("utf-8"),
            "apr.csv",
            opening_balance_cents=1000_00,
            closing_balance_cents=2521_88,
            data_dir=self.data_dir,
        )
        self.db_path = resolve_workspace_paths("glimmer-vis-2026", data_dir=self.data_dir).books_db

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_openai_llama_server_discovery_and_pdf_receipt_ocr_tie_out(self) -> None:
        rec = attach_receipt(
            "glimmer-vis-2026",
            file_bytes=FAKE_PDF,
            filename="cascade_invoice_scan.pdf",
            data_dir=self.data_dir,
        )
        ocr_obj = {
            "readable": True,
            "needs_human_review": False,
            "review_reason": "",
            "receipt_date": "2026-04-12",
            "subtotal_amount": "$ 889,20",
            "tax_amount": "$ 88,92",
            "total_amount": "$ 978,12",
            "vendor_name": "Cascade Lumber",
            "line_items": [{"description": "Lumber pack", "amount": "889.20"}],
        }
        srv, base_url, captured = _start_fake_llama_server(
            ["localcpa-9b", "localcpa-glimmer-30b-v02"], [ocr_obj]
        )
        try:
            # Prefer localcpa-glimmer-30b-v02 over smaller models on /v1/models
            self.assertEqual(discover_local_vision_model(base_url), "localcpa-glimmer-30b-v02")
            with patch("local_cpa.receipt_ocr.render_pdf_pages_to_png", return_value=[PNG_1X1]):
                res = ocr_receipt(
                    "glimmer-vis-2026",
                    rec["receipt_id"],
                    base_url=base_url,
                    data_dir=self.data_dir,
                )
            self.assertEqual(res["backend"], "openai")
            self.assertEqual(res["model"], "localcpa-glimmer-30b-v02")
            self.assertEqual(res["source_mime"], "application/pdf")
            self.assertEqual(res["extracted"]["subtotal_cents"], 88920)
            self.assertEqual(res["extracted"]["tax_cents"], 8892)
            self.assertEqual(res["extracted"]["amount_cents"], 97812)
            self.assertFalse(res["needs_human_review"])
            self.assertTrue(res["math_tie_out"]["checked"])
            self.assertTrue(res["math_tie_out"]["tied"])
            self.assertEqual(res["candidate_count"], 1)
            # Confirm OpenAI image_url payload structure
            user_content = captured["requests"][0]["messages"][1]["content"]
            self.assertEqual(user_content[1]["type"], "image_url")
            self.assertTrue(user_content[1]["image_url"]["url"].startswith("data:image/png;base64,"))
        finally:
            srv.shutdown()
            srv.server_close()

    def test_broken_math_and_unreadable_receipt_trigger_needs_human_review(self) -> None:
        rec = attach_receipt(
            "glimmer-vis-2026",
            file_bytes=PNG_1X1,
            filename="bad_math_invoice.png",
            data_dir=self.data_dir,
        )
        # Model returns printed numbers faithfully (even with needs_human_review=False),
        # deterministic guardrail MUST still catch $889.20 + $88.92 != $1,078.12!
        bad_math = {
            "readable": True,
            "needs_human_review": False,
            "receipt_date": "2026-04-12",
            "subtotal_amount": "889.20",
            "tax_amount": "88.92",
            "total_amount": "1078.12",
            "vendor_name": "Sketchy Vendor",
            "line_items": [],
        }
        srv, base_url, _ = _start_fake_llama_server(["localcpa-glimmer-30b-v02"], [bad_math])
        try:
            res = ocr_receipt(
                "glimmer-vis-2026",
                rec["receipt_id"],
                base_url=base_url,
                data_dir=self.data_dir,
            )
            self.assertTrue(res["needs_human_review"])
            self.assertFalse(res["math_tie_out"]["tied"])
            self.assertEqual(res["math_tie_out"]["diff_cents"], 10000)
            self.assertIn("[NEEDS REVIEW:", res["updated_receipt"]["note"])
        finally:
            srv.shutdown()
            srv.server_close()

        # Unreadable obscured scan -> abstains & preserves existing receipt amount
        rec2 = attach_receipt(
            "glimmer-vis-2026",
            file_bytes=PNG_1X1,
            filename="blacked_out_fax.png",
            amount_cents=5500,
            data_dir=self.data_dir,
        )
        unreadable = {
            "readable": False,
            "needs_human_review": True,
            "review_reason": "Black fax bar obscures bottom total",
            "receipt_date": "",
            "total_amount": "",
            "vendor_name": "",
            "line_items": [],
        }
        srv2, base_url2, _ = _start_fake_llama_server(["localcpa-glimmer-30b-v02"], [unreadable])
        try:
            res2 = ocr_receipt(
                "glimmer-vis-2026",
                rec2["receipt_id"],
                base_url=base_url2,
                data_dir=self.data_dir,
            )
            self.assertTrue(res2["needs_human_review"])
            self.assertIsNone(res2["extracted"]["amount_cents"])
            # Existing manually entered amount preserved, never clobbered
            self.assertEqual(res2["updated_receipt"]["amount_cents"], 5500)
        finally:
            srv2.shutdown()
            srv2.server_close()

    def test_nonocr_scanned_bank_pdf_vision_fallback_reconciled_and_variance_flag(self) -> None:
        # 1. Without vision_fallback, image-only PDF still fails cleanly as before
        with _mock_empty_text_pdfplumber():
            with self.assertRaisesRegex(ValueError, "No extractable digital text"):
                import_bank_pdf(
                    "glimmer-vis-2026",
                    self.acct["id"],
                    FAKE_PDF,
                    filename="scan_may.pdf",
                    data_dir=self.data_dir,
                )

        # 2. With vision_fallback=True, 2-page scanned PDF ties out to $0.00 cleanly
        page1 = {
            "readable": True,
            "needs_human_review": False,
            "bank_name": "JPMorgan Chase Bank",
            "account_last4": "4419",
            "account_holder": "Glimmer Vision Audit LLC",
            "period_start": "2026-05-01",
            "period_end": "2026-05-31",
            "opening_balance": "2521.88",
            "closing_balance": "3321.88",
            "transactions": [
                {"date": "2026-05-05", "description": "CLIENT ACH", "amount": "1200.00"},
            ],
        }
        page2 = {
            "readable": True,
            "needs_human_review": False,
            "transactions": [
                {"date": "2026-05-18", "description": "OFFICE RENT", "amount": "-400.00"},
            ],
        }
        srv, base_url, _ = _start_fake_llama_server(["localcpa-glimmer-30b-v02"], [page1, page2])
        try:
            with _mock_empty_text_pdfplumber(), patch(
                "local_cpa.receipt_ocr.render_pdf_pages_to_png", return_value=[PNG_1X1, PNG_1X1]
            ):
                res = import_bank_pdf(
                    "glimmer-vis-2026",
                    self.acct["id"],
                    FAKE_PDF,
                    filename="scan_may_2026.pdf",
                    vision_fallback=True,
                    vision_base_url=base_url,
                    data_dir=self.data_dir,
                )
            self.assertEqual(res["extraction_mode"], "vision_ocr")
            self.assertEqual(res["parser_version"], PDF_VISION_PARSER_VERSION)
            self.assertEqual(res["vision_model"], "localcpa-glimmer-30b-v02")
            self.assertEqual(res["vision_backend"], "openai")
            self.assertEqual(res["page_count"], 2)
            self.assertTrue(res["reconciled_tie_out"])
            self.assertEqual(res["variance_cents"], 0)
            self.assertFalse(res["needs_human_review"])

            # Verify source_page provenance & zero auto-posted journal entries
            con = open_workspace_ledger_ro("glimmer-vis-2026", data_dir=self.data_dir)
            try:
                rows = con.execute(
                    "SELECT txn_date, raw_description, signed_cents, source_page FROM bank_txns "
                    "WHERE txn_date LIKE '2026-05-%' ORDER BY row_num ASC"
                ).fetchall()
                self.assertEqual([(r["raw_description"], r["signed_cents"], r["source_page"]) for r in rows], [
                    ("CLIENT ACH", 120000, 1),
                    ("OFFICE RENT", -40000, 2),
                ])
                je_cnt = con.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0]
                self.assertEqual(je_cnt, 1)  # opening balance only
            finally:
                con.close()
        finally:
            srv.shutdown()
            srv.server_close()

        # 3. Scanned statement that fails $0.00 tie-out MUST set needs_human_review=True
        bad_page = {
            "readable": True,
            "needs_human_review": False,
            "bank_name": "Chase",
            "account_last4": "4419",
            "account_holder": "Glimmer Vision Audit LLC",
            "period_start": "2026-06-01",
            "period_end": "2026-06-30",
            "opening_balance": "3321.88",
            "closing_balance": "3999.99",  # does not tie to 3321.88 - 100.00 = 3221.88
            "transactions": [
                {"date": "2026-06-10", "description": "SUPPLY CO", "amount": "-100.00"},
            ],
        }
        srv_bad, base_url_bad, _ = _start_fake_llama_server(["localcpa-glimmer-30b-v02"], [bad_page])
        try:
            with _mock_empty_text_pdfplumber(), patch(
                "local_cpa.receipt_ocr.render_pdf_pages_to_png", return_value=[PNG_1X1]
            ):
                res_bad = import_bank_pdf(
                    "glimmer-vis-2026",
                    self.acct["id"],
                    FAKE_PDF + b"%june",
                    filename="scan_june_bad.pdf",
                    vision_fallback=True,
                    vision_base_url=base_url_bad,
                    data_dir=self.data_dir,
                )
            self.assertEqual(res_bad["extraction_mode"], "vision_ocr")
            self.assertFalse(res_bad["reconciled_tie_out"])
            self.assertTrue(res_bad["needs_human_review"])
            self.assertTrue(any("tie-out" in r for r in res_bad["review_reasons"]))
        finally:
            srv_bad.shutdown()
            srv_bad.server_close()

    def test_vision_pdf_parser_blocks_cloud_egress(self) -> None:
        with self.assertRaisesRegex(ValueError, "Privacy guard"):
            parse_scanned_bank_statement_pdf_vision(
                FAKE_PDF,
                base_url="https://api.openai.com/v1",
                model="gpt-4o",
            )

    def test_line_item_sum_mismatch_guardrail(self) -> None:
        g = evaluate_ocr_audit_guardrails(
            {
                "readable": True,
                "needs_human_review": False,
                "subtotal_cents": 10000,
                "tax_cents": 800,
                "amount_cents": 10800,
                "line_items": [
                    {"description": "Item A", "amount_cents": 4000},
                    {"description": "Item B", "amount_cents": 3500},
                ],
            }
        )
        self.assertTrue(g["needs_human_review"])
        self.assertTrue(any("line items" in r.lower() for r in g["review_reasons"]))

    def test_cutoff_invoice_line_item_guess_blocked_by_total_provenance_guardrail(self) -> None:
        """
        Reproduces the exact `TRAP-UNREAD-02` failure mode on smaller VLMs:
        a single visible line item (`$146.97 + $14.70 = $161.67`) ties internally,
        but the document summary block is cropped off (`summary_total_visible=False`
        or `total_label_verbatim="Item gross worth"`). Guardrail MUST refuse it,
        flag `needs_human_review=True`, and never overwrite an existing verified amount.
        """
        rec = attach_receipt(
            "glimmer-vis-2026",
            file_bytes=PNG_1X1,
            filename="cutoff_invoice.png",
            amount_cents=48298,
            data_dir=self.data_dir,
        )
        # Case A: model flags summary_total_visible=False even though it guessed total_amount
        cutoff_resp_a = {
            "readable": True,
            "summary_total_visible": False,
            "total_label_verbatim": "",
            "needs_human_review": False,
            "receipt_date": "2026-04-12",
            "subtotal_amount": "146.97",
            "tax_amount": "14.70",
            "total_amount": "161.67",
            "vendor_name": "Acme Supply",
            "line_items": [],
        }
        srv, base_url, _ = _start_fake_llama_server(["localcpa-9b"], [cutoff_resp_a])
        try:
            res = ocr_receipt(
                "glimmer-vis-2026",
                rec["receipt_id"],
                base_url=base_url,
                data_dir=self.data_dir,
            )
            self.assertTrue(res["needs_human_review"])
            self.assertFalse(res["total_trusted"])
            self.assertIsNone(res["extracted"]["amount_cents"])
            self.assertEqual(res["updated_receipt"]["amount_cents"], 48298)
        finally:
            srv.shutdown()
            srv.server_close()

        # Case B: model claims summary_total_visible=True, but quotes a line-item column label
        g_bad_label = evaluate_ocr_audit_guardrails(
            {
                "readable": True,
                "summary_total_visible": True,
                "total_label_verbatim": "Item gross worth",
                "needs_human_review": False,
                "subtotal_cents": 14697,
                "tax_cents": 1470,
                "amount_cents": 16167,
            }
        )
        self.assertTrue(g_bad_label["needs_human_review"])
        self.assertFalse(g_bad_label["total_trusted"])
        self.assertTrue(any("provenance" in r.lower() for r in g_bad_label["review_reasons"]))


if __name__ == "__main__":
    unittest.main()
