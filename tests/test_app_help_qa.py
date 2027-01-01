"""
Unit & HTTP integration tests for LocalCPA "Ask Your Local Assistant" App Help QA.

Covers:
  - Deterministic retrieval precision (`lookup_app_help`) across 14+ real user how-to questions
  - Intent separation (`is_app_help_question` / `is_pure_app_help_question`):
      * Pure how-to questions trigger compact grounded guide injection + no spurious SQL tools
      * Hybrid questions ("how do I bulk approve my 39 ready payees?") inject guide + keep tools
      * Pure accounting questions ("what is my net profit?") never trigger app-help injection
  - Compact token budget (<400 tokens / <=1550 chars) for `format_app_help_context`
  - `/api/chat` HTTP flow with a mock local LLM verifying prompt injection & tool gating
  - `SMB_ASK_TOOLS` invariant (<= 8 tools, < 900 schema tokens) & PyInstaller spec sync
"""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict, List

from local_cpa.app_help import (
    APP_HELP_TOPICS,
    format_app_help_context,
    is_app_help_question,
    is_pure_app_help_question,
    lookup_app_help,
)
from local_cpa.smb_chat_tools import SMB_ASK_TOOLS, seed_demo_workspace
from local_cpa.web import create_server

REPO_ROOT = Path(__file__).resolve().parent.parent


def _http_json(
    opener: urllib.request.OpenerDirector,
    base: str,
    path: str,
    token: str,
    body: Any = None,
):
    headers = {"X-LocalCPA-Token": token}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(base + path, data=data, headers=headers)
    with opener.open(req, timeout=15) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


class TestAppHelpRetrieval(unittest.TestCase):
    def test_retrieval_precision_across_14_real_questions(self) -> None:
        cases = [
            ("How do I use Ramble by Voice and Auto-Flip Settings from Note in Step 0?", "client_context_voice"),
            ("How do I tell Local AI that a client's card is commingled personal and business?", "client_context_voice"),
            ("How do I upload bank statements and get $0.00 tie-outs or preview mode?", "upload_statements"),
            ("Where do I find uploaded insurance PDFs and add a custom + tag in the Documents vault?", "documents_vault"),
            ("How do I bulk approve Ready to Approve payees with Select >=90% AI and Post Ready?", "decisions_bulk_approve"),
            ("How do I switch Decisions between Compact and Cards or Full Screen?", "decisions_bulk_approve"),
            ("How do I generate, edit, copy, or refresh the Client Write-Up Brief?", "client_writeup_brief"),
            ("Where do I turn on Auto-classify right after upload or change Speed & Accuracy Mode?", "settings_ai_theme"),
            ("How do I switch between dark mode and light mode?", "settings_ai_theme"),
            ("How do I connect LocalCPA to an Office LAN GPU Server on another PC?", "office_lan_gpu"),
            ("How do I delete a client workspace permanently?", "delete_client_workspace"),
            ("How do I reconcile bank statements to $0.00 and lock a period in Step 3?", "reconcile_and_lock"),
            ("How do I export Schedule C reports and build the Year-End Tax Binder .zip?", "reports_and_binder"),
            ("Does LocalCPA send my client data to the cloud or is it IRC 7216-safe offline?", "privacy_security_7216"),
            ("Why are Amazon, Costco, and ATM charges flagged UNSURE and how does Ask Client work?", "ambiguous_retail_ask_client"),
        ]
        for question, expected_id in cases:
            with self.subTest(question=question, expected_id=expected_id):
                hits = lookup_app_help(question, top_k=3)
                self.assertTrue(hits, f"No help hits returned for: {question}")
                top2_ids = [h["id"] for h in hits[:2]]
                self.assertIn(
                    expected_id,
                    top2_ids,
                    f"Expected {expected_id!r} in top-2 {top2_ids} for question: {question!r}",
                )
                self.assertEqual(
                    hits[0]["id"],
                    expected_id,
                    f"Expected {expected_id!r} as top-1 (got {hits[0]['id']!r}) for: {question!r}",
                )
                self.assertTrue(is_app_help_question(question))
                self.assertTrue(is_pure_app_help_question(question))

                ctx = format_app_help_context(question)
                self.assertIn("LOCALCPA APP GUIDE", ctx)
                # Must stay compact (< 400 tokens ~ <= 1550 chars)
                self.assertLessEqual(len(ctx), 1550)

    def test_pure_accounting_questions_do_not_trigger_app_help(self) -> None:
        accounting_questions = [
            "What is my net profit?",
            "What is our Schedule C net profit and largest expense categories?",
            "Which vendors need a 1099-NEC or are missing a W-9?",
            "Summarize any flagged transactions or compliance items needing CPA review.",
            "How much do I owe for 1040-ES quarterly estimated taxes?",
            "Show me our Balance Sheet as of 2026-12-31.",
            "What is our cash flow from operating activities in Q1 2026?",
            "List all uncategorized payees over $500.",
        ]
        for q in accounting_questions:
            with self.subTest(question=q):
                self.assertFalse(is_app_help_question(q), f"False positive app-help trigger for: {q!r}")
                self.assertFalse(is_pure_app_help_question(q))
                self.assertEqual(format_app_help_context(q), "")

    def test_hybrid_question_triggers_help_but_keeps_tools(self) -> None:
        q = "How do I bulk approve my 39 ready payees?"
        self.assertTrue(is_app_help_question(q))
        self.assertFalse(is_pure_app_help_question(q))
        ctx = format_app_help_context(q)
        self.assertIn("Select ≥90% AI", ctx)
        self.assertIn("Approve Selected", ctx)
        self.assertIn("Post Ready", ctx)

    def test_smb_ask_tools_budget_and_spec_sync(self) -> None:
        self.assertLessEqual(len(SMB_ASK_TOOLS), 8)
        schema_json = json.dumps(SMB_ASK_TOOLS)
        # < 900 tokens (~3600 chars)
        self.assertLess(len(schema_json), 3600)
        spec_text = (REPO_ROOT / "packaging" / "local_cpa.spec").read_text(encoding="utf-8")
        self.assertIn('"local_cpa.app_help"', spec_text)
        self.assertGreaterEqual(len(APP_HELP_TOPICS), 12)


