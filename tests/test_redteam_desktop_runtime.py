"""
Red-team regression tests for Desktop Runtime, Native Save, and Local AI Hardening:
  - Windows WinForms STA marshaling (`InvokeRequired` + `System.Func[System.Object]`)
  - Concurrent `save_raw_bytes` lock (`busy=True` -> HTTP 409) & single `os.close(fd)`
  - Hardened `/api/desktop/save-file` (Content-Type, short-read, keepalive streaming, meta tag)
  - Custom GGUF auto-start preference round-trip & `custom:` tier_id recovery
  - Verified GGUF receipt cache (zero redundant re-hashing on relaunch) & `llama-server` stderr diagnostics
  - Ephemeral managed port discovery in `GET /api/llms` & uninitialized `/api/ledger/summary`
  - Custom `--data-dir` redaction in support reports, plain-English copy hygiene, & voice lock
"""
from __future__ import annotations

import hashlib
import http.client
import http.server
import importlib.util
import json
import os
import socket
import stat
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import local_cpa.web as web_mod
from local_cpa.local_llm_runtime import (
    MODEL_TIERS,
    HardwareProfile,
    LocalAIRuntimeManager,
    ModelTierSpec,
    recommend_tier,
)
from local_cpa.local_voice_runtime import LocalVoiceRuntimeManager
from local_cpa.net_guard import resolve_and_validate_ips
from local_cpa.setup_wizard import build_redacted_support_report, detect_cloud_sync_folder
from local_cpa.web import create_server

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_desktop_launcher():
    spec = importlib.util.spec_from_file_location(
        "desktop_launcher_redteam_mod",
        REPO_ROOT / "packaging" / "desktop_launcher.py",
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestRedTeamDesktopRuntime(unittest.TestCase):
    def test_concurrent_save_raw_bytes_returns_busy_and_releases_lock(self) -> None:
        launcher = _load_desktop_launcher()
        entered = threading.Event()
        release = threading.Event()
        token = "tok-concurrent-test"
        origin = "http://127.0.0.1:18742"

        with tempfile.TemporaryDirectory() as td:
            out1 = Path(td) / "first.zip"
            out2 = Path(td) / "second.zip"
            calls = []

            class _SlowWindow:
                def get_current_url(self) -> str:
                    return f"{origin}/"

                def create_file_dialog(self, *_a, **_kw):
                    calls.append(1)
                    if len(calls) == 1:
                        entered.set()
                        release.wait(timeout=5.0)
                        return str(out1)
                    return str(out2)

            api = launcher.DesktopBridgeApi(
                webview_mod=types.SimpleNamespace(SAVE_DIALOG=30),
                session_token=token,
                allowed_origin=origin,
            )
            api._attach_window(_SlowWindow())

            res1_box = {}

            def _t1() -> None:
                res1_box["res"] = api.save_raw_bytes("first.zip", b"ZIP1", token=token)

            t1 = threading.Thread(target=_t1)
            t1.start()
            self.assertTrue(entered.wait(timeout=3.0), "First dialog did not enter")

            # Second concurrent save MUST fail immediately with busy=True
            res_busy = api.save_raw_bytes("second.zip", b"ZIP2", token=token)
            self.assertFalse(res_busy["ok"])
            self.assertFalse(res_busy["saved"])
            self.assertTrue(res_busy.get("busy"))
            self.assertIn("already open", res_busy["error"])

            release.set()
            t1.join(timeout=3.0)
            self.assertTrue(res1_box["res"]["ok"])
            self.assertTrue(res1_box["res"]["saved"])
            self.assertEqual(out1.read_bytes(), b"ZIP1")

            # After first dialog closes, a subsequent save succeeds cleanly
            res3 = api.save_raw_bytes("second.zip", b"ZIP2", token=token)
            self.assertTrue(res3["ok"])
            self.assertTrue(res3["saved"])
            self.assertEqual(out2.read_bytes(), b"ZIP2")

    def test_write_private_file_does_not_double_close_fd_on_write_error(self) -> None:
        if os.name != "posix":
            self.skipTest("POSIX fd test only")
        launcher = _load_desktop_launcher()

        class _BoomFile:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def write(self, _data: bytes):
                raise OSError("simulated disk full")

        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "fail.bin"
            real_fd = os.open(str(dest), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                with mock.patch.object(launcher.os, "open", return_value=real_fd), \
                     mock.patch.object(launcher.os, "fdopen", return_value=_BoomFile()), \
                     mock.patch.object(launcher.os, "close") as m_close:
                    with self.assertRaises(OSError):
                        launcher._write_private_file(dest, b"payload")
                    # Because os.fdopen succeeded, _write_private_file must NOT manually call os.close(fd)
                    m_close.assert_not_called()
            finally:
                os.close(real_fd)

            # When os.fdopen itself fails, os.close(fd) MUST be called exactly once
            real_fd2 = os.open(str(dest), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with mock.patch.object(launcher.os, "open", return_value=real_fd2), \
                 mock.patch.object(launcher.os, "fdopen", side_effect=OSError("fdopen failed")), \
                 mock.patch.object(launcher.os, "close", wraps=os.close) as m_close2:
                with self.assertRaises(OSError):
                    launcher._write_private_file(dest, b"payload")
                m_close2.assert_called_once_with(real_fd2)

    def test_windows_winforms_sta_marshaling_invokes_ui_thread_and_propagates_errors(self) -> None:
        launcher = _load_desktop_launcher()
        token = "tok-winforms-sta"
        origin = "http://127.0.0.1:18742"
        invoked_log = []

        class _FakeFuncGeneric:
            def __getitem__(self, _item):
                return lambda fn: fn

        fake_system = types.SimpleNamespace(Func=_FakeFuncGeneric(), Object=object)

        class _FakeForm:
            InvokeRequired = True

            def Invoke(self, delegate):
                invoked_log.append("Invoke")
                return delegate()

        fake_winforms = types.SimpleNamespace(
            BrowserView=types.SimpleNamespace(instances={"win-uid-1": _FakeForm()})
        )

        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "win_saved.xlsx"

            class _WinWindow:
                uid = "win-uid-1"

                def __init__(self, should_raise: bool = False) -> None:
                    self.should_raise = should_raise

                def get_current_url(self) -> str:
                    return f"{origin}/"

                def create_file_dialog(self, *_a, **_kw):
                    if self.should_raise:
                        raise RuntimeError("STA dialog boom")
                    return (str(dest),)

            api = launcher.DesktopBridgeApi(
                webview_mod=types.SimpleNamespace(SAVE_DIALOG=30),
                session_token=token,
                allowed_origin=origin,
            )
            api._attach_window(_WinWindow(should_raise=False))

            real_import = launcher.importlib.import_module

            def _fake_import(name: str, *args, **kwargs):
                if name == "webview.platforms.winforms":
                    return fake_winforms
                if name == "System":
                    return fake_system
                return real_import(name, *args, **kwargs)

            with mock.patch.object(launcher.sys, "platform", "win32"), \
                 mock.patch.object(launcher.importlib, "import_module", side_effect=_fake_import):
                res = api.save_raw_bytes("win_saved.xlsx", b"XLSXDATA", token=token)
                self.assertTrue(res["ok"])
                self.assertTrue(res["saved"])
                self.assertEqual(invoked_log, ["Invoke"])
                self.assertEqual(dest.read_bytes(), b"XLSXDATA")

                # Real exception inside STA delegate propagates cleanly instead of silently cancelling!
                api._attach_window(_WinWindow(should_raise=True))
                res_err = api.save_raw_bytes("win_saved.xlsx", b"XLSXDATA", token=token)
                self.assertFalse(res_err["ok"])
                self.assertFalse(res_err["saved"])
                self.assertIn("STA dialog boom", res_err["error"])

    def test_web_native_save_endpoint_hardening_meta_tag_and_keepalive_stream(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ddir = Path(td)
            srv = create_server(host="127.0.0.1", port=0, data_dir=ddir, ledger_path=ddir / "ledger.sqlite")
            port = srv.server_address[1]
            thread = threading.Thread(target=srv.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{port}"
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

                # 1. Browser mode: GET / injects local-cpa-native-window="0"
                with opener.open(f"{base}/") as r:
                    html_browser = r.read().decode("utf-8")
                self.assertIn('<meta name="local-cpa-native-window" content="0" />', html_browser)

                # 2. Native window mode: GET / injects local-cpa-native-window="1"
                saved_calls = []

                def _ok_handler(filename: str, raw: bytes, tok: str):
                    saved_calls.append((filename, raw, tok))
                    return {"ok": True, "saved": True, "filename": filename, "bytes": len(raw)}

                srv.native_save_handler = _ok_handler
                with opener.open(f"{base}/") as r:
                    html_native = r.read().decode("utf-8")
                self.assertIn('<meta name="local-cpa-native-window" content="1" />', html_native)

                # 3. Wrong Content-Type -> HTTP 415
                req_415 = urllib.request.Request(
                    f"{base}/api/desktop/save-file?filename=test.csv",
                    data=b"a,b\n1,2\n",
                    headers={
                        "X-LocalCPA-Token": srv.session_token,
                        "Origin": base,
                        "Content-Type": "application/json",
                    },
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_415:
                    opener.open(req_415)
                self.assertEqual(ctx_415.exception.code, 415)
                ctx_415.exception.close()

                # 4. Valid save -> HTTP 200
                req_ok = urllib.request.Request(
                    f"{base}/api/desktop/save-file?filename=test.csv",
                    data=b"a,b\n1,2\n",
                    headers={
                        "X-LocalCPA-Token": srv.session_token,
                        "Origin": base,
                        "Content-Type": "application/octet-stream",
                    },
                    method="POST",
                )
                with opener.open(req_ok) as r:
                    body_ok = json.loads(r.read().decode("utf-8"))
                self.assertTrue(body_ok["ok"])
                self.assertTrue(body_ok["saved"])
                self.assertEqual(len(saved_calls), 1)
                self.assertEqual(saved_calls[0][1], b"a,b\n1,2\n")

                # 5. Truncated short read -> HTTP 400
                with socket.create_connection(("127.0.0.1", port), timeout=5.0) as sock:
                    raw_req = (
                        f"POST /api/desktop/save-file?filename=short.bin HTTP/1.1\r\n"
                        f"Host: 127.0.0.1:{port}\r\n"
                        f"Origin: {base}\r\n"
                        f"X-LocalCPA-Token: {srv.session_token}\r\n"
                        f"Content-Type: application/octet-stream\r\n"
                        f"Content-Length: 100\r\n"
                        f"Connection: close\r\n\r\n"
                        f"only10byte"
                    ).encode("ascii")
                    sock.sendall(raw_req)
                    sock.shutdown(socket.SHUT_WR)
                    resp_chunks = []
                    while True:
                        chunk = sock.recv(4096)
                        if not chunk:
                            break
                        resp_chunks.append(chunk)
                    raw_resp = b"".join(resp_chunks).decode("utf-8", errors="replace")
                self.assertIn("400", raw_resp.splitlines()[0])
                self.assertIn("short read", raw_resp.lower())

                # 6. Busy handler -> HTTP 409 Conflict
                srv.native_save_handler = lambda _f, _b, _t: {
                    "ok": False,
                    "saved": False,
                    "busy": True,
                    "error": "A Save dialog is already open.",
                }
                req_409 = urllib.request.Request(
                    f"{base}/api/desktop/save-file?filename=dup.csv",
                    data=b"abc",
                    headers={
                        "X-LocalCPA-Token": srv.session_token,
                        "Origin": base,
                        "Content-Type": "application/octet-stream",
                    },
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_409:
                    opener.open(req_409)
                self.assertEqual(ctx_409.exception.code, 409)
                ctx_409.exception.close()

                # 7. Slow Save dialog streams leading JSON space keepalives and resolves to valid JSON
                def _slow_handler(filename: str, raw: bytes, _tok: str):
                    time.sleep(0.18)
                    return {"ok": True, "saved": True, "filename": filename, "bytes": len(raw)}

                srv.native_save_handler = _slow_handler
                with mock.patch.object(web_mod, "_DESKTOP_SAVE_KEEPALIVE_SEC", 0.05):
                    req_slow = urllib.request.Request(
                        f"{base}/api/desktop/save-file?filename=slow.zip",
                        data=b"PK\x03\x04",
                        headers={
                            "X-LocalCPA-Token": srv.session_token,
                            "Origin": base,
                            "Content-Type": "application/octet-stream",
                        },
                        method="POST",
                    )
                    with opener.open(req_slow) as r:
                        raw_body = r.read()
                self.assertTrue(raw_body.startswith(b" "), f"Expected leading keepalive spaces, got {raw_body!r}")
                parsed_slow = json.loads(raw_body.decode("utf-8"))
                self.assertTrue(parsed_slow["ok"])
                self.assertTrue(parsed_slow["saved"])
                self.assertEqual(parsed_slow["filename"], "slow.zip")
            finally:
                srv.shutdown()
                srv.server_close()
                thread.join(timeout=3.0)

    def test_ephemeral_managed_port_discovered_in_api_llms_and_ledger_summary_uninitialized(self) -> None:
        class _FakeLlamaHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a):
                return

            def do_GET(self):  # noqa: N802
                if self.path == "/health":
                    body = b'{"status":"ok"}'
                elif self.path == "/v1/models":
                    body = b'{"data":[{"id":"localcpa"}]}'
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        llama_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _FakeLlamaHandler)
        ephemeral_port = llama_srv.server_address[1]
        lt = threading.Thread(target=llama_srv.serve_forever, daemon=True)
        lt.start()

        with tempfile.TemporaryDirectory() as td:
            ddir = Path(td)
            srv = create_server(host="127.0.0.1", port=0, data_dir=ddir, ledger_path=ddir / "ledger.sqlite")
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                base = f"http://127.0.0.1:{port}"
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                headers = {"X-LocalCPA-Token": srv.session_token}

                # 1. /api/ledger/summary before init -> 200 initialized=False (no 404 console noise!)
                req_sum = urllib.request.Request(f"{base}/api/ledger/summary", headers=headers)
                with opener.open(req_sum) as r:
                    self.assertEqual(r.status, 200)
                    summary = json.loads(r.read().decode("utf-8"))
                self.assertFalse(summary["initialized"])
                self.assertIsNone(summary["chain"])
                self.assertIsNone(summary["trial_balance"])

                # 2. /api/llms prepends managed ephemeral port when running
                ephemeral_url = f"http://127.0.0.1:{ephemeral_port}/v1"
                with mock.patch.object(
                    srv.local_llm_manager,
                    "get_status",
                    return_value={
                        "state": "running",
                        "base_url": ephemeral_url,
                        "active_model": "LocalCPA Assistant (Standard)",
                    },
                ):
                    req_llms = urllib.request.Request(f"{base}/api/llms", headers=headers)
                    with opener.open(req_llms) as r:
                        data = json.loads(r.read().decode("utf-8"))
                eps = data["endpoints"]
                self.assertGreaterEqual(len(eps), 1)
                self.assertEqual(eps[0]["base_url"], ephemeral_url)
                self.assertIn("localcpa", eps[0]["models"])
            finally:
                srv.shutdown()
                srv.server_close()
                t.join(timeout=3.0)
                llama_srv.shutdown()
                llama_srv.server_close()
                lt.join(timeout=3.0)

    def test_custom_gguf_autostart_pref_roundtrip_and_custom_prefix_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ddir = Path(td)
            mgr = LocalAIRuntimeManager(data_dir=ddir)
            mgr.models_dir.mkdir(parents=True, exist_ok=True)
            mgr.runtime_dir.mkdir(parents=True, exist_ok=True)
            custom_gguf = mgr.models_dir / "my-firm-model.gguf"
            custom_gguf.write_bytes(b"GGUF-CUSTOM-PAYLOAD")
            fake_bin = mgr.runtime_dir / "llama-server"
            fake_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            if os.name == "posix":
                os.chmod(fake_bin, 0o755)

            class _FakeProc:
                returncode = None

                def poll(self):
                    return None

                def terminate(self):
                    self.returncode = 0

                def wait(self, timeout=None):
                    return 0

            with mock.patch("local_cpa.local_llm_runtime.find_llama_server_binary", return_value=fake_bin), \
                 mock.patch("local_cpa.local_llm_runtime.find_free_loopback_port", return_value=19991), \
                 mock.patch("local_cpa.local_llm_runtime.subprocess.Popen", return_value=_FakeProc()), \
                 mock.patch.object(mgr, "_health_check", return_value=True):
                res = mgr.enable_async(custom_filename="my-firm-model.gguf", consent_download=True)
                self.assertTrue(res["ok"])
                assert mgr._worker is not None
                mgr._worker.join(timeout=5.0)

                st = mgr.get_status()
                self.assertEqual(st["state"], "running")
                pref = mgr._read_pref()
                self.assertIsNotNone(pref)
                assert pref is not None
                self.assertTrue(pref["auto_start"])
                self.assertEqual(pref["tier_id"], "")
                self.assertEqual(pref["custom_filename"], "my-firm-model.gguf")
                # _cancel must be cleared after internal stop(keep_state=True)
                self.assertFalse(mgr._cancel.is_set())

                # Defensively passing tier_id="custom:my-firm-model.gguf" must also succeed!
                mgr.stop()
                res2 = mgr.enable_async(tier_id="custom:my-firm-model.gguf", consent_download=True)
                self.assertTrue(res2["ok"])
                assert mgr._worker is not None
                mgr._worker.join(timeout=5.0)
                self.assertEqual(mgr.get_status()["state"], "running")
                mgr.stop()

    def test_verified_gguf_receipt_skips_rehash_and_captures_server_stderr(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ddir = Path(td)
            mgr = LocalAIRuntimeManager(data_dir=ddir)
            mgr.models_dir.mkdir(parents=True, exist_ok=True)
            mgr.runtime_dir.mkdir(parents=True, exist_ok=True)

            payload = b"GGUF-VERIFIED-MODEL-BYTES" * 100
            digest = hashlib.sha256(payload).hexdigest()
            model_file = mgr.models_dir / "verified-test.gguf"
            model_file.write_bytes(payload)

            spec = ModelTierSpec(
                tier_id="tier_test",
                display_name="LocalCPA Assistant (Test)",
                plain_english_label="Test",
                repo_id="mzeidan/test",
                filename="verified-test.gguf",
                size_bytes=len(payload),
                min_ram_gb=8,
                min_vram_gb=0,
                ctx_size=4096,
                parallel_slots=1,
                expected_sha256=digest,
            )

            # First check hashes ONCE and writes 0600 receipt
            with mock.patch("local_cpa.local_llm_runtime._sha256_file", return_value=digest) as m_hash:
                self.assertTrue(mgr._is_model_verified(model_file, digest))
                self.assertEqual(m_hash.call_count, 1)
                self.assertTrue(mgr._verified_path.is_file())
                if os.name == "posix":
                    self.assertEqual(stat.S_IMODE(mgr._verified_path.stat().st_mode), 0o600)

                # Second check (relaunch) skips _sha256_file completely!
                self.assertTrue(mgr._is_model_verified(model_file, digest))
                self.assertEqual(m_hash.call_count, 1)

            # Mutating the file invalidates receipt and triggers re-hash -> False
            model_file.write_bytes(payload + b"TAMPERED")
            self.assertFalse(mgr._is_model_verified(model_file, digest))

            # Early exit captures llama-server stderr and produces plain-English OOM diagnostic
            model_file.write_bytes(payload)
            fake_bin = mgr.runtime_dir / "llama-server"
            fake_bin.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
            if os.name == "posix":
                os.chmod(fake_bin, 0o755)

            def _oom_popen(_cmd, **kwargs):
                stderr_f = kwargs.get("stderr")
                if stderr_f is not None and hasattr(stderr_f, "write"):
                    stderr_f.write(b"ggml_cuda_op_mul_mat: CUDA out of memory\n")
                    stderr_f.flush()

                class _DeadProc:
                    returncode = 1

                    def poll(self):
                        return 1

                return _DeadProc()

            with mock.patch("local_cpa.local_llm_runtime.find_llama_server_binary", return_value=fake_bin), \
                 mock.patch("local_cpa.local_llm_runtime.find_free_loopback_port", return_value=19992), \
                 mock.patch("local_cpa.local_llm_runtime.subprocess.Popen", side_effect=_oom_popen):
                mgr._run_enable_worker(spec, None, None, 0, True)
            st = mgr.get_status()
            self.assertEqual(st["state"], "error")
            self.assertIn("enough free memory", str(st["message"]).lower())

    def test_custom_data_dir_redaction_plain_english_copy_and_voice_lock(self) -> None:
        # 1. Custom --data-dir outside $HOME never leaks firm/client folder name
        rep_custom = build_redacted_support_report(
            {
                "version": "0.6.5",
                "platform": "macOS",
                "python": "3.13.0",
                "frozen_binary": False,
                "data_dir": "/Volumes/ClientVault/SmithFamilyTrust2026",
                "cloud_sync_warning": None,
                "pdf_intake_installed": True,
                "pdf_rag_installed": False,
                "claude_desktop": {},
                "local_llms": [],
            }
        )
        self.assertNotIn("SmithFamilyTrust2026", rep_custom)
        self.assertNotIn("ClientVault", rep_custom)
        self.assertIn("Data Dir: <CUSTOM_DATA_DIR>", rep_custom)

        # Default data dir under $HOME preserves <HOME>/.local-cpa
        rep_default = build_redacted_support_report(
            {
                "version": "0.6.5",
                "data_dir": str(Path.home() / ".local-cpa"),
            }
        )
        self.assertIn("Data Dir: <HOME>/.local-cpa", rep_default)

        # Cloud-sync warning stays plain English
        warn = detect_cloud_sync_folder(Path("/Users/alice/OneDrive/Documents/.local-cpa"))
        self.assertIsNotNone(warn)
        assert warn is not None
        self.assertIn("OneDrive", warn)
        self.assertNotIn("CLOUD_SYNC_WARNING", warn)

        # 2. MODEL_TIERS & recommend_tier have zero internal eval scores / model jargon
        forbidden_tokens = ("295/336", "318/336", "321/336", "324/336", "MessyDocs", "TaxBench", "Muse-Glimmer", "18B MoE", "Compact 4B")
        for tier in MODEL_TIERS:
            for tok in forbidden_tokens:
                self.assertNotIn(tok, tier.display_name)
                self.assertNotIn(tok, tier.plain_english_label)
        for ram in (8.0, 16.0, 32.0, 64.0):
            hw = HardwareProfile(
                os_name="darwin",
                arch="arm64",
                total_ram_gb=ram,
                free_disk_gb=200.0,
                is_apple_silicon=True,
                nvidia_gpu_name=None,
                nvidia_vram_gb=0.0,
            )
            rec = recommend_tier(hw)
            for tok in forbidden_tokens:
                self.assertNotIn(tok, rec.reason_plain_english)

        # 3. net_guard error is plain English
        with self.assertRaises(ValueError) as ctx:
            resolve_and_validate_ips("https://api.openai.com/v1")
        self.assertIn("Privacy guard blocked 'api.openai.com'", str(ctx.exception))
        self.assertIn("running on this computer", str(ctx.exception))

        # 4. LocalVoiceRuntimeManager.remove_downloads() acquires self._lock and cleans dirs
        with tempfile.TemporaryDirectory() as td:
            vmgr = LocalVoiceRuntimeManager(data_dir=Path(td))
            vmgr.models_dir.mkdir(parents=True, exist_ok=True)
            (vmgr.models_dir / "dummy.gguf").write_bytes(b"123")
            res = vmgr.remove_downloads()
            self.assertTrue(res["ok"])
            self.assertEqual(res["state"], "idle")
            self.assertFalse(vmgr.models_dir.exists())

    def test_macos_loopback_mic_permission_guard_strict_origin_and_type(self) -> None:
        dl = _load_desktop_launcher()
        fn = dl._should_grant_loopback_mic_permission
        # Exact loopback HTTP origin + microphone -> grant
        self.assertTrue(fn("http", "127.0.0.1", 8742, 1, allowed_host="127.0.0.1", allowed_port=8742))
        # Wrong port, wrong host, wrong protocol, or camera/both -> deny
        self.assertFalse(fn("http", "127.0.0.1", 8743, 1, allowed_host="127.0.0.1", allowed_port=8742))
        self.assertFalse(fn("http", "evil.example", 8742, 1, allowed_host="127.0.0.1", allowed_port=8742))
        self.assertFalse(fn("https", "127.0.0.1", 8742, 1, allowed_host="127.0.0.1", allowed_port=8742))
        self.assertFalse(fn("http", "127.0.0.1", 8742, 0, allowed_host="127.0.0.1", allowed_port=8742))
        self.assertFalse(fn("http", "127.0.0.1", 8742, 2, allowed_host="127.0.0.1", allowed_port=8742))


if __name__ == "__main__":
    unittest.main()
