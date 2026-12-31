"""
Regression tests for GitHub Issue #3 (ledger write-permission bypass in
`smb_triage_transactions` and ledger-layer enforcement) plus red-teamed
hardening fixes:
  1. MCP-level tests for `smb_triage_transactions` with `allow_ledger_writes=False`
     across `ask_client(post_to_suspense=True)`, `resolve_answer`, and
     `import_client_answers` (asserting 0 JEs, 0 GL accounts, and 0 partial commits).
  2. Ledger-layer `ledger_write_guard(False)` enforcement in `_insert_entry_tx`,
     `_ensure_suspense_account_tx`, `_reclass_posted_entry_tx`, and SQLite's
     C-level authorizer backstop.
  3. Two-step sign-off enforcement on `flag_ask_client(..., post_to_suspense=True)`.
  4. `recommend_tier()` 6 GB VRAM + 32 GB RAM fix (selects Compact 4B instead of
     OOMing Standard 9B with full GPU offload).
  5. TY2027 1099-NEC date-window fix (`tax_year=2027, threshold_tax_year=2026`
     scans 2027 transactions rather than silently scanning 2026).
  6. Core MCP `initialize` protocol version negotiation (`2024-11-05` & `2025-03-26`).
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from local_cpa.agent_mcp import (
    handle_agent_jsonrpc_message,
    handle_smb_agent_tool_call,
)
from local_cpa.ledger import (
    ledger_write_guard,
    open_ledger,
    post_entry,
)
from local_cpa.local_llm_runtime import HardwareProfile, recommend_tier
from local_cpa.mcp_server import handle_jsonrpc_message
from local_cpa.packet import build_year_end_packet
from local_cpa.review import (
    approve_transactions,
    flag_ask_client,
    post_ready_transactions,
    reclass_posted_entry,
    resolve_client_answer,
    upsert_vendor,
)
from local_cpa.schema_smb import set_workspace_policy
from local_cpa.smb_intake import import_bank_csv
from local_cpa.tax_1099 import compute_1099_nec_worksheet
from local_cpa.workspaces import (
    add_bank_account,
    create_workspace,
    open_workspace_ledger_ro,
    resolve_workspace_paths,
)


class TestIssue3WritePermissionGuard(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self.slug = "guard-client"
        create_workspace(
            self.slug,
            "Guard Client LLC",
            template="schedule-c-cash",
            tax_year=2026,
            data_dir=self.data_dir,
        )
        ba = add_bank_account(
            self.slug,
            account_code="1010",
            institution="Chase",
            kind="checking",
            last4="1234",
            data_dir=self.data_dir,
        )
        self.bank_account_id = ba["id"]
        csv_text = (
            "Date,Description,Amount\n"
            "2026-03-01,MYSTERY CHECK 101,-450.00\n"
            "2026-03-02,UNKNOWN WIRE 202,-800.00\n"
        )
        import_bank_csv(
            self.slug,
            self.bank_account_id,
            csv_text.encode("utf-8"),
            filename="march.csv",
            data_dir=self.data_dir,
        )
        con = open_workspace_ledger_ro(self.slug, data_dir=self.data_dir)
        try:
            rows = con.execute("SELECT id FROM bank_txns ORDER BY id ASC").fetchall()
            self.txn1_id = int(rows[0]["id"])
            self.txn2_id = int(rows[1]["id"])
        finally:
            con.close()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _counts(self) -> dict[str, int]:
        con = open_workspace_ledger_ro(self.slug, data_dir=self.data_dir)
        try:
            je_cnt = int(con.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0])
            acct_1990 = int(
                con.execute("SELECT COUNT(*) FROM accounts WHERE code = '1990'").fetchone()[0]
            )
            qa_cnt = int(con.execute("SELECT COUNT(*) FROM client_qa").fetchone()[0])
            ev_cnt = int(con.execute("SELECT COUNT(*) FROM review_events").fetchone()[0])
            return {
                "je": je_cnt,
                "acct_1990": acct_1990,
                "qa": qa_cnt,
                "events": ev_cnt,
            }
        finally:
            con.close()

    def test_mcp_ask_client_post_to_suspense_blocked_when_writes_disabled(self) -> None:
        """Issue #3: MCP `smb_triage_transactions(action='ask_client', post_to_suspense=True)`
        must fail with PermissionError and create 0 journal entries and 0 suspense GL accounts."""
        before = self._counts()
        with self.assertRaises(PermissionError):
            handle_smb_agent_tool_call(
                "smb_triage_transactions",
                {
                    "slug": self.slug,
                    "action": "ask_client",
                    "bank_txn_ids": [self.txn1_id],
                    "question": "Was check 101 business or personal?",
                    "post_to_suspense": True,
                },
                allow_ledger_writes=False,
                data_dir=self.data_dir,
            )
        after = self._counts()
        self.assertEqual(after["je"], 0)
        self.assertEqual(after["acct_1990"], 0)
        self.assertEqual(after, before)

        # Also verify via full JSON-RPC MCP call path
        rpc_resp = handle_agent_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 99,
                "method": "tools/call",
                "params": {
                    "name": "smb_triage_transactions",
                    "arguments": {
                        "slug": self.slug,
                        "action": "ask_client",
                        "bank_txn_ids": [self.txn1_id],
                        "question": "Business or personal?",
                        "post_to_suspense": True,
                    },
                },
            },
            profile="smb-agent",
            allow_ledger_writes=False,
            data_dir=self.data_dir,
        )
        self.assertIsNotNone(rpc_resp)
        self.assertTrue(rpc_resp["result"]["isError"])
        self.assertEqual(self._counts(), before)

        # Non-suspense draft ask_client MUST still succeed with writes disabled
        staged = handle_smb_agent_tool_call(
            "smb_triage_transactions",
            {
                "slug": self.slug,
                "action": "ask_client",
                "bank_txn_ids": [self.txn1_id],
                "question": "Was check 101 business or personal?",
                "post_to_suspense": False,
            },
            allow_ledger_writes=False,
            data_dir=self.data_dir,
        )
        self.assertEqual(staged["status"], "ask_client")
        self.assertEqual(self._counts()["je"], 0)
        self.assertEqual(self._counts()["acct_1990"], 0)

    def test_mcp_resolve_answer_and_import_answers_block_suspense_reclass_atomically(self) -> None:
        """Issue #3: Resolving or bulk-importing an answer for a suspense-posted txn with
        target_account_code must be blocked atomically when allow_ledger_writes=False."""
        # Post txn1 to suspense while writes are explicitly enabled
        posted = handle_smb_agent_tool_call(
            "smb_triage_transactions",
            {
                "slug": self.slug,
                "action": "ask_client",
                "bank_txn_ids": [self.txn1_id],
                "question": "What was check 101?",
                "post_to_suspense": True,
            },
            allow_ledger_writes=True,
            data_dir=self.data_dir,
        )
        self.assertEqual(posted["status"], "posted")
        self.assertEqual(self._counts()["je"], 1)
        self.assertEqual(self._counts()["acct_1990"], 1)

        # Stage txn2 as a normal (unposted) ask_client item
        handle_smb_agent_tool_call(
            "smb_triage_transactions",
            {
                "slug": self.slug,
                "action": "ask_client",
                "bank_txn_ids": [self.txn2_id],
                "question": "What was wire 202?",
                "post_to_suspense": False,
            },
            allow_ledger_writes=False,
            data_dir=self.data_dir,
        )
        snapshot = self._counts()

        # 1. Single resolve_answer attempting suspense reclass -> blocked with 0 orphaned client_qa/events
        with self.assertRaises(PermissionError):
            handle_smb_agent_tool_call(
                "smb_triage_transactions",
                {
                    "slug": self.slug,
                    "action": "resolve_answer",
                    "bank_txn_id": self.txn1_id,
                    "answer": "Office supplies",
                    "target_account_code": "6220",
                },
                allow_ledger_writes=False,
                data_dir=self.data_dir,
            )
        self.assertEqual(self._counts(), snapshot)

        # 2. Bulk import_client_answers containing 1 normal open txn + 1 suspense reclass ->
        #    must fail atomically BEFORE mutating even the first (normal) row!
        with self.assertRaises(PermissionError):
            handle_smb_agent_tool_call(
                "smb_triage_transactions",
                {
                    "slug": self.slug,
                    "action": "import_client_answers",
                    "answers": [
                        {
                            "bank_txn_id": self.txn2_id,
                            "answer": "Contract labor",
                            "target_account_code": "6110",
                        },
                        {
                            "bank_txn_id": self.txn1_id,
                            "answer": "Office supplies",
                            "target_account_code": "6220",
                        },
                    ],
                },
                allow_ledger_writes=False,
                data_dir=self.data_dir,
            )
        self.assertEqual(self._counts(), snapshot)
        con = open_workspace_ledger_ro(self.slug, data_dir=self.data_dir)
        try:
            st2 = con.execute(
                "SELECT status, client_answer FROM txn_review WHERE bank_txn_id = ?",
                (self.txn2_id,),
            ).fetchone()
            self.assertEqual(st2["status"], "ask_client")
            self.assertEqual(st2["client_answer"], "")
        finally:
            con.close()

        # 3. Recording narrative answer WITHOUT target_account_code on suspense item does NOT post a JE
        res_note_only = handle_smb_agent_tool_call(
            "smb_triage_transactions",
            {
                "slug": self.slug,
                "action": "resolve_answer",
                "bank_txn_id": self.txn1_id,
                "answer": "Client thinks it was supplies, checking receipt",
            },
            allow_ledger_writes=False,
            data_dir=self.data_dir,
        )
        self.assertIsNone(res_note_only["reclass"])
        self.assertEqual(self._counts()["je"], 1)

        # 4. With allow_ledger_writes=True, reclassifying suspense item succeeds cleanly
        res_reclass = handle_smb_agent_tool_call(
            "smb_triage_transactions",
            {
                "slug": self.slug,
                "action": "resolve_answer",
                "bank_txn_id": self.txn1_id,
                "answer": "Confirmed office supplies",
                "target_account_code": "6220",
            },
            allow_ledger_writes=True,
            data_dir=self.data_dir,
        )
        self.assertIsNotNone(res_reclass["reclass"])
        self.assertEqual(self._counts()["je"], 2)

    def test_ledger_layer_guard_and_sqlite_authorizer_block_direct_calls(self) -> None:
        """Ledger-layer guard must block direct Python calls and raw SQL DML on GL tables."""
        paths = resolve_workspace_paths(self.slug, data_dir=self.data_dir)
        with ledger_write_guard(False):
            with self.assertRaises(PermissionError):
                flag_ask_client(
                    self.slug,
                    [self.txn1_id],
                    "Mystery?",
                    post_to_suspense=True,
                    data_dir=self.data_dir,
                )
            with self.assertRaises(PermissionError):
                post_entry(
                    paths.books_db,
                    "2026-03-01",
                    "OPER",
                    "Direct bypass attempt",
                    [
                        {"account_code": "6220", "debit": "10.00"},
                        {"account_code": "1010", "credit": "10.00"},
                    ],
                )
            # Raw SQL C-engine authorizer backstop on journal_entries
            con = open_ledger(paths.books_db)
            try:
                with self.assertRaises(sqlite3.DatabaseError):
                    con.execute(
                        "INSERT INTO journal_entries(entry_date, fund_code, description, reference, prev_hash, entry_hash, created_at) "
                        "VALUES ('2026-03-01', 'OPER', 'raw', '', 'GENESIS', 'badhash', '2026-03-01T00:00:00Z')"
                    )
            finally:
                con.close()
        self.assertEqual(self._counts()["je"], 0)
        self.assertEqual(self._counts()["acct_1990"], 0)

    def test_flag_ask_client_suspense_enforces_two_step_signoff(self) -> None:
        """Suspense posting must respect require_two_step_signoff policy."""
        paths = resolve_workspace_paths(self.slug, data_dir=self.data_dir)
        set_workspace_policy(paths.books_db, require_two_step_signoff=True, actor="partner")

        with self.assertRaises(ValueError):
            flag_ask_client(
                self.slug,
                [self.txn1_id],
                "What is check 101?",
                post_to_suspense=True,
                actor="staff",
                data_dir=self.data_dir,
            )
        with self.assertRaises(ValueError):
            flag_ask_client(
                self.slug,
                [self.txn1_id],
                "What is check 101?",
                post_to_suspense=True,
                actor="staff",
                reviewed_by="staff",
                data_dir=self.data_dir,
            )
        self.assertEqual(self._counts()["je"], 0)
        self.assertEqual(self._counts()["acct_1990"], 0)

        ok = flag_ask_client(
            self.slug,
            [self.txn1_id],
            "What is check 101?",
            post_to_suspense=True,
            actor="staff",
            reviewed_by="partner",
            data_dir=self.data_dir,
        )
        self.assertEqual(ok["status"], "posted")
        self.assertEqual(self._counts()["je"], 1)

        # Resolve suspense reclass without distinct reviewed_by must roll back atomically (0 new client_qa)
        before_qa = self._counts()["qa"]
        with self.assertRaises(ValueError):
            resolve_client_answer(
                self.slug,
                self.txn1_id,
                "Office supplies",
                target_account_code="6220",
                actor="staff",
                data_dir=self.data_dir,
            )
        self.assertEqual(self._counts()["qa"], before_qa)
        self.assertEqual(self._counts()["je"], 1)

        # With distinct reviewed_by it succeeds atomically
        ok_reclass = resolve_client_answer(
            self.slug,
            self.txn1_id,
            "Office supplies",
            target_account_code="6220",
            actor="staff",
            reviewed_by="partner",
            data_dir=self.data_dir,
        )
        self.assertIsNotNone(ok_reclass["reclass"])
        self.assertEqual(self._counts()["je"], 2)


class TestHardeningRegressions(unittest.TestCase):
    def test_recommend_tier_6gb_vram_with_32gb_ram_selects_compact_4b(self) -> None:
        """A 6 GB VRAM card (e.g. RTX 3050 6GB) in a 32 GB RAM PC must pick Compact 4B
        instead of OOMing Standard 9B with n_gpu_layers=999."""
        win_3050_6g = HardwareProfile("windows", "amd64", 32.0, 200.0, False, "RTX 3050 6GB", 6.0)
        rec = recommend_tier(win_3050_6g)
        self.assertEqual(rec.tier.tier_id, "tier0_5_compact_4b")
        self.assertEqual(rec.n_gpu_layers, 999)

        # CPU-only 32 GB RAM machine (no discrete GPU) still picks Standard 9B on CPU
        cpu_32g = HardwareProfile("windows", "amd64", 32.0, 200.0, False, None, 0.0)
        rec_cpu = recommend_tier(cpu_32g)
        self.assertEqual(rec_cpu.tier.tier_id, "tier1_laptop_8b")
        self.assertEqual(rec_cpu.n_gpu_layers, 0)

    def test_ty2027_1099_nec_scans_2027_transactions_with_provisional_threshold(self) -> None:
        """TY2027 workspaces must scan 2027 journal entries (not silently clamp date window to 2026)."""
        with tempfile.TemporaryDirectory() as td:
            ddir = Path(td)
            slug = "ty2027-client"
            create_workspace(
                slug,
                "TY2027 Client LLC",
                template="schedule-c-cash",
                tax_year=2027,
                data_dir=ddir,
            )
            ba = add_bank_account(
                slug,
                account_code="1010",
                institution="Chase",
                kind="checking",
                last4="2027",
                data_dir=ddir,
            )
            v = upsert_vendor(
                slug,
                name="Jane Contractor",
                tax_classification="individual_sole_prop",
                w9_status="missing",
                data_dir=ddir,
            )
            import_bank_csv(
                slug,
                ba["id"],
                b"Date,Description,Amount\n2027-02-15,ZELLE JANE CONTRACTOR,-2500.00\n",
                filename="feb2027.csv",
                data_dir=ddir,
            )
            con = open_workspace_ledger_ro(slug, data_dir=ddir)
            try:
                tid = int(con.execute("SELECT id FROM bank_txns LIMIT 1").fetchone()[0])
            finally:
                con.close()
            approve_transactions(
                slug,
                [tid],
                target_account_code="6110",
                vendor_id=v["id"],
                data_dir=ddir,
            )
            post_ready_transactions(slug, bank_txn_ids=[tid], data_dir=ddir)

            ws_1099 = compute_1099_nec_worksheet(
                slug, tax_year=2027, threshold_tax_year=2026, data_dir=ddir
            )
            self.assertEqual(ws_1099["tax_year"], 2027)
            self.assertEqual(ws_1099["threshold_tax_year"], 2026)
            self.assertIsNotNone(ws_1099["threshold_provisional_warning"])
            self.assertEqual(ws_1099["summary"]["requires_1099_nec_count"], 1)
            self.assertEqual(ws_1099["summary"]["total_reportable_rail_cents"], 2500_00)

            pkt = build_year_end_packet(slug, tax_year=2027, data_dir=ddir)
            self.assertEqual(pkt["tax_year"], 2027)

    def test_core_mcp_initialize_negotiates_protocol_version(self) -> None:
        r24 = handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2024-11-05"},
            }
        )
        self.assertEqual(r24["result"]["protocolVersion"], "2024-11-05")

        r25 = handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "initialize",
                "params": {"protocolVersion": "2025-03-26"},
            }
        )
        self.assertEqual(r25["result"]["protocolVersion"], "2025-03-26")


if __name__ == "__main__":
    unittest.main()