class TestApiChatAppHelpInjection(unittest.TestCase):
    def test_api_chat_injects_app_help_for_pure_hybrid_and_skips_accounting(self) -> None:
        captured_payloads: List[Dict[str, Any]] = []

        class MockLLMHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:  # noqa: ARG002
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(length)
                payload = json.loads(raw.decode("utf-8"))
                captured_payloads.append(payload)

                resp = {
                    "id": "chatcmpl-mock",
                    "object": "chat.completion",
                    "choices": [
                        {
                            "index": 0,
                            "message": {
                                "role": "assistant",
                                "content": "- Open Setup & Connections → 1. Private Offline AI → Connect to an Office LAN GPU Server.",
                            },
                            "finish_reason": "stop",
                        }
                    ],
                }
                body = json.dumps(resp).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        mock_llm = HTTPServer(("127.0.0.1", 0), MockLLMHandler)
        llm_port = mock_llm.server_address[1]
        llm_thread = threading.Thread(target=mock_llm.serve_forever, daemon=True)
        llm_thread.start()

        with tempfile.TemporaryDirectory() as td:
            ddir = Path(td)
            seed_res = seed_demo_workspace(data_dir=ddir)
            slug = seed_res["slug"]

            srv = create_server(
                host="127.0.0.1",
                port=0,
                ledger_path=ddir / "ledger.sqlite",
                rag_path=ddir / "rag.sqlite",
                data_dir=ddir,
            )
            token = srv.session_token
            srv_port = srv.server_address[1]
            srv_thread = threading.Thread(target=srv.serve_forever, daemon=True)
            srv_thread.start()
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            base = f"http://127.0.0.1:{srv_port}"
            llm_base = f"http://127.0.0.1:{llm_port}/v1"

            try:
                # 1. Pure how-to question -> injects LOCALCPA APP GUIDE and omits accounting SQL tools
                status, res1 = _http_json(
                    opener,
                    base,
                    "/api/chat",
                    token,
                    {
                        "slug": slug,
                        "base_url": llm_base,
                        "model": "mock-local-30b",
                        "message": "How do I connect LocalCPA to an Office LAN GPU Server?",
                    },
                )
                self.assertEqual(status, 200)
                self.assertEqual(res1["tool_trace"], [])
                p1 = captured_payloads[-1]
                sys1 = p1["messages"][0]["content"]
                self.assertIn("LOCALCPA APP GUIDE", sys1)
                self.assertIn("Connect to an Office LAN GPU Server", sys1)
                self.assertIn("RFC-1918", sys1)
                self.assertNotIn("tools", p1)

                # 2. Hybrid question -> injects LOCALCPA APP GUIDE AND keeps <=8 SMB_ASK_TOOLS
                status, _res2 = _http_json(
                    opener,
                    base,
                    "/api/chat",
                    token,
                    {
                        "slug": slug,
                        "base_url": llm_base,
                        "model": "mock-local-30b",
                        "message": "How do I bulk approve my 39 ready payees?",
                    },
                )
                self.assertEqual(status, 200)
                p2 = captured_payloads[-1]
                sys2 = p2["messages"][0]["content"]
                self.assertIn("LOCALCPA APP GUIDE", sys2)
                self.assertIn("Select ≥90% AI", sys2)
                self.assertIn("Approve Selected", sys2)
                self.assertIn("tools", p2)
                self.assertEqual(len(p2["tools"]), 8)

                # 3. Pure accounting question -> NO app-help injection, full 8 SMB_ASK_TOOLS
                status, _res3 = _http_json(
                    opener,
                    base,
                    "/api/chat",
                    token,
                    {
                        "slug": slug,
                        "base_url": llm_base,
                        "model": "mock-local-30b",
                        "message": "What is my Schedule C net profit?",
                    },
                )
                self.assertEqual(status, 200)
                p3 = captured_payloads[-1]
                sys3 = p3["messages"][0]["content"]
                self.assertNotIn("LOCALCPA APP GUIDE (EXACT CURRENT UI):", sys3)
                self.assertNotIn("LOCALCPA APP HELP RULE:", sys3)
                self.assertIn("tools", p3)
                self.assertEqual(len(p3["tools"]), 8)
            finally:
                srv.shutdown()
                srv.server_close()
                mock_llm.shutdown()
                mock_llm.server_close()


if __name__ == "__main__":
    unittest.main()
