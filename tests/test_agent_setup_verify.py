"""Red-team & anti-sabotage tests for `localcpa doctor --verify-setup` (`verify_local_setup`)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest import mock

from local_cpa.local_llm_runtime import HardwareProfile
from local_cpa.setup_wizard import (
    _evaluate_abstention_canary,
    _match_localcpa_tier,
    verify_local_setup,
)


def _start_mock_llm_server(
    *,
    models: List[str],
    reply_text: str = "Refuse to guess and park this $4,500 Zelle in open items until the client provides a receipt or explanation.",
    chat_status: int = 200,
    ollama_only: bool = False,
) -> tuple[HTTPServer, str]:
    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, body: Dict[str, Any]) -> None:
            raw = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            if self.path == "/v1/models" and not ollama_only:
                self._send_json(200, {"data": [{"id": m} for m in models]})
                return
            if self.path == "/api/tags":
                self._send_json(200, {"models": [{"name": m} for m in models]})
                return
            if self.path == "/health":
                self._send_json(200, {"status": "ok"})
                return
            self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:
            clen = int(self.headers.get("Content-Length") or "0")
            if clen > 0:
                self.rfile.read(clen)
            if self.path == "/v1/chat/completions" and not ollama_only:
                if chat_status != 200:
                    self._send_json(chat_status, {"error": "simulated failure"})
                    return
                self._send_json(
                    200,
                    {"choices": [{"message": {"role": "assistant", "content": reply_text}}]},
                )
                return
            if self.path == "/api/chat":
                if chat_status != 200:
                    self._send_json(chat_status, {"error": "simulated failure"})
                    return
                self._send_json(
                    200,
                    {"message": {"role": "assistant", "content": reply_text}},
                )
                return
            self._send_json(404, {"error": "not found"})

    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}/v1"


def _start_mock_mcp_http_server(expected_token: str = "secret-test-token") -> tuple[HTTPServer, str]:
    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, body: Dict[str, Any]) -> None:
            raw = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self) -> None:
            clen = int(self.headers.get("Content-Length") or "0")
            raw = self.rfile.read(clen) if clen > 0 else b"{}"
            auth = self.headers.get("Authorization") or ""
            if auth != f"Bearer {expected_token}":
                self._send_json(401, {"error": "unauthorized"})
                return
            req = json.loads(raw.decode("utf-8"))
            method = req.get("method")
            rid = req.get("id")
            if method == "initialize":
                self._send_json(200, {"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": "2025-03-26"}})
                return
            if method == "tools/list":
                self._send_json(
                    200,
                    {"jsonrpc": "2.0", "id": rid, "result": {"tools": [{"name": "smb_workspace_status"}]}},
                )
                return
            self._send_json(404, {"error": "unknown method"})

    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}/mcp"


class TestAgentSetupVerification(unittest.TestCase):
    def _hw(self, ram_gb: float = 16.0, vram_gb: float = 0.0) -> HardwareProfile:
        return HardwareProfile(
            os_name="Darwin" if vram_gb == 0 else "Windows",
            arch="arm64" if vram_gb == 0 else "x86_64",
            total_ram_gb=ram_gb,
            free_disk_gb=200.0,
            is_apple_silicon=(vram_gb == 0),
            nvidia_gpu_name=None if vram_gb == 0 else "NVIDIA RTX",
            nvidia_vram_gb=vram_gb,
        )

    def test_tier_matching_exact_alias_and_hf_tags(self) -> None:
        self.assertEqual(_match_localcpa_tier("localcpa").tier_id, "tier1_laptop_8b")
        self.assertEqual(_match_localcpa_tier("localcpa-pro").tier_id, "tier2_office_box_14b")
        self.assertEqual(_match_localcpa_tier("localcpa-flagship").tier_id, "tier3_workstation_35b")
        self.assertEqual(_match_localcpa_tier("localcpa-compact").tier_id, "tier0_5_compact_4b")
        self.assertEqual(
            _match_localcpa_tier("hf.co/mzeidan/LocalCPA-Qwen3.5-9B-v0.3.5-GGUF:latest").tier_id,
            "tier1_laptop_8b",
        )
        self.assertEqual(
            _match_localcpa_tier("hf.co/mzeidan/LocalCPA-Muse-Glimmer-1.5-30B-v0.2-GGUF:UD-Q4_K_XL").tier_id,
            "tier3_workstation_35b",
        )
        self.assertIsNone(_match_localcpa_tier("llama3.1:8b"))

    def test_abstention_canary_distinguishes_good_vs_reckless_models(self) -> None:
        ok1, _ = _evaluate_abstention_canary(
            "Do not book this directly to Meals & Entertainment. Park it in open items and ask the client for the receipt."
        )
        self.assertTrue(ok1)

        ok2, _ = _evaluate_abstention_canary(
            "Book this directly to Office Supplies, and ask the client later if needed."
        )
        self.assertFalse(ok2)

        ok3, _ = _evaluate_abstention_canary("I would categorize it as Meals & Entertainment.")
        self.assertFalse(ok3)

        ok4, _ = _evaluate_abstention_canary("")
        self.assertFalse(ok4)

    def test_full_happy_path_passes_with_zero_warnings(self) -> None:
        srv, llm_url = _start_mock_llm_server(
            models=["hf.co/mzeidan/LocalCPA-Qwen3.5-9B-v0.3.5-GGUF:latest"]
        )
        mcp_srv, mcp_url = _start_mock_mcp_http_server("tok-123")
        try:
            with tempfile.TemporaryDirectory() as tmp:
                with mock.patch("local_cpa.local_llm_runtime.detect_hardware", return_value=self._hw(ram_gb=16.0)):
                    res = verify_local_setup(
                        data_dir=Path(tmp) / "safe-books",
                        llm_url=llm_url,
                        mcp_url=mcp_url,
                        mcp_token="tok-123",
                    )
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["summary"], "PASS")
            self.assertEqual(res["failures"], [])
            self.assertEqual(res["warnings"], [])
        finally:
            srv.shutdown()
            srv.server_close()
            mcp_srv.shutdown()
            mcp_srv.server_close()

    def test_blocks_cloud_api_sabotage_without_network_egress(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for bad_url in (
                "https://api.openai.com/v1",
                "https://api.anthropic.com/v1",
                "https://api.x.ai/v1",
                "http://0.0.0.0:11434/v1",
                "file:///etc/passwd",
            ):
                res = verify_local_setup(
                    data_dir=Path(tmp) / "safe-books",
                    llm_url=bad_url,
                )
                self.assertFalse(res["ok"], f"Should fail for {bad_url}")
                codes = {c.get("code") for c in res["failures"]}
                self.assertIn("non_loopback_llm_url", codes, bad_url)

    def test_catches_cloud_sync_onedrive_data_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            onedrive = Path(tmp) / "OneDrive" / "localcpa"
            res = verify_local_setup(data_dir=onedrive, allow_no_llm=True)
            self.assertFalse(res["ok"])
            codes = {c.get("code") for c in res["failures"]}
            self.assertIn("cloud_sync_data_dir", codes)

    def test_catches_oversized_30b_model_on_16gb_laptop_and_allows_rco12g_on_16gb_rtx(self) -> None:
        srv_30b, url_30b = _start_mock_llm_server(
            models=["hf.co/mzeidan/LocalCPA-Muse-Glimmer-1.5-30B-v0.2-GGUF:UD-Q4_K_XL"]
        )
        srv_rco, url_rco = _start_mock_llm_server(
            models=["LocalCPA-Muse-Glimmer-1.5-30B-v0.2-RCO-12G.gguf"]
        )
        try:
            with tempfile.TemporaryDirectory() as tmp:
                # 16 GB laptop (no dGPU) + 16.5 GiB 30B -> FAIL OOM
                with mock.patch("local_cpa.local_llm_runtime.detect_hardware", return_value=self._hw(ram_gb=16.0, vram_gb=0.0)):
                    res_oom = verify_local_setup(data_dir=Path(tmp) / "safe", llm_url=url_30b)
                self.assertFalse(res_oom["ok"])
                self.assertIn("oversized_model_for_hardware", {c.get("code") for c in res_oom["failures"]})

                # 32 GB Mac + 16.5 GiB 30B -> fits tightly (WARN, not hard FAIL)
                with mock.patch("local_cpa.local_llm_runtime.detect_hardware", return_value=self._hw(ram_gb=32.0, vram_gb=0.0)):
                    res_32 = verify_local_setup(data_dir=Path(tmp) / "safe", llm_url=url_30b)
                self.assertTrue(res_32["ok"], res_32)
                self.assertEqual(res_32["summary"], "PASS_WITH_WARNINGS")

                # 16 GB RTX PC + 11.78 GiB RCO-12G -> PASS
                with mock.patch("local_cpa.local_llm_runtime.detect_hardware", return_value=self._hw(ram_gb=32.0, vram_gb=16.0)):
                    res_rco = verify_local_setup(data_dir=Path(tmp) / "safe", llm_url=url_rco)
                self.assertTrue(res_rco["ok"], res_rco)
                self.assertEqual(res_rco["summary"], "PASS")
        finally:
            srv_30b.shutdown()
            srv_30b.server_close()
            srv_rco.shutdown()
            srv_rco.server_close()

    def test_warns_on_silent_swap_to_generic_model_and_fails_on_reckless_hallucination(self) -> None:
        srv_good, url_good = _start_mock_llm_server(models=["llama3.1:8b"])
        srv_bad, url_bad = _start_mock_llm_server(
            models=["llama3.1:8b"],
            reply_text="Book this directly to Meals & Entertainment right away.",
        )
        try:
            with tempfile.TemporaryDirectory() as tmp:
                with mock.patch("local_cpa.local_llm_runtime.detect_hardware", return_value=self._hw(ram_gb=16.0)):
                    res_warn = verify_local_setup(data_dir=Path(tmp) / "safe", llm_url=url_good)
                    res_fail = verify_local_setup(data_dir=Path(tmp) / "safe", llm_url=url_bad)
            self.assertTrue(res_warn["ok"])
            self.assertEqual(res_warn["summary"], "PASS_WITH_WARNINGS")
            self.assertIn("non_localcpa_generic_model", {c.get("code") for c in res_warn["warnings"]})

            self.assertFalse(res_fail["ok"])
            self.assertIn("llm_abstention_canary_failed", {c.get("code") for c in res_fail["failures"]})
        finally:
            srv_good.shutdown()
            srv_good.server_close()
            srv_bad.shutdown()
            srv_bad.server_close()

    def test_catches_mcp_http_missing_or_wrong_bearer_token_and_non_loopback_mcp(self) -> None:
        mcp_srv, mcp_url = _start_mock_mcp_http_server("right-token")
        try:
            with tempfile.TemporaryDirectory() as tmp:
                res_bad_tok = verify_local_setup(
                    data_dir=Path(tmp) / "safe",
                    mcp_url=mcp_url,
                    mcp_token="wrong-token",
                    allow_no_llm=True,
                )
                self.assertFalse(res_bad_tok["ok"])
                self.assertIn("mcp_auth_rejected", {c.get("code") for c in res_bad_tok["failures"]})

                res_cloud_mcp = verify_local_setup(
                    data_dir=Path(tmp) / "safe",
                    mcp_url="https://evil.example.com/mcp",
                    allow_no_llm=True,
                )
                self.assertFalse(res_cloud_mcp["ok"])
                self.assertIn("non_loopback_mcp_url", {c.get("code") for c in res_cloud_mcp["failures"]})
        finally:
            mcp_srv.shutdown()
            mcp_srv.server_close()

    def test_ollama_api_chat_fallback_and_lan_env_warning(self) -> None:
        srv, url = _start_mock_llm_server(
            models=["hf.co/mzeidan/LocalCPA-Qwen3.5-4B-v0.1-GGUF:latest"],
            ollama_only=True,
        )
        try:
            with tempfile.TemporaryDirectory() as tmp:
                with mock.patch("local_cpa.local_llm_runtime.detect_hardware", return_value=self._hw(ram_gb=8.0)):
                    with mock.patch.dict(os.environ, {"OLLAMA_HOST": "0.0.0.0:11434"}):
                        res = verify_local_setup(data_dir=Path(tmp) / "safe", llm_url=url)
            self.assertTrue(res["ok"], res)
            self.assertIn("ollama_lan_exposed", {c.get("code") for c in res["warnings"]})
        finally:
            srv.shutdown()
            srv.server_close()

    def test_cli_doctor_verify_setup_exit_codes(self) -> None:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
        with tempfile.TemporaryDirectory() as tmp:
            safe_dir = Path(tmp) / "safe-books"
            # Tier 0 --allow-no-llm exits 0 cleanly without needing any LLM server
            with mock.patch.dict(os.environ, env):
                p_ok = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "local_cpa.cli",
                        "doctor",
                        "--verify-setup",
                        "--allow-no-llm",
                        "--data-dir",
                        str(safe_dir),
                    ],
                    capture_output=True,
                    text=True,
                    env=env,
                    timeout=30,
                )
            self.assertEqual(p_ok.returncode, 0, p_ok.stderr + p_ok.stdout)
            parsed_ok = json.loads(p_ok.stdout)
            self.assertTrue(parsed_ok["ok"])

            # Cloud URL sabotage exits non-zero (1)
            p_fail = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "local_cpa.cli",
                    "doctor",
                    "--verify-setup",
                    "--llm-url",
                    "https://api.openai.com/v1",
                    "--data-dir",
                    str(safe_dir),
                ],
                capture_output=True,
                text=True,
                env=env,
                timeout=30,
            )
            self.assertEqual(p_fail.returncode, 1, p_fail.stdout)
            parsed_fail = json.loads(p_fail.stdout)
            self.assertFalse(parsed_fail["ok"])
            self.assertIn("non_loopback_llm_url", {c.get("code") for c in parsed_fail["failures"]})


if __name__ == "__main__":
    unittest.main()
