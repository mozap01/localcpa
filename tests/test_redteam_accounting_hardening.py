"""
Permanent regression tests for Core Accounting & CSV/PDF Red-Team Hardening (P0-1..P0-4, P1-1..P1-7).
"""
from __future__ import annotations

import decimal
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from local_cpa.guardrails import detect_vendor_alias_clusters, merge_vendor_aliases
from local_cpa.ledger import to_cents, trial_balance, verify_chain
from local_cpa.pdf_intake import parse_bank_statement_pdf
from local_cpa.prior_book_audit import audit_prior_bookkeeper
from local_cpa.review import (
    approve_transactions,
    flag_ask_client,
    get_review_queue,
    import_ask_client_answers,
    mark_transfer,
    post_ready_transactions,
    reclass_posted_entry,
    resolve_client_answer,
    reverse_and_reopen_txn,
    upsert_vendor,
)
from local_cpa.smb_intake import import_bank_csv, import_bank_feed_json
from local_cpa.tax_1099 import compute_1099_nec_worksheet
from local_cpa.tax_tables import canonical_template_name
from local_cpa.workspaces import (
    add_bank_account,
    create_workspace,
    open_workspace_ledger_ro,
    resolve_workspace_paths,
)


class TestRedteamAccountingHardening(unittest.TestCase):
    def setUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.td.name)

    def tearDown(self) -> None:
        self.td.cleanup()

    def _setup_checking_workspace(self, slug: str, tax_year: int = 2026) -> dict:
        create_workspace(slug, f"{slug} LLC", template="schedule-c-cash", tax_year=tax_year, data_dir=self.data_dir)
        return add_bank_account(
            slug,
            account_code="1010",
            account_name="Business Checking",
            kind="checking",
            sign_convention="positive_inflow",
            opening_balance_cents=1_000_000,
            opening_date=f"{tax_year}-01-01",
            data_dir=self.data_dir,
        )

    # ------------------------------------------------------------------
    # P0-1: prior_book_audit.py handles get_close_readiness()["blockers"] list cleanly
    # ------------------------------------------------------------------
    def test_p0_1_prior_book_audit_handles_close_readiness_blockers_list(self) -> None:
        slug = "p0-1-audit-blockers"
        chk = self._setup_checking_workspace(slug)
        import_bank_feed_json(
            slug,
            bank_account_id=chk["id"],
            transactions=[
                {"date": "2026-02-01", "description": "MYSTERY VENDOR A", "signed_cents": -150_00},
                {"date": "2026-02-02", "description": "MYSTERY VENDOR B", "signed_cents": -250_00},
                {"date": "2026-02-03", "description": "STAPLES #44", "signed_cents": -50_00},
            ],
            opening_balance_cents=1_000_000,
            closing_balance_cents=955_000,
            period_start="2026-02-01",
            period_end="2026-02-28",
            data_dir=self.data_dir,
        )
        q = get_review_queue(slug, data_dir=self.data_dir)
        by_desc = {t["raw_description"]: t["bank_txn_id"] for g in q["groups"] for t in g["transactions"]}
        approve_transactions(slug, [by_desc["STAPLES #44"]], target_account_code="6180", data_dir=self.data_dir)
        flag_ask_client(
            slug,
            [by_desc["MYSTERY VENDOR B"]],
            question="What was this purchase for?",
            data_dir=self.data_dir,
        )

        # Workspace now has 1 needs_review + 1 ready + 1 ask_client + 1 unreconciled batch -> blockers is a non-empty list
        audit = audit_prior_bookkeeper(
            slug,
            tax_year=2026,
            prior_accounts=[
                {"name": "Checking", "debit_cents": 955_000, "credit_cents": 0},
                {"name": "Office Expense", "debit_cents": 45_000, "credit_cents": 0},
                {"name": "Owner Equity", "debit_cents": 0, "credit_cents": 1_000_000},
            ],
            data_dir=self.data_dir,
        )
        baseline = audit["rebuild_baseline"]
        self.assertEqual(baseline["unposted_open_count"], 3)
        self.assertGreaterEqual(baseline["unreconciled_batches_count"], 1)
        self.assertFalse(baseline["rebuild_fully_reconciled"])
        self.assertEqual(baseline["readiness_verdict"], "EXCEPTIONS_OPEN")

    # ------------------------------------------------------------------
    # P0-2: tax_1099.py never double-counts non-tracked -> tracked reclass
    # ------------------------------------------------------------------
    def test_p0_2_1099_reclass_non_tracked_to_tracked_no_double_counting(self) -> None:
        slug = "p0-2-1099-reclass"
        chk = self._setup_checking_workspace(slug, tax_year=2026)

        v_sub = upsert_vendor(
            slug,
            name="Rivera Framing LLC",
            tax_classification="single_member_llc",
            w9_status="received",
            tin_last4="1234",
            data_dir=self.data_dir,
        )
        v_supply = upsert_vendor(
            slug,
            name="Cascade Lumber Co",
            tax_classification="single_member_llc",
            w9_status="received",
            tin_last4="5678",
            data_dir=self.data_dir,
        )
        v_reclass_out = upsert_vendor(
            slug,
            name="Mistaken Sub LLC",
            tax_classification="single_member_llc",
            w9_status="received",
            tin_last4="9012",
            data_dir=self.data_dir,
        )

        import_bank_feed_json(
            slug,
            bank_account_id=chk["id"],
            transactions=[
                {"date": "2026-03-01", "description": "ACH RIVERA FRAMING", "signed_cents": -1500_00},
                {"date": "2026-03-05", "description": "ACH CASCADE LUMBER", "signed_cents": -2500_00},
                {"date": "2026-03-10", "description": "ACH MISTAKEN SUB", "signed_cents": -2200_00},
            ],
            opening_balance_cents=1_000_000,
            closing_balance_cents=380_000,
            period_start="2026-03-01",
            period_end="2026-03-31",
            data_dir=self.data_dir,
        )
        q = get_review_queue(slug, data_dir=self.data_dir)
        by_desc = {t["raw_description"]: t["bank_txn_id"] for g in q["groups"] for t in g["transactions"]}

        # 1. Rivera originally posted to 5010 COGS (non-1099) WITH vendor_id set
        approve_transactions(
            slug, [by_desc["ACH RIVERA FRAMING"]], target_account_code="5010", vendor_id=v_sub["id"], data_dir=self.data_dir
        )
        # 2. Cascade Lumber posted to 5010 COGS (merchandise, never reclassed) WITH vendor_id set
        approve_transactions(
            slug, [by_desc["ACH CASCADE LUMBER"]], target_account_code="5010", vendor_id=v_supply["id"], data_dir=self.data_dir
        )
        # 3. Mistaken Sub originally posted to 6110 Contract Labor (1099-tracked) WITH vendor_id set
        approve_transactions(
            slug, [by_desc["ACH MISTAKEN SUB"]], target_account_code="6110", vendor_id=v_reclass_out["id"], data_dir=self.data_dir
        )
        posted = post_ready_transactions(slug, data_dir=self.data_dir)

        eid_by_txn = {tid: e["entry_id"] for e in posted["entries"] for tid in e["bank_txn_ids"]}

        # Reclass Rivera 5010 -> 6110 (non-tracked -> tracked): MUST count 1x ($1,500), NOT 2x ($3,000)!
        reclass_posted_entry(
            slug,
            eid_by_txn[by_desc["ACH RIVERA FRAMING"]],
            from_account_code="5010",
            to_account_code="6110",
            amount_cents=1500_00,
            reclass_date="2026-03-31",
            reason="Framing labor belongs in 6110 Contract Labor",
            vendor_id=v_sub["id"],
            data_dir=self.data_dir,
        )
        # Reclass Mistaken Sub 6110 -> 6220 (tracked -> non-tracked): MUST net to $0!
        reclass_posted_entry(
            slug,
            eid_by_txn[by_desc["ACH MISTAKEN SUB"]],
            from_account_code="6110",
            to_account_code="6220",
            amount_cents=2200_00,
            reclass_date="2026-03-31",
            reason="Supplies purchase, not contract labor",
            vendor_id=v_reclass_out["id"],
            data_dir=self.data_dir,
        )

        ws = compute_1099_nec_worksheet(slug, tax_year=2026, data_dir=self.data_dir)
        by_vid = {v["vendor_id"]: v for v in ws["vendors"]}

        # Rivera Framing: exactly $1,500.00 (1x), NOT $3,000.00 (2x) and below $2,000 TY2026 threshold
        self.assertEqual(by_vid[v_sub["id"]]["reportable_rail_cents"], 1500_00)
        self.assertFalse(by_vid[v_sub["id"]]["requires_1099_nec"])

        # Mistaken Sub: reclassed out of 6110 -> $0.00 reportable
        self.assertEqual(by_vid[v_reclass_out["id"]]["reportable_rail_cents"], 0)
        self.assertFalse(by_vid[v_reclass_out["id"]]["requires_1099_nec"])

        # Cascade Lumber: pure COGS merchandise (5010, track_1099=0) -> not on 1099-NEC worksheet
        self.assertNotIn(v_supply["id"], by_vid)

    # ------------------------------------------------------------------
    # P0-3: reverse_and_reopen_txn cascades active RECLASS:<entry_id> reversals
    # ------------------------------------------------------------------
    def test_p0_3_reverse_and_reopen_reverses_active_reclasses_to_exact_zero(self) -> None:
        slug = "p0-3-reclass-cascade"
        chk = self._setup_checking_workspace(slug)
        import_bank_feed_json(
            slug,
            bank_account_id=chk["id"],
            transactions=[{"date": "2026-04-05", "description": "STAPLES #202", "signed_cents": -100_00}],
            opening_balance_cents=1_000_000,
            closing_balance_cents=990_000,
            period_start="2026-04-01",
            period_end="2026-04-30",
            data_dir=self.data_dir,
        )
        tid = get_review_queue(slug, data_dir=self.data_dir)["groups"][0]["bank_txn_ids"][0]
        approve_transactions(slug, [tid], target_account_code="6220", data_dir=self.data_dir)
        posted = post_ready_transactions(slug, data_dir=self.data_dir)
        orig_eid = posted["entry_ids"][0]

        # Post two partial reclasses on orig_eid: $60 to 6180, $40 to 6273
        rc1 = reclass_posted_entry(
            slug,
            orig_eid,
            from_account_code="6220",
            to_account_code="6180",
            amount_cents=60_00,
            reclass_date="2026-04-15",
            reason="Partial reclass to office",
            data_dir=self.data_dir,
        )
        rc2 = reclass_posted_entry(
            slug,
            orig_eid,
            from_account_code="6220",
            to_account_code="6273",
            amount_cents=40_00,
            reclass_date="2026-04-16",
            reason="Partial reclass to software",
            data_dir=self.data_dir,
        )

        rev = reverse_and_reopen_txn(
            slug,
            tid,
            reversal_date="2026-04-20",
            reason="Need to recode from scratch",
            data_dir=self.data_dir,
        )
        self.assertEqual(sorted(rev["reversed_reclass_entry_ids"]), sorted([rc1["reclass_entry_id"], rc2["reclass_entry_id"]]))
        self.assertEqual(len(rev["reclass_reversal_entry_ids"]), 2)

        db_path = resolve_workspace_paths(slug, data_dir=self.data_dir).books_db
        self.assertTrue(verify_chain(db_path)["valid"])
        tb_after_rev = trial_balance(db_path)
        self.assertTrue(tb_after_rev["balanced"])
        net_by_acct = {
            a["account_code"]: to_cents(a["debit_balance"]) - to_cents(a["credit_balance"])
            for a in tb_after_rev["accounts"]
        }
        self.assertEqual(net_by_acct.get("1010", 0), 1_000_000, "Account 1010 must return to opening balance after reversal")
        for code in ("6220", "6180", "6273"):
            self.assertEqual(net_by_acct.get(code, 0), 0, f"Account {code} must net to $0.00 after reversal")

        # Re-approve cleanly to 6180 and re-post -> exact $100.00 in 6180, $0 in 6220 & 6273
        approve_transactions(slug, [tid], target_account_code="6180", data_dir=self.data_dir)
        post_ready_transactions(slug, data_dir=self.data_dir)
        self.assertTrue(verify_chain(db_path)["valid"])
        tb_final = trial_balance(db_path)
        final_net = {
            a["account_code"]: to_cents(a["debit_balance"]) - to_cents(a["credit_balance"])
            for a in tb_final["accounts"]
        }
        self.assertEqual(final_net.get("6180", 0), 100_00)
        self.assertEqual(final_net.get("6220", 0), 0)
        self.assertEqual(final_net.get("6273", 0), 0)
        self.assertEqual(final_net.get("1010", 0), 990_000)

    # ------------------------------------------------------------------
    # P0-4: merge_vendor_aliases rolls up posted split-threshold vendors in 1099-NEC & clears clusters
    # ------------------------------------------------------------------
    def test_p0_4_merge_vendor_aliases_rolls_up_posted_vendors_and_clears_clusters(self) -> None:
        slug = "p0-4-merge-posted"
        chk = self._setup_checking_workspace(slug, tax_year=2026)
        v_legacy = upsert_vendor(
            slug,
            name="Apex Subcontracting Group",
            tax_classification="single_member_llc",
            w9_status="missing",
            data_dir=self.data_dir,
        )
        csv_bytes = (
            b"Date,Description,Amount\n"
            b"2026-05-01,APEX SUBCONTRACTOR,-1200.00\n"
            b"2026-05-15,APEX SUB LLC,-1100.00\n"
        )
        import_bank_csv(slug, chk["id"], csv_bytes, filename="may.csv", data_dir=self.data_dir)
        q = get_review_queue(slug, data_dir=self.data_dir)
        by_desc = {t["raw_description"]: t["bank_txn_id"] for g in q["groups"] for t in g["transactions"]}
        # Post #1 unmapped, #2 attached to a differently-named vendor record (`v_legacy`)
        approve_transactions(slug, [by_desc["APEX SUBCONTRACTOR"]], target_account_code="6110", data_dir=self.data_dir)
        approve_transactions(
            slug, [by_desc["APEX SUB LLC"]], target_account_code="6110", vendor_id=v_legacy["id"], data_dir=self.data_dir
        )
        post_ready_transactions(slug, data_dir=self.data_dir)

        merge_res = merge_vendor_aliases(
            slug,
            "APEX SUBCONTRACTOR",
            ["APEX SUB LLC"],
            actor="cpa_test",
            data_dir=self.data_dir,
        )
        self.assertEqual(merge_res["linked_posted_txns"], 2)
        canonical_vid = merge_res["vendor_id"]

        db_path = resolve_workspace_paths(slug, data_dir=self.data_dir).books_db
        self.assertTrue(verify_chain(db_path)["valid"])

        ws = compute_1099_nec_worksheet(slug, tax_year=2026, data_dir=self.data_dir)
        self.assertEqual(ws["summary"]["requires_1099_nec_count"], 1)
        self.assertEqual(ws["reportable_vendors"][0]["vendor_id"], canonical_vid)
        self.assertEqual(ws["reportable_vendors"][0]["reportable_rail_cents"], 2300_00)

        # Cluster detector no longer flags the merged posted vendors
        clusters = detect_vendor_alias_clusters(slug, tax_year=2026, data_dir=self.data_dir)
        self.assertEqual(clusters["splits_1099_count"], 0)

    # ------------------------------------------------------------------
    # P1-1: pdf_intake.py password, corrupt PDF, and updated scanned-PDF errors
    # ------------------------------------------------------------------
    def test_p1_1_pdf_intake_clean_error_messages(self) -> None:
        fake_pdf = b"%PDF-1.7\n%corrupt-or-encrypted-payload\n"

        class PDFPasswordIncorrect(Exception):
            pass

        class PdfminerException(Exception):
            pass

        class _FakePdfPlumber:
            def __init__(self, exc: Exception | None = None, blank: bool = False) -> None:
                self._exc = exc
                self._blank = blank

            def open(self, _buf):
                if self._exc is not None:
                    raise self._exc

                class _BlankPage:
                    def extract_text(self) -> str:
                        return ""

                    def extract_tables(self):
                        return []

                class _Ctx:
                    pages = [_BlankPage()]

                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        return False

                return _Ctx()

        # 1a. Direct PDFPasswordIncorrect
        with mock.patch("local_cpa.pdf_intake._require_pdfplumber", return_value=_FakePdfPlumber(PDFPasswordIncorrect())):
            with self.assertRaisesRegex(ValueError, "password-protected"):
                parse_bank_statement_pdf(fake_pdf)

        # 1b. Wrapped PdfminerException(PDFPasswordIncorrect())
        with mock.patch(
            "local_cpa.pdf_intake._require_pdfplumber",
            return_value=_FakePdfPlumber(PdfminerException(PDFPasswordIncorrect())),
        ):
            with self.assertRaisesRegex(ValueError, "password-protected"):
                parse_bank_statement_pdf(fake_pdf)

        # 2. Corrupt / unreadable PDF
        with mock.patch("local_cpa.pdf_intake._require_pdfplumber", return_value=_FakePdfPlumber(RuntimeError("No /Root object"))):
            with self.assertRaisesRegex(ValueError, "doesn't appear to be a valid bank statement PDF"):
                parse_bank_statement_pdf(fake_pdf)

        # 3. Scanned / image-only PDF: keeps prefix for vision fallback, removes stale v0.4 notice
        with mock.patch("local_cpa.pdf_intake._require_pdfplumber", return_value=_FakePdfPlumber(blank=True)):
            with self.assertRaises(ValueError) as ctx:
                parse_bank_statement_pdf(fake_pdf)
            msg = str(ctx.exception)
            self.assertIn("No extractable digital text found in PDF", msg)
            self.assertIn("Local Vision AI", msg)
            self.assertNotIn("v0.4", msg)

    # ------------------------------------------------------------------
    # P1-2: import_ask_client_answers reads both your_answer and client_answer
    # ------------------------------------------------------------------
    def test_p1_2_import_ask_client_answers_uses_client_answer_when_your_answer_blank(self) -> None:
        slug = "p1-2-ask-client"
        chk = self._setup_checking_workspace(slug)
        import_bank_feed_json(
            slug,
            bank_account_id=chk["id"],
            transactions=[
                {"date": "2026-06-01", "description": "VENDOR ONE", "signed_cents": -100_00},
                {"date": "2026-06-02", "description": "VENDOR TWO", "signed_cents": -200_00},
                {"date": "2026-06-03", "description": "VENDOR THREE", "signed_cents": -300_00},
            ],
            opening_balance_cents=1_000_000,
            closing_balance_cents=940_000,
            period_start="2026-06-01",
            period_end="2026-06-30",
            data_dir=self.data_dir,
        )
        q = get_review_queue(slug, data_dir=self.data_dir)
        by_desc = {t["raw_description"]: t["bank_txn_id"] for g in q["groups"] for t in g["transactions"]}
        t1, t2, t3 = by_desc["VENDOR ONE"], by_desc["VENDOR TWO"], by_desc["VENDOR THREE"]
        flag_ask_client(slug, [t1, t2, t3], question="Business purpose?", data_dir=self.data_dir)

        # Classic Mac \r line endings + both your_answer & client_answer columns
        csv_text = (
            "bank_txn_id,your_answer,client_answer,target_account_code\r"
            f"{t1},,Office printer ink,6180\r"
            f"{t2},Preferred answer,Fallback answer,6220\r"
            f"{t3},   ,Whitespace fallback answer,6180\r"
        )
        res = import_ask_client_answers(slug, csv_text=csv_text, actor="cpa", data_dir=self.data_dir)
        self.assertEqual(res["resolved_count"], 3)

        con = open_workspace_ledger_ro(slug, data_dir=self.data_dir)
        try:
            ans_by_id = {
                int(r["bank_txn_id"]): r["client_answer"]
                for r in con.execute("SELECT bank_txn_id, client_answer FROM txn_review").fetchall()
            }
        finally:
            con.close()
        self.assertEqual(ans_by_id[t1], "Office printer ink")
        self.assertEqual(ans_by_id[t2], "Preferred answer")
        self.assertEqual(ans_by_id[t3], "Whitespace fallback answer")

    # ------------------------------------------------------------------
    # P1-3 & P1-7: CSV line endings, "- $49.50", footer rows, ; / \t delimiters, csv.Error
    # ------------------------------------------------------------------
    def test_p1_3_and_p1_7_csv_hardening(self) -> None:
        slug = "p1-3-csv-hardening"
        chk = self._setup_checking_workspace(slug)

        # 1. Classic Mac \r line endings + "- $49.50" + trailing Total / Subtotal / Ending Balance footers + real "TOTAL WINE"
        mac_csv = (
            "Date,Description,Amount\r"
            "2026-06-01,STAPLES OFFICE,- $49.50\r"
            "2026-06-02,CLIENT DEPOSIT,+ $200.00\r"
            "2026-06-03,TOTAL WINE & MORE,$ -25.50\r"
            ",Subtotal,125.00\r"
            ",Total,125.00\r"
            ",Ending Balance,10125.00\r"
            "Total,,125.00\r"
        ).encode("utf-8")
        res1 = import_bank_csv(
            slug,
            chk["id"],
            mac_csv,
            filename="mac_cr.csv",
            opening_balance_cents=1_000_000,
            closing_balance_cents=1_012_500,
            data_dir=self.data_dir,
        )
        self.assertEqual(res1["rows_inserted"], 3)
        self.assertTrue(res1["reconciled_tie_out"])

        # 2. Semicolon-delimited bank CSV
        semi_csv = (
            "Date;Description;Amount\r\n"
            "2026-07-01;GITHUB INC;- $19.00\r\n"
            "2026-07-02;STRIPE PAYOUT;500.00\r\n"
            ";Ending Balance;10606.00\r\n"
        ).encode("utf-8")
        res2 = import_bank_csv(
            slug,
            chk["id"],
            semi_csv,
            filename="semi.csv",
            opening_balance_cents=1_012_500,
            closing_balance_cents=1_060_600,
            data_dir=self.data_dir,
        )
        self.assertEqual(res2["rows_inserted"], 2)
        self.assertTrue(res2["reconciled_tie_out"])

        # 3. Tab-delimited bank export
        tsv_bytes = (
            "Date\tDescription\tAmount\n"
            "2026-08-01\tAWS CLOUD\t- $35.00\n"
            "\tTotal\t-35.00\n"
        ).encode("utf-8")
        res3 = import_bank_csv(
            slug,
            chk["id"],
            tsv_bytes,
            filename="aug.tsv",
            opening_balance_cents=1_060_600,
            closing_balance_cents=1_057_100,
            data_dir=self.data_dir,
        )
        self.assertEqual(res3["rows_inserted"], 1)
        self.assertTrue(res3["reconciled_tie_out"])

        # 4. Real row with missing date & non-footer description must STILL fail
        bad_missing_date = b"Date,Description,Amount\n,STAPLES OFFICE,-49.50\n"
        with self.assertRaisesRegex(ValueError, "invalid date"):
            import_bank_csv(slug, chk["id"], bad_missing_date, filename="bad_date.csv", data_dir=self.data_dir)

        # 5. Binary/NUL bytes & csv.Error -> plain-English ValueError
        nul_csv = b"Date,Description,Amount\n2026-09-01,BAD\x00ROW,-10.00\n"
        with self.assertRaisesRegex(ValueError, "Could not read this file as a comma-separated CSV"):
            import_bank_csv(slug, chk["id"], nul_csv, filename="nul.csv", data_dir=self.data_dir)
        import csv as _csv

        with mock.patch("local_cpa.csv_formats.csv.reader", side_effect=_csv.Error("unexpected end of data")):
            with self.assertRaisesRegex(ValueError, "Could not read this file as a comma-separated CSV"):
                import_bank_csv(slug, chk["id"], b"Date,Description,Amount\n", filename="broken.csv", data_dir=self.data_dir)

    # ------------------------------------------------------------------
    # P1-4: to_cents() clean ValueError on NaN / Infinity / invalid syntax
    # ------------------------------------------------------------------
    def test_p1_4_to_cents_rejects_nan_infinity_and_garbage_cleanly(self) -> None:
        self.assertEqual(to_cents("$1,234.56"), 123456)
        self.assertEqual(to_cents("-49.50"), -4950)
        self.assertEqual(to_cents(0), 0)

        for bad in ("NaN", "nan", "sNaN", "Infinity", "-Infinity", "inf", float("nan"), float("inf"), "abc", "", None):
            with self.assertRaisesRegex(ValueError, "Invalid dollar amount") as ctx:
                to_cents(bad)
            self.assertNotIsInstance(ctx.exception, decimal.InvalidOperation)

        with self.assertRaises(ValueError):
            to_cents(True)

    # ------------------------------------------------------------------
    # P1-5: canonical_template_name() normalizes human-readable entity names
    # ------------------------------------------------------------------
    def test_p1_5_canonical_template_name_human_aliases(self) -> None:
        cases = {
            "Schedule E": "schedule-e-rental",
            "schedule e": "schedule-e-rental",
            "Schedule E Rental": "schedule-e-rental",
            "schedule_e": "schedule-e-rental",
            "Schedule C": "schedule-c-cash",
            "schedule_c": "schedule-c-cash",
            "Sole Prop": "schedule-c-cash",
            "S Corp": "s-corp-1120s",
            "s_corp": "s-corp-1120s",
            "1120S": "s-corp-1120s",
            "Form 1120-S": "s-corp-1120s",
            "C Corp": "c-corp-1120",
            "Form 1120": "c-corp-1120",
            "Partnership": "partnership-1065",
            "Form 1065": "partnership-1065",
            "unknown-legacy-template": "commercial",
        }
        for raw, expected in cases.items():
            self.assertEqual(canonical_template_name(raw), expected, f"Failed for {raw!r}")

    # ------------------------------------------------------------------
    # P1-6: Reject $0.00 memo rows before status='ready'
    # ------------------------------------------------------------------
    def test_p1_6_reject_zero_dollar_memo_rows_before_ready(self) -> None:
        slug = "p1-6-zero-memo"
        chk = self._setup_checking_workspace(slug)
        import_bank_feed_json(
            slug,
            bank_account_id=chk["id"],
            transactions=[
                {"date": "2026-06-01", "description": "BANK MEMO NOTICE $0", "signed_cents": 0},
                {"date": "2026-06-02", "description": "STAPLES #303", "signed_cents": -50_00},
            ],
            opening_balance_cents=1_000_000,
            closing_balance_cents=995_000,
            period_start="2026-06-01",
            period_end="2026-06-30",
            data_dir=self.data_dir,
        )
        q = get_review_queue(slug, data_dir=self.data_dir)
        by_desc = {t["raw_description"]: t["bank_txn_id"] for g in q["groups"] for t in g["transactions"]}
        zero_tid = by_desc["BANK MEMO NOTICE $0"]
        real_tid = by_desc["STAPLES #303"]

        # 1. approve_transactions rejects $0.00 row cleanly
        with self.assertRaisesRegex(ValueError, r"Exclude \$0\.00 memo rows"):
            approve_transactions(slug, [zero_tid], target_account_code="6180", data_dir=self.data_dir)

        # 2. mark_transfer (unpaired) rejects $0.00 row cleanly
        with self.assertRaisesRegex(ValueError, r"Exclude \$0\.00 memo rows"):
            mark_transfer(slug, zero_tid, data_dir=self.data_dir)

        # 3. resolve_client_answer with target_account_code rejects $0.00 row cleanly
        flag_ask_client(slug, [zero_tid], question="What is this?", data_dir=self.data_dir)
        with self.assertRaisesRegex(ValueError, r"Exclude \$0\.00 memo rows"):
            resolve_client_answer(
                slug, zero_tid, answer="Just a bank memo", target_account_code="6180", data_dir=self.data_dir
            )

        # 4. Approving & posting the real -$50.00 transaction succeeds cleanly without poisoning post_ready_transactions
        approve_transactions(slug, [real_tid], target_account_code="6180", data_dir=self.data_dir)
        posted = post_ready_transactions(slug, data_dir=self.data_dir)
        self.assertEqual(posted["posted_entries"], 1)


if __name__ == "__main__":
    unittest.main()
