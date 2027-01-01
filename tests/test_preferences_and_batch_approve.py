"""Unit & HTTP tests for Global AI Preferences, Per-Client Context, Strictness/Escalation, and Batch Approval."""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict, List
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from local_cpa import __version__
from local_cpa.classifier import build_classification_prompts, classify_uncovered_payees
from local_cpa.ledger import init_ledger
from local_cpa.net_guard import resolve_and_validate_ips
from local_cpa.preferences import (
    DEFAULT_PREFERENCES,
    get_client_context,
    load_preferences,
    normalize_lan_server_url,
    save_preferences,
    update_client_context,
)
from local_cpa.smb_intake import import_bank_csv
from local_cpa.web import check_for_updates, create_server
from local_cpa.workspaces import (
    add_bank_account,
    create_workspace,
    get_workspace,
    open_workspace_ledger,
    resolve_workspace_paths,
)


def _start_mock_llm(handler_fn):
    calls: List[Dict[str, Any]] = []

    class _H(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_POST(self):
            n = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(n).decode("utf-8"))
            calls.append(body)
            payload = handler_fn(body, len(calls))
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = HTTPServer(("127.0.0.1", 0), _H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, t, f"http://127.0.0.1:{srv.server_port}/v1", calls


class TestPreferencesAndBatchApprove(unittest.TestCase):
    def test_global_preferences_roundtrip_and_0600_perms(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ddir = Path(td)
            self.assertEqual(load_preferences(data_dir=ddir), DEFAULT_PREFERENCES)

            saved = save_preferences(
                {
                    "auto_classify_on_upload": True,
                    "ai_speed_mode": "accurate",
                    "ai_strictness": "conservative",
                    "upload_sound": False,
                    "default_preparer": "mark_cpa",
                },
                data_dir=ddir,
            )
            self.assertTrue(saved["auto_classify_on_upload"])
            self.assertEqual(saved["ai_speed_mode"], "accurate")
            self.assertEqual(saved["ai_strictness"], "conservative")
            self.assertFalse(saved["upload_sound"])
            self.assertEqual(saved["default_preparer"], "mark_cpa")
            self.assertEqual(load_preferences(data_dir=ddir), saved)

            pfile = ddir / "preferences.json"
            if os.name == "posix":
                mode = stat.S_IMODE(os.stat(pfile).st_mode)
                self.assertEqual(mode, 0o600)

            with self.assertRaises(ValueError):
                save_preferences({"ai_strictness": "yolo"}, data_dir=ddir)
            with self.assertRaises(ValueError):
                save_preferences({"ai_speed_mode": "turbo"}, data_dir=ddir)

    def test_client_context_strictness_and_two_tier_escalation(self) -> None:
        def fast_handler(body: Dict[str, Any], _n: int):
            # Fast model returns UNSURE on ambiguous vendor
            content = json.dumps({"reason": "Not sure from fast model.", "choice": "UNSURE - Ambiguous"})
            return {
                "choices": [
                    {
                        "message": {"role": "assistant", "content": content},
                        "logprobs": {
                            "content": [
                                {"token": "UNSURE", "logprob": -0.05, "top_logprobs": [{"token": "UNSURE", "logprob": -0.05}, {"token": "6271", "logprob": -3.0}]}
                            ]
                        },
                    }
                ]
            }

        def flagship_handler(body: Dict[str, Any], _n: int):
            content = json.dumps({"reason": "AI developer IDE subscription.", "choice": "6271 - Software & Cloud Subscriptions"})
            return {
                "choices": [
                    {
                        "message": {"role": "assistant", "content": content},
                        "logprobs": {
                            "content": [
                                {"token": "6271", "logprob": -0.01, "top_logprobs": [{"token": "6271", "logprob": -0.01}, {"token": "UNSURE", "logprob": -4.0}]}
                            ]
                        },
                    }
                ]
            }

        fast_srv, fast_t, fast_url, fast_calls = _start_mock_llm(fast_handler)
        flag_srv, flag_t, flag_url, flag_calls = _start_mock_llm(flagship_handler)
        try:
            with tempfile.TemporaryDirectory() as td:
                ddir = Path(td)
                create_workspace("ctx-demo", "Ctx Demo", tax_year=2026, data_dir=ddir)
                ba = add_bank_account("ctx-demo", account_code="1010", institution="Checking", kind="checking", data_dir=ddir)
                import_bank_csv(
                    "ctx-demo",
                    ba["id"],
                    b"Date,Description,Amount\n2026-04-01,CURSOR AI IDE,-20.00\n",
                    filename="apr.csv",
                    data_dir=ddir,
                )

                ctx = update_client_context(
                    "ctx-demo",
                    account_mix="commingled",
                    industry="CPA & Software",
                    business_summary="Solo CPA & AI software builder.",
                    data_dir=ddir,
                )
                self.assertEqual(ctx["account_mix"], "commingled")
                self.assertEqual(get_client_context("ctx-demo", data_dir=ddir)["business_summary"], "Solo CPA & AI software builder.")

                sys_p, user_p, _ = build_classification_prompts(
                    payee_label="CURSOR AI IDE",
                    sample_rows=[{"txn_date": "2026-04-01", "raw_description": "CURSOR AI IDE", "signed_cents": -2000}],
                    enum_items=[("6271", "Software & Cloud"), ("UNSURE", "Unsure")],
                    strictness="conservative",
                    account_mix="commingled",
                    business_summary="Solo CPA & AI software builder.",
                )
                self.assertIn("COMMINGLED", sys_p)
                self.assertIn("CONSERVATIVE", sys_p)
                self.assertIn("Solo CPA & AI software builder.", user_p)

                res = classify_uncovered_payees(
                    "ctx-demo",
                    base_url=fast_url,
                    model="localcpa-9b",
                    strictness="assertive",
                    escalation_base_url=flag_url,
                    escalation_model="localcpa-30b",
                    data_dir=ddir,
                )
                self.assertEqual(res["escalated_groups"], 1)
                self.assertEqual(res["suggested_groups"], 1)
                self.assertEqual(len(fast_calls), 1)
                self.assertEqual(len(flag_calls), 1)
                self.assertIn("ASSERTIVE", flag_calls[0]["messages"][0]["content"])
                self.assertIn("COMMINGLED", flag_calls[0]["messages"][0]["content"])
        finally:
            fast_srv.shutdown()
            fast_srv.server_close()
            fast_t.join(timeout=2)
            flag_srv.shutdown()
            flag_srv.server_close()
            flag_t.join(timeout=2)

    def test_http_preferences_client_context_and_batch_approve(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ddir = Path(td)
            create_workspace("batch-demo", "Batch Demo", tax_year=2026, data_dir=ddir)
            ba = add_bank_account("batch-demo", account_code="1010", institution="Checking", kind="checking", data_dir=ddir)
            import_bank_csv(
                "batch-demo",
                ba["id"],
                (
                    "Date,Description,Amount\n"
                    "2026-05-01,CURSOR AI IDE,-20.00\n"
                    "2026-05-02,DULLES BARBER SHOP,-30.00\n"
                ).encode("utf-8"),
                filename="may.csv",
                data_dir=ddir,
            )

            srv = create_server("127.0.0.1", 0, data_dir=ddir)
            token = srv.session_token  # type: ignore[attr-defined]
            base = f"http://127.0.0.1:{srv.server_port}"
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                def _req(method: str, path: str, body: Any = None):
                    data = json.dumps(body).encode("utf-8") if body is not None else None
                    hdrs = {"Origin": base, "X-LocalCPA-Token": token}
                    if data is not None:
                        hdrs["Content-Type"] = "application/json"
                    req = urllib.request.Request(base + path, data=data, headers=hdrs, method=method)
                    with urllib.request.urlopen(req, timeout=10) as resp:
                        return json.loads(resp.read().decode("utf-8"))

                p0 = _req("GET", "/api/preferences")
                self.assertEqual(p0["ai_strictness"], "balanced")
                p1 = _req("POST", "/api/preferences", {"auto_classify_on_upload": True, "ai_strictness": "assertive"})
                self.assertTrue(p1["auto_classify_on_upload"])
                self.assertEqual(p1["ai_strictness"], "assertive")

                ctx = _req(
                    "POST",
                    "/api/smb/client-context",
                    {"slug": "batch-demo", "account_mix": "commingled", "industry": "CPA", "business_summary": "Solo CPA"},
                )
                self.assertEqual(ctx["account_mix"], "commingled")

                detail = _req("GET", "/api/smb/workspace?slug=batch-demo")
                self.assertEqual(detail["client_context"]["account_mix"], "commingled")

                con = open_workspace_ledger("batch-demo", data_dir=ddir)
                try:
                    tids = [int(r[0]) for r in con.execute("SELECT id FROM bank_txns ORDER BY id ASC").fetchall()]
                finally:
                    con.close()

                batch_res = _req(
                    "POST",
                    "/api/smb/review/approve-batch",
                    {
                        "slug": "batch-demo",
                        "items": [
                            {"action": "approve", "bank_txn_ids": [tids[0]], "target_account_code": "6271"},
                            {"action": "owner_draw", "bank_txn_ids": [tids[1]]},
                        ],
                    },
                )
                self.assertEqual(batch_res["approved_groups"], 2)
                self.assertEqual(batch_res["approved_txns"], 2)
                self.assertEqual(batch_res["errors"], [])

                # Office LAN URL validation: rejects public internet & cloud metadata IPs
                for bad_lan in ("http://8.8.8.8:18090/v1", "http://169.254.169.254/latest/meta-data"):
                    with self.assertRaises(ValueError):
                        save_preferences({"lan_server_url": bad_lan, "lan_server_enabled": True}, data_dir=ddir)
                lan_saved = _req(
                    "POST",
                    "/api/preferences",
                    {"lan_server_url": "http://192.168.1.50:18090", "lan_server_enabled": True},
                )
                self.assertEqual(lan_saved["lan_server_url"], "http://192.168.1.50:18090/v1")
                self.assertTrue(lan_saved["lan_server_enabled"])

                # Safe Delete Client requires exact confirm_slug match
                with self.assertRaises(urllib.error.HTTPError) as ctx_err:
                    _req("POST", "/api/smb/workspace/delete", {"slug": "batch-demo", "confirm_slug": "wrong"})
                self.assertEqual(ctx_err.exception.code, 400)
                ctx_err.exception.close()

                del_res = _req(
                    "POST",
                    "/api/smb/workspace/delete",
                    {"slug": "batch-demo", "confirm_slug": "batch-demo"},
                )
                self.assertTrue(del_res["deleted"])
            finally:
                srv.shutdown()
                srv.server_close()
                t.join(timeout=2)

    def test_text_size_parent_0700_and_client_context_sync_and_ro(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ddir = Path(td) / "fresh_home"
            saved = save_preferences({"text_size": "xlarge"}, data_dir=ddir)
            self.assertEqual(saved["text_size"], "xlarge")
            self.assertEqual(load_preferences(data_dir=ddir)["text_size"], "xlarge")
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(os.stat(ddir).st_mode), 0o700)
            with self.assertRaises(ValueError):
                save_preferences({"text_size": "giant"}, data_dir=ddir)

            # update_client_context syncs workspaces_registry.industry
            create_workspace("ind-sync", "Ind Sync LLC", tax_year=2026, industry="Old", data_dir=ddir)
            update_client_context("ind-sync", industry="Tax Advisory", data_dir=ddir)
            ws = get_workspace("ind-sync", data_dir=ddir)
            self.assertEqual(ws["industry"], "Tax Advisory")

            # get_client_context works read-only on a ledger without SMB schema
            raw_paths = resolve_workspace_paths("raw-nosmb", data_dir=ddir)
            raw_paths.root_dir.mkdir(parents=True, exist_ok=True)
            init_ledger(raw_paths.books_db, template="commercial")
            ctx = get_client_context("raw-nosmb", data_dir=ddir)
            self.assertEqual(ctx["account_mix"], "business_only")
            self.assertEqual(ctx["industry"], "")
            self.assertEqual(ctx["business_summary"], "")

    def test_lan_url_hardening_no_dns_leak_and_fail_closed_load(self) -> None:
        # Malformed / smuggling / credential / query / fragment / port 0 / oversized URLs
        bad_urls = (
            "http://user:pass@192.168.1.50:18090/v1",
            "http://@192.168.1.50:18090/v1",
            "http://192.168.1.50:18090/v1?x=1",
            "http://192.168.1.50:18090/v1?",
            "http://192.168.1.50:18090/v1#frag",
            "http://192.168.1.50\\@evil.com:18090",
            "http://192.168.1.50:0/v1",
            "ftp://192.168.1.50:21/v1",
            "http://192.168.1.50:18090/" + ("a" * 240),
        )
        for bad in bad_urls:
            with self.assertRaises(ValueError, msg=f"normalize_lan_server_url should reject {bad!r}"):
                normalize_lan_server_url(bad)

        for bad_ng in (
            "http://user:pass@127.0.0.1:11434/v1",
            "http://127.0.0.1:11434/v1?q=1",
            "http://127.0.0.1:11434/v1#frag",
            "http://127.0.0.1:0/v1",
            "http://127.0.0.1\\@evil.com:11434",
        ):
            with self.assertRaises(ValueError, msg=f"resolve_and_validate_ips should reject {bad_ng!r}"):
                resolve_and_validate_ips(bad_ng, allow_private_lan=True)

        # Zero outbound DNS leak on multi-label public FQDNs even when allow_private_lan=True
        with mock.patch("socket.getaddrinfo", side_effect=AssertionError("DNS MUST NOT BE CALLED")):
            for pub in ("http://secret.evil.com:18090/v1", "https://api.openai.com/v1", "http://sub.example.org:8080"):
                with self.assertRaises(ValueError):
                    resolve_and_validate_ips(pub, allow_private_lan=True)
                with self.assertRaises(ValueError):
                    normalize_lan_server_url(pub)

        # Case-insensitive scheme + canonical IPv6 bracket reconstruction + private suffixes
        self.assertEqual(normalize_lan_server_url("HTTP://192.168.1.50:18090/"), "http://192.168.1.50:18090/v1")
        fake_v6 = [(10, 1, 6, "", ("fd00::1", 8443, 0, 0))]
        with mock.patch("socket.getaddrinfo", return_value=fake_v6):
            self.assertEqual(normalize_lan_server_url("HTTPS://[FD00::1]:8443/"), "https://[fd00::1]:8443/v1")
        fake_lan = [(2, 1, 6, "", ("192.168.1.77", 18090))]
        with mock.patch("socket.getaddrinfo", return_value=fake_lan):
            for lan_host in ("desktop:18090", "desktop.local:18090", "gpu.lan:18090", "box.internal:18090", "nas.home.arpa:18090"):
                norm = normalize_lan_server_url(lan_host)
                self.assertTrue(norm.endswith("/v1"))

        # Fail-closed load_preferences() when preferences.json is tampered with public URL
        with tempfile.TemporaryDirectory() as td:
            ddir = Path(td)
            (ddir / "preferences.json").write_text(
                json.dumps({"lan_server_enabled": True, "lan_server_url": "https://api.openai.com/v1"}),
                encoding="utf-8",
            )
            loaded = load_preferences(data_dir=ddir)
            self.assertFalse(loaded["lan_server_enabled"])
            self.assertEqual(loaded["lan_server_url"], "")

            # Enabling without valid URL in save_preferences fails closed
            with self.assertRaises(ValueError):
                save_preferences({"lan_server_enabled": True}, data_dir=ddir)

    def test_http_llms_resilience_lan_gating_batch_hardening_and_check_updates(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ddir = Path(td)
            create_workspace("sec-demo", "Sec Demo", tax_year=2026, data_dir=ddir)
            ba = add_bank_account("sec-demo", account_code="1010", institution="Checking", kind="checking", data_dir=ddir)
            import_bank_csv(
                "sec-demo",
                ba["id"],
                (
                    "Date,Description,Amount\n"
                    "2026-05-01,CURSOR AI IDE,-20.00\n"
                    "2026-05-02,BANK TRANSFER OUT,-100.00\n"
                ).encode("utf-8"),
                filename="may.csv",
                data_dir=ddir,
            )
            con = open_workspace_ledger("sec-demo", data_dir=ddir)
            try:
                tids = [int(r[0]) for r in con.execute("SELECT id FROM bank_txns ORDER BY id ASC").fetchall()]
            finally:
                con.close()

            srv = create_server("127.0.0.1", 0, data_dir=ddir)
            token = srv.session_token  # type: ignore[attr-defined]
            base = f"http://127.0.0.1:{srv.server_port}"
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                def _req(method: str, path: str, body: Any = None):
                    data = json.dumps(body).encode("utf-8") if body is not None else None
                    hdrs = {"Origin": base, "X-LocalCPA-Token": token}
                    if data is not None:
                        hdrs["Content-Type"] = "application/json"
                    req = urllib.request.Request(base + path, data=data, headers=hdrs, method=method)
                    with urllib.request.urlopen(req, timeout=10) as resp:
                        return resp.status, json.loads(resp.read().decode("utf-8"))

                # 1. GET /api/llms survives offline/exploding LAN probe
                save_preferences(
                    {"lan_server_url": "http://192.168.1.50:18090", "lan_server_enabled": True},
                    data_dir=ddir,
                )
                with mock.patch("local_cpa.web._probe_lan_llm_endpoint", side_effect=ValueError("offline")):
                    st, llm_res = _req("GET", "/api/llms")
                self.assertEqual(st, 200)
                self.assertIn("endpoints", llm_res)

                # 2. Gating allow_private_lan=True when lan_server_enabled is False blocks LAN IP on /api/chat
                save_preferences({"lan_server_enabled": False}, data_dir=ddir)
                with self.assertRaises(urllib.error.HTTPError) as chat_err:
                    _req(
                        "POST",
                        "/api/chat",
                        {
                            "base_url": "http://192.168.1.50:18090/v1",
                            "model": "qwen3:8b",
                            "message": "hello",
                            "allow_private_lan": True,
                        },
                    )
                self.assertEqual(chat_err.exception.code, 400)
                chat_err.exception.close()

                # 3. /api/smb/review/approve-batch rejects unknown action with HTTP 400 when 0 groups approved
                with self.assertRaises(urllib.error.HTTPError) as bad_act:
                    _req(
                        "POST",
                        "/api/smb/review/approve-batch",
                        {
                            "slug": "sec-demo",
                            "items": [{"action": "nuke_ledger", "bank_txn_ids": [tids[0]]}],
                        },
                    )
                self.assertEqual(bad_act.exception.code, 400)
                err_payload = json.loads(bad_act.exception.read().decode("utf-8"))
                self.assertEqual(err_payload["approved_groups"], 0)
                self.assertTrue(err_payload["errors"])
                bad_act.exception.close()

                # Duplicate txn IDs in one approve item count actual updated_count (1, not 2)
                st, dup_res = _req(
                    "POST",
                    "/api/smb/review/approve-batch",
                    {
                        "slug": "sec-demo",
                        "items": [{"action": "approve", "bank_txn_ids": [tids[0], tids[0]], "target_account_code": "6271"}],
                    },
                )
                self.assertEqual(st, 200)
                self.assertEqual(dup_res["approved_groups"], 1)
                self.assertEqual(dup_res["approved_txns"], 1)

                # Transfer item with mid-item failure still accurately counts the committed transfer
                st, tr_res = _req(
                    "POST",
                    "/api/smb/review/approve-batch",
                    {
                        "slug": "sec-demo",
                        "items": [
                            {
                                "action": "transfer",
                                "transactions": [
                                    {"bank_txn_id": tids[1], "paired_bank_txn_id": None},
                                    {"bank_txn_id": 999999, "paired_bank_txn_id": None},
                                ],
                            }
                        ],
                    },
                )
                self.assertEqual(st, 200)
                self.assertEqual(tr_res["approved_groups"], 1)
                self.assertEqual(tr_res["approved_txns"], 1)
                self.assertEqual(len(tr_res["errors"]), 1)

                # 4. POST /api/check-updates: newer release, up-to-date, and calm offline fallback
                newer_payload = {
                    "tag_name": "v9.9.9",
                    "html_url": "https://github.com/mozap01/localcpa/releases/tag/v9.9.9",
                    "published_at": "2027-01-01T12:00:00Z",
                    "body": "Major update notes " + ("x" * 400),
                }
                with mock.patch("local_cpa.web._fetch_latest_release_json", return_value=newer_payload):
                    st, upd = _req("POST", "/api/check-updates", {})
                self.assertEqual(st, 200)
                self.assertEqual(upd["current_version"], __version__)
                self.assertEqual(upd["latest_version"], "9.9.9")
                self.assertTrue(upd["update_available"])
                self.assertEqual(upd["release_url"], "https://github.com/mozap01/localcpa/releases/tag/v9.9.9")
                self.assertEqual(upd["published_at"], "2027-01-01T12:00:00Z")
                self.assertLessEqual(len(upd["summary"]), 300)

                same_payload = {"tag_name": f"v{__version__}", "html_url": "https://evil.example/phish", "name": "Same"}
                with mock.patch("local_cpa.web._fetch_latest_release_json", return_value=same_payload):
                    st, upd_same = _req("POST", "/api/check-updates", {})
                self.assertEqual(st, 200)
                self.assertFalse(upd_same["update_available"])
                self.assertEqual(upd_same["release_url"], "https://github.com/mozap01/localcpa/releases/latest")

                with mock.patch("local_cpa.web._fetch_latest_release_json", side_effect=urllib.error.URLError("offline")):
                    st, upd_off = _req("POST", "/api/check-updates", {})
                self.assertEqual(st, 200)
                self.assertFalse(upd_off["update_available"])
                self.assertTrue(upd_off["offline"])
                self.assertIn("offline", upd_off["error"].lower())

                # Direct check_for_updates header/URL verification
                captured_req: Dict[str, Any] = {}

                class _FakeResp:
                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        return False

                    def read(self, _n=-1):
                        return json.dumps(newer_payload).encode("utf-8")

                class _FakeOpener:
                    def open(self, req, timeout=None):
                        captured_req["url"] = req.full_url
                        captured_req["headers"] = dict(req.header_items())
                        captured_req["timeout"] = timeout
                        return _FakeResp()

                with mock.patch("urllib.request.build_opener", return_value=_FakeOpener()):
                    res_direct = check_for_updates()
                self.assertTrue(res_direct["update_available"])
                self.assertEqual(captured_req["url"], "https://api.github.com/repos/mozap01/localcpa/releases/latest")
                self.assertEqual(captured_req["timeout"], 6.0)
                hdrs_low = {k.lower(): v for k, v in captured_req["headers"].items()}
                self.assertEqual(hdrs_low, {"accept": "application/vnd.github+json", "user-agent": "LocalCPA"})
            finally:
                srv.shutdown()
                srv.server_close()
                t.join(timeout=2)

    def test_desktop_launcher_dark_window_background(self) -> None:
        sys.path.insert(0, str(ROOT / "packaging"))
        try:
            import desktop_launcher  # type: ignore[import-not-found]
            self.assertEqual(desktop_launcher.WINDOW_BACKGROUND_COLOR, "#141615")
        finally:
            if str(ROOT / "packaging") in sys.path:
                sys.path.remove(str(ROOT / "packaging"))

    def test_commingled_account_skips_mixed_merchant_pack_categories(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ddir = Path(td)
            create_workspace("commingled-test", "Commingled Test", tax_year=2026, data_dir=ddir)
            ba = add_bank_account("commingled-test", account_code="1010", institution="Checking", kind="checking", data_dir=ddir)
            update_client_context("commingled-test", account_mix="commingled", data_dir=ddir)
            csv_data = (
                "Date,Description,Amount\n"
                "2026-10-01,STARBUCKS STORE 1234,-12.60\n"
                "2026-10-02,CHICK-FIL-A #0412,-14.20\n"
                "2026-10-03,AUTOZONE 6454,-85.00\n"
                "2026-10-04,DOMINION ENERGY BILLPAY,-210.00\n"
                "2026-10-05,GITHUB INC.,-12.00\n"
                "2026-10-06,AMAZON WEB SERVICES,-5.00\n"
            )
            res = import_bank_csv(
                "commingled-test",
                ba["id"],
                csv_data.encode("utf-8"),
                filename="commingled.csv",
                data_dir=ddir,
            )
            con = open_workspace_ledger("commingled-test", data_dir=ddir)
            try:
                rows = {
                    r["norm_payee"]: (r["suggestion_source"], r["target_account_code"])
                    for r in con.execute(
                        "SELECT bt.norm_payee, tr.suggestion_source, tr.target_account_code "
                        "FROM bank_txns bt JOIN txn_review tr ON tr.bank_txn_id = bt.id"
                    ).fetchall()
                }
            finally:
                con.close()
            self.assertEqual(len(rows), 6)
            # Mixed-use dining/auto/utilities MUST fall through to Local AI on commingled accounts
            for mixed in ("STARBUCKS", "CHICK-FIL-A", "AUTOZONE 6454", "DOMINION ENERGY BILLPAY"):
                matched = [v for k, v in rows.items() if mixed.split()[0] in k]
                self.assertTrue(matched, f"missing {mixed} in {rows}")
                self.assertNotEqual(matched[0][0], "merchant_pack", f"{mixed} should skip merchant_pack on commingled")
            # Unambiguous dev/cloud software still matches merchant_pack cleanly
            gh = [v for k, v in rows.items() if "GITHUB" in k]
            self.assertTrue(gh and gh[0][0] == "merchant_pack" and gh[0][1] == "6271", rows)


if __name__ == "__main__":
    unittest.main()
