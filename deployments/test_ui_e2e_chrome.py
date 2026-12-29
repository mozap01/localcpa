#!/usr/bin/env python3
"""Permanent zero-dependency headless Chrome E2E verification suite for LocalCPA Web UI.

Boots a real `local_cpa.web.create_server` on an ephemeral `127.0.0.1` port with an
isolated temporary `data_dir` and a verifiable mock `srv.native_save_handler`, then
drives local Google Chrome via pure-stdlib Chrome DevTools Protocol (RFC 6455
WebSocket) through all 5 critical user journeys:

  1. Fresh Launch (0 workspaces) across 4 viewports (1024x600, 1280x720, 1440x900,
     390x844) in light + dark themes: 0 JS exceptions, 0 console errors, 0 CSP
     violations, 0 unexpected 4xx/5xx HTTP errors, 0px overflow, single-row topbar
     at >=1024px, both welcome CTAs above fold at 1024x600 & 1280x720, and
     `<meta name="local-cpa-native-window" content="1">` present.
  2. Sample Client (`Apex Plumbing Demo`) full Agent View flow: zero visible
     `"127.0.0.1"` text in `#agent-shell`, expandable `details.decision-details`
     without clipping `SOURCE` text, Approve / Owner Draw / Transfer / Ask Client
     (Escape + backdrop close + submit) / Post Ready, all Right-Pane Report tabs +
     GL drill-down modal (open + Escape close), and Year-End Binder `.zip` + Excel
     `.xlsx` native-save downloads with `PK\\x03\\x04` magic bytes & verified token.
  3. Tie-Out Variance Honesty & Cross-Client State Isolation: create `RedTeam Bakery
     LLC`, import a tied `$0.00` Chase CSV, then import a Chase CSV with an
     intentional `$1.00` closing-balance variance (verify `#agent-tieout-pill` does
     NOT claim `"Exact $0.00 Tie-Out"`), then switch back to `Apex Plumbing & Drain
     LLC` and assert `#ag-opening`/`#ag-closing` are cleared and prior import banner
     does not leak.
  4. Setup & Connections Modal: `#setup-bundle-include-voice` unchecked by default,
     `Enable Private Offline AI` button visible, Tab 2 `#setup-claude-desktop-details`
     collapsed when Claude Desktop is not installed, `Copy Prompt for Your AI Agent`,
     Support Diagnostics expand, and Escape close.
  5. Classic View & All 7 Tabs: Dark Mode + Classic View via `⋯` menu, click through
     all 7 Classic tabs (`Firm`, `Review`, `Reconcile`, `Reports`, `Tax`, `Ask`,
     `Advanced` including `Manual / GASB Ledger` & `Hybrid Standards RAG`) with 0 JS
     errors, 0 CSP violations, 0 unexpected 4xx/5xx HTTP errors, and 0px overflow.

Zero third-party dependencies (pure Python 3.10+ stdlib + local Google Chrome).
"""

from __future__ import annotations

import argparse
import base64
import dataclasses
import hmac
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from local_cpa.web import create_server  # noqa: E402

FRESH_VIEWPORTS: list[tuple[int, int]] = [
    (1024, 600),
    (1280, 720),
    (1440, 900),
    (390, 844),
]

CHROME_CANDIDATES: list[str] = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Google Chrome Canary.app/Contents/MacOS/Google Chrome Canary",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
]

CHROME_PATH_BINS: list[str] = [
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "chrome",
]

ZIP_MAGIC = b"PK\x03\x04"

CSP_HOOK_JS = """
(() => {
  window.__e2eCspViolations = window.__e2eCspViolations || [];
  document.addEventListener('securitypolicyviolation', (e) => {
    const dir = e.violatedDirective || e.effectiveDirective || 'csp';
    const uri = e.blockedURI || 'inline';
    window.__e2eCspViolations.push(`${dir}: ${uri}`);
  });
})();
"""


def find_chrome_binary(override: str = "") -> str:
    """Locate a local Google Chrome / Chromium binary."""
    for candidate in [override, os.environ.get("LOCALCPA_CHROME_BIN", "")]:
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    for path in CHROME_CANDIDATES:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    for name in CHROME_PATH_BINS:
        found = shutil.which(name)
        if found:
            return found
    return ""


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@dataclasses.dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str = ""
    soft: bool = False


class CheckSuite:
    """Collects and prints concise pass/fail checklist rows."""

    def __init__(self, strict: bool = True) -> None:
        self.strict = strict
        self.results: list[CheckResult] = []

    def record(self, name: str, passed: bool, detail: str = "", *, telemetry: bool = False) -> bool:
        soft = (not passed) and telemetry and (not self.strict)
        res = CheckResult(name=name, passed=passed, detail=detail, soft=soft)
        self.results.append(res)
        tag = "PASS" if passed else ("WARN" if soft else "FAIL")
        suffix = f" | {detail}" if detail else ""
        print(f"[{tag}] {name}{suffix}", flush=True)
        return passed

    @property
    def hard_failures(self) -> list[CheckResult]:
        return [r for r in self.results if (not r.passed) and (not r.soft)]

    @property
    def warnings(self) -> list[CheckResult]:
        return [r for r in self.results if r.soft]

    def print_summary(self) -> int:
        total = len(self.results)
        passed = sum(1 for r in self.results if r.passed)
        fails = self.hard_failures
        warns = self.warnings
        print("\n" + "=" * 72, flush=True)
        print(
            f"LocalCPA Headless Chrome E2E Summary: {passed}/{total} passed"
            f" | {len(fails)} failed | {len(warns)} warnings"
            f" (strict={'on' if self.strict else 'off'})",
            flush=True,
        )
        if fails:
            print("Failed checks:", flush=True)
            for r in fails:
                print(f"  - {r.name}: {r.detail}", flush=True)
        print("=" * 72, flush=True)
        return 0 if not fails else 1


class TelemetryRecorder:
    """Captures JS exceptions, console errors, CSP violations, and 4xx/5xx HTTP errors."""

    def __init__(self) -> None:
        self.js_exceptions: list[str] = []
        self.console_errors: list[str] = []
        self.csp_violations: list[str] = []
        self.http_errors: list[str] = []

    def reset(self) -> None:
        self.js_exceptions.clear()
        self.console_errors.clear()
        self.csp_violations.clear()
        self.http_errors.clear()

    def ingest(self, msg: dict[str, Any]) -> None:
        method = msg.get("method")
        params = msg.get("params") or {}
        if method == "Runtime.exceptionThrown":
            details = params.get("exceptionDetails") or {}
            text = details.get("text") or "Uncaught JS exception"
            exc = details.get("exception") or {}
            desc = exc.get("description") or ""
            line = details.get("lineNumber")
            loc = f" (line {line})" if line is not None else ""
            summary = f"{text}{loc}: {desc}".strip(": ")
            self.js_exceptions.append(summary[:240])
        elif method == "Runtime.consoleAPICalled":
            if params.get("type") == "error":
                args = params.get("args") or []
                parts = []
                for a in args:
                    val = a.get("value")
                    if val is None:
                        val = a.get("description") or a.get("type") or ""
                    parts.append(str(val))
                txt = " ".join(parts).strip() or "console.error"
                if "Content Security Policy" in txt or "Refused to" in txt:
                    self.csp_violations.append(txt[:240])
                else:
                    self.console_errors.append(txt[:240])
        elif method == "Log.entryAdded":
            entry = params.get("entry") or {}
            if entry.get("level") == "error":
                txt = str(entry.get("text") or "")
                url = str(entry.get("url") or "")
                if "Content Security Policy" in txt or "Refused to" in txt:
                    self.csp_violations.append(txt[:240])
                elif entry.get("source") == "network":
                    # Network 4xx/5xx is already recorded cleanly via Network.responseReceived.
                    pass
                else:
                    label = f"{txt} ({url})" if url else txt
                    self.console_errors.append(label[:240])
        elif method == "Network.responseReceived":
            resp = params.get("response") or {}
            status = int(resp.get("status") or 0)
            url = str(resp.get("url") or "")
            if status >= 400:
                self.http_errors.append(f"HTTP {status} {url}")
        elif method == "Network.loadingFailed":
            if params.get("canceled"):
                return
            err = str(params.get("errorText") or "")
            if err == "net::ERR_ABORTED":
                return
            req_type = str(params.get("type") or "")
            self.http_errors.append(f"NetworkFailed({req_type}): {err}")

    def snapshot_and_clear(self, dom_csp: list[str] | None = None) -> dict[str, list[str]]:
        csp = list(self.csp_violations) + list(dom_csp or [])
        snap = {
            "js_exceptions": list(self.js_exceptions),
            "console_errors": list(self.console_errors),
            "csp_violations": csp,
            "http_errors": list(self.http_errors),
        }
        self.reset()
        return snap


class MiniCDP:
    """Minimal RFC 6455 loopback WebSocket client for Chrome DevTools Protocol (pure stdlib)."""

    def __init__(
        self,
        ws_url: str,
        *,
        timeout: float = 20.0,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        u = urllib.parse.urlparse(ws_url)
        host = u.hostname or "127.0.0.1"
        port = u.port or 80
        path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("CDP WebSocket handshake closed early")
            buf += chunk
        header, self._leftover = buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in header.splitlines()[0]:
            raise RuntimeError(f"CDP WebSocket handshake failed: {header.splitlines()[0]!r}")
        self._next_id = 1
        self.events: list[dict[str, Any]] = []
        self._on_event = on_event

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass

    def _record_event(self, msg: dict[str, Any]) -> None:
        self.events.append(msg)
        if self._on_event is not None:
            self._on_event(msg)

    def _recv_exact(self, n: int) -> bytes:
        out = bytearray()
        if self._leftover:
            take = min(n, len(self._leftover))
            out.extend(self._leftover[:take])
            self._leftover = self._leftover[take:]
        while len(out) < n:
            chunk = self.sock.recv(min(65536, n - len(out)))
            if not chunk:
                raise EOFError("CDP socket closed")
            out.extend(chunk)
        return bytes(out)

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        mask = os.urandom(4)
        n = len(payload)
        hdr = bytearray([0x80 | opcode])
        if n < 126:
            hdr.append(0x80 | n)
        elif n < 65536:
            hdr.append(0x80 | 126)
            hdr.extend(struct.pack(">H", n))
        else:
            hdr.append(0x80 | 127)
            hdr.extend(struct.pack(">Q", n))
        hdr.extend(mask)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        self.sock.sendall(bytes(hdr) + masked)

    def _recv_message(self) -> dict[str, Any]:
        chunks: list[bytes] = []
        while True:
            b0, b1 = self._recv_exact(2)
            fin = bool(b0 & 0x80)
            opcode = b0 & 0x0F
            masked = bool(b1 & 0x80)
            length = b1 & 0x7F
            if length == 126:
                (length,) = struct.unpack(">H", self._recv_exact(2))
            elif length == 127:
                (length,) = struct.unpack(">Q", self._recv_exact(8))
            mask_key = self._recv_exact(4) if masked else b""
            data = self._recv_exact(length)
            if masked:
                data = bytes(b ^ mask_key[i & 3] for i, b in enumerate(data))
            if opcode == 0x8:
                raise EOFError("CDP WebSocket closed by Chrome")
            if opcode == 0x9:
                self._send_frame(0xA, data)
                continue
            if opcode == 0xA:
                continue
            chunks.append(data)
            if fin:
                return json.loads(b"".join(chunks).decode("utf-8"))

    def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        msg_id = self._next_id
        self._next_id += 1
        req = {"id": msg_id, "method": method, "params": params or {}}
        self._send_frame(0x1, json.dumps(req).encode("utf-8"))
        while True:
            msg = self._recv_message()
            if msg.get("id") == msg_id:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method} error: {msg['error']}")
                return msg.get("result", {})
            if "method" in msg:
                self._record_event(msg)

    def wait_for_event(self, name: str, timeout: float = 12.0) -> dict[str, Any] | None:
        for i, ev in enumerate(self.events):
            if ev.get("method") == name:
                return self.events.pop(i)
        deadline = time.monotonic() + timeout
        old_timeout = self.sock.gettimeout()
        try:
            while time.monotonic() < deadline:
                self.sock.settimeout(max(0.05, deadline - time.monotonic()))
                try:
                    msg = self._recv_message()
                except socket.timeout:
                    return None
                if "method" in msg:
                    if msg.get("method") == name:
                        if self._on_event is not None:
                            self._on_event(msg)
                        return msg
                    self._record_event(msg)
        finally:
            self.sock.settimeout(old_timeout)
        return None

    def drain_events(self, wait_s: float = 0.05) -> None:
        old_timeout = self.sock.gettimeout()
        deadline = time.monotonic() + wait_s
        try:
            while True:
                rem = deadline - time.monotonic()
                if rem <= 0 and not self._leftover:
                    break
                self.sock.settimeout(max(0.01, rem))
                try:
                    msg = self._recv_message()
                except socket.timeout:
                    break
                if "method" in msg:
                    self._record_event(msg)
        finally:
            self.sock.settimeout(old_timeout)


class BrowserDriver:
    """High-level headless Chrome driver built on MiniCDP."""

    def __init__(
        self,
        cdp: MiniCDP,
        recorder: TelemetryRecorder,
        *,
        default_timeout: float = 18.0,
        screenshots_dir: Path | None = None,
    ) -> None:
        self.cdp = cdp
        self.recorder = recorder
        self.default_timeout = default_timeout
        self.screenshots_dir = screenshots_dir
        self._shot_idx = 0

    def eval(self, expr: str, *, await_promise: bool = False) -> Any:
        res = self.cdp.call(
            "Runtime.evaluate",
            {
                "expression": expr,
                "returnByValue": True,
                "awaitPromise": await_promise,
            },
        )
        if "exceptionDetails" in res:
            details = res["exceptionDetails"]
            desc = (details.get("exception") or {}).get("description") or details.get("text") or str(details)
            raise RuntimeError(f"JS evaluation error: {desc}")
        return (res.get("result") or {}).get("value")

    def wait_for(self, expr: str, desc: str, timeout: float | None = None) -> Any:
        limit = timeout if timeout is not None else self.default_timeout
        deadline = time.monotonic() + limit
        last_val: Any = None
        while time.monotonic() < deadline:
            self.cdp.drain_events(0.02)
            last_val = self.eval(expr)
            if last_val:
                return last_val
            time.sleep(0.07)
        raise TimeoutError(f"Timed out after {limit:.1f}s waiting for {desc} (last={last_val!r})")

    def set_viewport(self, width: int, height: int) -> None:
        self.cdp.call(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": width,
                "height": height,
                "deviceScaleFactor": 2,
                "mobile": width <= 768,
            },
        )
        time.sleep(0.08)

    def set_media_theme(self, theme: str) -> None:
        self.cdp.call(
            "Emulation.setEmulatedMedia",
            {"features": [{"name": "prefers-color-scheme", "value": theme}]},
        )

    def navigate(self, url: str) -> None:
        self.cdp.events.clear()
        self.cdp.call("Page.navigate", {"url": url})
        ev = self.cdp.wait_for_event("Page.loadEventFired", timeout=self.default_timeout)
        if ev is None:
            raise TimeoutError(f"Timed out waiting for Page.loadEventFired on {url}")
        self.cdp.drain_events(0.12)

    def reload(self) -> None:
        self.cdp.events.clear()
        self.cdp.call("Page.reload", {"ignoreCache": True})
        ev = self.cdp.wait_for_event("Page.loadEventFired", timeout=self.default_timeout)
        if ev is None:
            raise TimeoutError("Timed out waiting for Page.loadEventFired on reload")
        self.cdp.drain_events(0.12)

    def click(self, selector: str, *, timeout: float | None = None) -> None:
        sel_js = json.dumps(selector)
        self.wait_for(
            f"""(() => {{
              const el = document.querySelector({sel_js});
              if (!el) return false;
              const st = getComputedStyle(el);
              if (st.display === 'none' || st.visibility === 'hidden') return false;
              const r = el.getBoundingClientRect();
              return r.width > 0 && r.height > 0 && !el.disabled;
            }})()""",
            f"visible clickable {selector}",
            timeout=timeout,
        )
        self.eval(
            f"""(() => {{
              const el = document.querySelector({sel_js});
              el.scrollIntoView({{ block: 'center', inline: 'nearest' }});
              el.click();
              return true;
            }})()"""
        )
        self.cdp.drain_events(0.05)

    def set_value(self, selector: str, value: str, *, trigger_input: bool = True) -> None:
        sel_js = json.dumps(selector)
        val_js = json.dumps(value)
        ev_js = "el.dispatchEvent(new Event('input', { bubbles: true }));" if trigger_input else ""
        ok = self.eval(
            f"""(() => {{
              const el = document.querySelector({sel_js});
              if (!el) return false;
              el.value = {val_js};
              {ev_js}
              el.dispatchEvent(new Event('change', {{ bubbles: true }}));
              return true;
            }})()"""
        )
        if not ok:
            raise RuntimeError(f"Element not found for set_value: {selector}")

    def set_file_input(self, selector: str, file_path: Path) -> None:
        sel_js = json.dumps(selector)
        res = self.cdp.call(
            "Runtime.evaluate",
            {
                "expression": f"document.querySelector({sel_js})",
                "returnByValue": False,
            },
        )
        obj_id = (res.get("result") or {}).get("objectId")
        if not obj_id:
            raise RuntimeError(f"File input element not found: {selector}")
        self.cdp.call(
            "DOM.setFileInputFiles",
            {
                "files": [str(file_path.resolve())],
                "objectId": obj_id,
            },
        )
        # Ensure change listeners (e.g. setAgentImportFile) fire cleanly across Chrome versions.
        self.eval(
            f"""(() => {{
              const el = document.querySelector({sel_js});
              if (el) el.dispatchEvent(new Event('change', {{ bubbles: true }}));
              return el && el.files ? el.files.length : 0;
            }})()"""
        )

    def press_escape(self) -> None:
        for ev_type in ("keyDown", "keyUp"):
            self.cdp.call(
                "Input.dispatchKeyEvent",
                {
                    "type": ev_type,
                    "key": "Escape",
                    "code": "Escape",
                    "windowsVirtualKeyCode": 27,
                    "nativeVirtualKeyCode": 27,
                },
            )
        time.sleep(0.08)
        self.cdp.drain_events(0.04)

    def click_modal_backdrop(self, modal_id: str) -> None:
        mid_js = json.dumps(modal_id)
        pt = self.eval(
            f"""(() => {{
              const modal = document.getElementById({mid_js});
              if (!modal || modal.classList.contains('hidden')) return null;
              const r = modal.getBoundingClientRect();
              const candidates = [
                [Math.max(4, Math.floor(r.left + 8)), Math.max(4, Math.floor(r.top + 8))],
                [Math.max(4, Math.floor(r.right - 8)), Math.max(4, Math.floor(r.top + 8))],
                [Math.max(4, Math.floor(r.left + 8)), Math.max(4, Math.floor(r.bottom - 8))],
                [Math.max(4, Math.floor(r.right - 8)), Math.max(4, Math.floor(r.bottom - 8))],
              ];
              for (const [x, y] of candidates) {{
                if (document.elementFromPoint(x, y) === modal) {{
                  return {{ x, y }};
                }}
              }}
              return null;
            }})()"""
        )
        if not pt:
            raise RuntimeError(f"Could not find clickable backdrop point outside card for #{modal_id}")
        x, y = float(pt["x"]), float(pt["y"])
        self.cdp.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        self.cdp.call(
            "Input.dispatchMouseEvent",
            {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1},
        )
        self.cdp.call(
            "Input.dispatchMouseEvent",
            {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1},
        )
        time.sleep(0.08)
        self.cdp.drain_events(0.04)

    def screenshot(self, label: str) -> None:
        if not self.screenshots_dir:
            return
        self.screenshots_dir.mkdir(parents=True, exist_ok=True)
        self._shot_idx += 1
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", label).strip("_")[:60]
        raw = self.cdp.call("Page.captureScreenshot", {"format": "png"})
        (self.screenshots_dir / f"{self._shot_idx:02d}_{slug}.png").write_bytes(
            base64.b64decode(raw["data"])
        )

    def pop_dom_csp_violations(self) -> list[str]:
        vals = self.eval(
            """(() => {
              const out = Array.isArray(window.__e2eCspViolations) ? window.__e2eCspViolations.slice() : [];
              window.__e2eCspViolations = [];
              return out;
            })()"""
        )
        return list(vals or [])

    def check_telemetry(self, suite: CheckSuite, stage: str) -> None:
        self.cdp.drain_events(0.10)
        dom_csp = self.pop_dom_csp_violations()
        snap = self.recorder.snapshot_and_clear(dom_csp)
        problems: list[str] = []
        if snap["js_exceptions"]:
            problems.append(f"js_exceptions={snap['js_exceptions'][:3]}")
        if snap["console_errors"]:
            problems.append(f"console_errors={snap['console_errors'][:3]}")
        if snap["csp_violations"]:
            problems.append(f"csp_violations={snap['csp_violations'][:3]}")
        if snap["http_errors"]:
            problems.append(f"http_errors={snap['http_errors'][:3]}")
        suite.record(
            f"{stage}: clean telemetry (0 JS/console/CSP/HTTP errors)",
            not problems,
            "; ".join(problems) if problems else "0 JS, 0 console, 0 CSP, 0 HTTP 4xx/5xx",
            telemetry=True,
        )


def _audit_layout_js() -> str:
    return """(() => {
      const docEl = document.documentElement;
      const overflowPx = Math.max(0, Math.round(docEl.scrollWidth - window.innerWidth));
      const topbar = document.querySelector('header.topbar');
      const tbRect = topbar ? topbar.getBoundingClientRect() : null;
      const tbItems = [];
      if (topbar) {
        for (const sel of ['.brand', '#btn-open-setup', '#topbar-menu > summary', '.pill-ok']) {
          const el = topbar.querySelector(sel);
          if (!el) continue;
          const st = getComputedStyle(el);
          const r = el.getBoundingClientRect();
          if (st.display !== 'none' && st.visibility !== 'hidden' && r.width > 0 && r.height > 0) {
            tbItems.push({ sel, top: Math.round(r.top), bottom: Math.round(r.bottom), cy: Math.round((r.top + r.bottom) / 2), right: Math.round(r.right) });
          }
        }
      }
      const cys = tbItems.map((i) => i.cy);
      const topbarCySpread = cys.length >= 2 ? (Math.max(...cys) - Math.min(...cys)) : 0;
      const topbarHeight = tbRect ? Math.round(tbRect.height) : 0;
      const topbarRightOverflow = tbRect ? Math.max(0, Math.round(tbRect.right - window.innerWidth)) : 0;

      const ctaCheck = {};
      for (const id of ['agent-btn-seed-demo', 'agent-btn-new-client']) {
        const el = document.getElementById(id);
        if (!el) {
          ctaCheck[id] = { found: false };
          continue;
        }
        const r = el.getBoundingClientRect();
        ctaCheck[id] = {
          found: true,
          top: Math.round(r.top),
          bottom: Math.round(r.bottom),
          width: Math.round(r.width),
          height: Math.round(r.height),
          aboveFold: r.width > 0 && r.height > 0 && r.top >= 0 && r.bottom <= window.innerHeight + 1,
        };
      }
      return {
        innerWidth: window.innerWidth,
        innerHeight: window.innerHeight,
        scrollWidth: docEl.scrollWidth,
        overflowPx,
        topbarHeight,
        topbarCySpread,
        topbarRightOverflow,
        isDark: document.body.classList.contains('theme-dark'),
        ctaCheck,
      };
    })()"""


def run_journey_1_fresh_launch(
    drv: BrowserDriver,
    base_url: str,
    suite: CheckSuite,
) -> None:
    """Journey 1: Fresh launch (0 workspaces) across 4 viewports x light/dark."""
    print("\n--- Journey 1: Fresh Launch (0 workspaces, 4 viewports x light/dark) ---", flush=True)
    drv.set_viewport(1280, 720)
    drv.set_media_theme("light")
    drv.navigate(base_url)
    drv.wait_for(
        "(() => { const el = document.getElementById('agent-empty-state'); return Boolean(el && !el.classList.contains('hidden')); })()",
        "fresh launch #agent-empty-state",
    )

    meta_val = drv.eval(
        "(() => { const m = document.querySelector('meta[name=\"local-cpa-native-window\"]'); return m ? m.getAttribute('content') : null; })()"
    )
    suite.record(
        "J1: <meta name=\"local-cpa-native-window\" content=\"1\"> present",
        meta_val == "1",
        f"content={meta_val!r}",
    )

    for theme in ("light", "dark"):
        drv.set_media_theme(theme)
        drv.eval(f"localStorage.setItem('local_cpa_theme', {json.dumps(theme)});")
        drv.set_viewport(1280, 720)
        drv.reload()
        drv.wait_for(
            "(() => { const el = document.getElementById('agent-empty-state'); return Boolean(el && !el.classList.contains('hidden')); })()",
            f"fresh launch ({theme}) #agent-empty-state",
        )
        if theme == "dark":
            drv.wait_for("document.body.classList.contains('theme-dark')", "dark theme body class")

        for w, h in FRESH_VIEWPORTS:
            drv.set_viewport(w, h)
            audit = drv.eval(_audit_layout_js())
            issues: list[str] = []
            if audit["overflowPx"] > 0:
                issues.append(f"overflow={audit['overflowPx']}px ({audit['scrollWidth']}>{audit['innerWidth']})")
            if w >= 1024:
                if audit["topbarHeight"] > 72 or audit["topbarCySpread"] > 18 or audit["topbarRightOverflow"] > 1:
                    issues.append(
                        f"topbar-wrap(h={audit['topbarHeight']}px, spread={audit['topbarCySpread']}px, rightOvf={audit['topbarRightOverflow']}px)"
                    )
            if (w, h) in ((1024, 600), (1280, 720)):
                for cta_id in ("agent-btn-seed-demo", "agent-btn-new-client"):
                    c = audit["ctaCheck"].get(cta_id) or {}
                    if not c.get("aboveFold"):
                        issues.append(f"{cta_id}-below-fold(bottom={c.get('bottom')}px>{h}px)")
            drv.screenshot(f"j1_{theme}_{w}x{h}")
            suite.record(
                f"J1: fresh layout {theme:5s} {w}x{h}",
                not issues,
                "; ".join(issues) if issues else (
                    f"overflow=0px, topbar={audit['topbarHeight']}px"
                    + (
                        f", CTAs bottom={audit['ctaCheck']['agent-btn-seed-demo'].get('bottom')}/"
                        f"{audit['ctaCheck']['agent-btn-new-client'].get('bottom')}px<={h}px"
                        if (w, h) in ((1024, 600), (1280, 720))
                        else ""
                    )
                ),
            )

    drv.check_telemetry(suite, "J1 Fresh Launch")

    # Restore clean light desktop viewport for Journey 2
    drv.set_media_theme("light")
    drv.eval("localStorage.setItem('local_cpa_theme', 'light');")
    drv.set_viewport(1280, 800)
    drv.reload()
    drv.wait_for(
        "(() => { const el = document.getElementById('agent-empty-state'); return Boolean(el && !el.classList.contains('hidden')); })()",
        "light desktop welcome state",
    )


def run_journey_2_sample_client_agent_flow(
    drv: BrowserDriver,
    suite: CheckSuite,
    saved_files: list[dict[str, Any]],
    save_lock: threading.Lock,
) -> None:
    """Journey 2: Sample Client (Apex Plumbing Demo) full Agent View flow."""
    print("\n--- Journey 2: Sample Client (Apex Plumbing Demo) Full Agent View Flow ---", flush=True)

    drv.click("#agent-btn-seed-demo")
    drv.wait_for(
        """(() => {
          const body = document.getElementById('agent-active-body');
          const cards = document.querySelectorAll('#ag-decision-list .decision-card');
          const rep = document.getElementById('ag-report-canvas');
          return Boolean(body && !body.classList.contains('hidden') && cards.length >= 4 && rep && rep.innerText.trim().length > 20);
        })()""",
        "Apex Plumbing Demo workspace load + decision cards + report canvas",
        timeout=25.0,
    )
    drv.screenshot("j2_apex_loaded")

    # 2a. Zero "127.0.0.1" visible text inside #agent-shell
    loopback_leak = drv.eval(
        """(() => {
          const el = document.getElementById('agent-shell');
          const txt = (el && el.innerText) || '';
          const idx = txt.indexOf('127.0.0.1');
          return idx >= 0 ? txt.slice(Math.max(0, idx - 30), idx + 40) : '';
        })()"""
    )
    suite.record(
        'J2: zero visible "127.0.0.1" inside #agent-shell',
        not loopback_leak,
        f"leaked snippet: {loopback_leak!r}" if loopback_leak else "no loopback IP visible in #agent-shell",
    )

    # 2b. Expand details.decision-details on a card -> assert rows render & no SOURCE clipping
    drv.click("#ag-decision-list .decision-card details.decision-details > summary")
    drv.wait_for(
        "Boolean(document.querySelector('#ag-decision-list .decision-card details.decision-details[open]'))",
        "expanded details.decision-details",
    )
    txn_audit = drv.eval(
        """(() => {
          const det = document.querySelector('#ag-decision-list .decision-card details.decision-details[open]');
          if (!det) return { ok: false, reason: 'no open details' };
          const body = det.querySelector('.decision-details-body');
          const table = det.querySelector('.decision-txn-table');
          const rows = table ? table.querySelectorAll('tbody tr').length : 0;
          if (!body || !table || rows === 0) return { ok: false, rows, reason: 'missing table or rows' };
          const br = body.getBoundingClientRect();
          const tr = table.getBoundingClientRect();
          const lastTh = table.querySelector('thead th:last-child');
          const lastTd = table.querySelector('tbody tr:first-child td:last-child');
          const thR = lastTh ? lastTh.getBoundingClientRect() : null;
          const tdR = lastTd ? lastTd.getBoundingClientRect() : null;
          const tableFits = (table.scrollWidth <= body.clientWidth + 2) && (tr.right <= br.right + 2);
          const sourceNotClipped = Boolean(
            thR && tdR && thR.right <= br.right + 2 && tdR.right <= br.right + 2 &&
            lastTh.scrollWidth <= lastTh.clientWidth + 2
          );
          return {
            ok: rows > 0 && tableFits && sourceNotClipped,
            rows,
            bodyClientW: Math.round(body.clientWidth),
            tableScrollW: Math.round(table.scrollWidth),
            bodyRight: Math.round(br.right),
            lastThRight: thR ? Math.round(thR.right) : 0,
            lastTdRight: tdR ? Math.round(tdR.right) : 0,
            lastThText: lastTh ? lastTh.innerText.trim() : '',
          };
        })()"""
    )
    suite.record(
        "J2: details.decision-details expands & .decision-txn-table fits without clipping SOURCE",
        bool(txn_audit and txn_audit.get("ok")),
        f"rows={txn_audit.get('rows')}, tableW={txn_audit.get('tableScrollW')}<=bodyW={txn_audit.get('bodyClientW')}, "
        f"lastCol={txn_audit.get('lastThText')!r} right={txn_audit.get('lastThRight')}/{txn_audit.get('lastTdRight')}<={txn_audit.get('bodyRight')}",
    )

    # 2c. Approve action on a decision card
    approve_card_info = drv.eval(
        """(() => {
          const cards = Array.from(document.querySelectorAll('#ag-decision-list .decision-card'));
          for (const card of cards) {
            const btn = card.querySelector('button[data-ag-act="approve"]');
            if (!btn) continue;
            const sel = card.querySelector('.ag-acct-select');
            if (sel && !sel.value) {
              const opt = Array.from(sel.options).find((o) => o.value && !o.disabled);
              if (opt) {
                sel.value = opt.value;
                sel.dispatchEvent(new Event('change', { bubbles: true }));
              }
            }
            const payee = (card.querySelector('.decision-payee') || {}).innerText || '';
            btn.click();
            return { clicked: true, payee, countBefore: cards.length };
          }
          return { clicked: false };
        })()"""
    )
    if approve_card_info.get("clicked"):
        payee_js = json.dumps(approve_card_info.get("payee") or "")
        drv.wait_for(
            f"""(() => {{
              const b = document.getElementById('ag-decision-banner');
              const cards = Array.from(document.querySelectorAll('#ag-decision-list .decision-card'));
              const payees = cards.map((c) => ((c.querySelector('.decision-payee') || {{}}).innerText || '').trim());
              const removed = (cards.length < {int(approve_card_info['countBefore'])}) || !payees.includes({payee_js}.trim());
              return Boolean(b && !b.classList.contains('hidden') && b.innerText.includes('Approved') && removed);
            }})()""",
            "Approve decision card completion",
        )
    suite.record(
        "J2: Decision card Approve action",
        bool(approve_card_info.get("clicked")),
        f"approved={approve_card_info.get('payee')!r}",
    )

    # 2d. Owner Draw action on a decision card
    draw_info = drv.eval(
        """(() => {
          const cards = Array.from(document.querySelectorAll('#ag-decision-list .decision-card'));
          const preferred = cards.find((c) => c.querySelector('button.btn-pop[data-ag-act="draw"]'));
          const target = preferred || cards.find((c) => c.querySelector('button[data-ag-act="draw"]'));
          if (!target) return { clicked: false };
          const payee = (target.querySelector('.decision-payee') || {}).innerText || '';
          target.querySelector('button[data-ag-act="draw"]').click();
          return { clicked: true, payee, countBefore: cards.length };
        })()"""
    )
    if draw_info.get("clicked"):
        payee_js = json.dumps(draw_info.get("payee") or "")
        drv.wait_for(
            f"""(() => {{
              const b = document.getElementById('ag-decision-banner');
              const cards = Array.from(document.querySelectorAll('#ag-decision-list .decision-card'));
              const payees = cards.map((c) => ((c.querySelector('.decision-payee') || {{}}).innerText || '').trim());
              const removed = (cards.length < {int(draw_info['countBefore'])}) || !payees.includes({payee_js}.trim());
              return Boolean(b && !b.classList.contains('hidden') && b.innerText.includes('Owner Draw') && removed);
            }})()""",
            "Owner Draw decision card completion",
        )
    suite.record(
        "J2: Decision card Owner Draw action",
        bool(draw_info.get("clicked")),
        f"owner_draw={draw_info.get('payee')!r}",
    )

    # 2e. Transfer action on a decision card
    transfer_info = drv.eval(
        """(() => {
          const cards = Array.from(document.querySelectorAll('#ag-decision-list .decision-card'));
          const preferred = cards.find((c) => c.querySelector('button.btn-pop[data-ag-act="transfer"]'));
          const target = preferred || cards.find((c) => c.querySelector('button[data-ag-act="transfer"]'));
          if (!target) return { clicked: false };
          const payee = (target.querySelector('.decision-payee') || {}).innerText || '';
          target.querySelector('button[data-ag-act="transfer"]').click();
          return { clicked: true, payee, countBefore: cards.length };
        })()"""
    )
    if transfer_info.get("clicked"):
        payee_js = json.dumps(transfer_info.get("payee") or "")
        drv.wait_for(
            f"""(() => {{
              const b = document.getElementById('ag-decision-banner');
              const cards = Array.from(document.querySelectorAll('#ag-decision-list .decision-card'));
              const payees = cards.map((c) => ((c.querySelector('.decision-payee') || {{}}).innerText || '').trim());
              const removed = (cards.length < {int(transfer_info['countBefore'])}) || !payees.includes({payee_js}.trim());
              return Boolean(b && !b.classList.contains('hidden') && b.innerText.includes('Account Transfer') && removed);
            }})()""",
            "Transfer decision card completion",
        )
    suite.record(
        "J2: Decision card Transfer action",
        bool(transfer_info.get("clicked")),
        f"transfer={transfer_info.get('payee')!r}",
    )

    # 2f. Ask Client modal: open -> close via Escape -> re-open -> close via backdrop -> re-open & submit
    cards_before_ask = int(drv.eval("document.querySelectorAll('#ag-decision-list .decision-card').length"))
    drv.click('#ag-decision-list .decision-card button[data-ag-act="ask"]')
    drv.wait_for(
        "!document.getElementById('modal-ask-client').classList.contains('hidden')",
        "#modal-ask-client open (Escape test)",
    )
    drv.press_escape()
    esc_closed = bool(
        drv.eval("document.getElementById('modal-ask-client').classList.contains('hidden')")
    )
    suite.record(
        "J2: Ask Client modal closes via Escape",
        esc_closed,
        "hidden after Escape" if esc_closed else "modal remained open after Escape",
    )
    if not esc_closed:
        drv.click('#modal-ask-client [data-close-modal="modal-ask-client"]')

    drv.click('#ag-decision-list .decision-card button[data-ag-act="ask"]')
    drv.wait_for(
        "!document.getElementById('modal-ask-client').classList.contains('hidden')",
        "#modal-ask-client open (backdrop test)",
    )
    drv.click_modal_backdrop("modal-ask-client")
    backdrop_closed = bool(
        drv.eval("document.getElementById('modal-ask-client').classList.contains('hidden')")
    )
    suite.record(
        "J2: Ask Client modal closes via backdrop click",
        backdrop_closed,
        "hidden after backdrop click" if backdrop_closed else "modal remained open after backdrop click",
    )
    if not backdrop_closed:
        drv.click('#modal-ask-client [data-close-modal="modal-ask-client"]')

    ask_payee = str(
        drv.eval(
            "((document.querySelector('#ag-decision-list .decision-card .decision-payee') || {}).innerText || '').trim()"
        )
    )
    drv.click('#ag-decision-list .decision-card button[data-ag-act="ask"]')
    drv.wait_for(
        "!document.getElementById('modal-ask-client').classList.contains('hidden')",
        "#modal-ask-client open (submit test)",
    )
    drv.click("#modal-ask-client .ask-quick-chip")
    drv.click('#form-ask-client button[type="submit"]')
    ask_payee_js = json.dumps(ask_payee)
    drv.wait_for(
        f"""(() => {{
          const m = document.getElementById('modal-ask-client');
          const b = document.getElementById('ag-decision-banner');
          const cards = Array.from(document.querySelectorAll('#ag-decision-list .decision-card'));
          const payees = cards.map((c) => ((c.querySelector('.decision-payee') || {{}}).innerText || '').trim());
          const removed = (cards.length < {cards_before_ask}) || ({ask_payee_js} && !payees.includes({ask_payee_js}));
          return Boolean(m && m.classList.contains('hidden') && b && !b.classList.contains('hidden') && b.innerText.includes('Ask Client') && removed);
        }})()""",
        "Ask Client submit & card removal",
    )
    cards_after_ask = int(drv.eval("document.querySelectorAll('#ag-decision-list .decision-card').length"))
    suite.record(
        "J2: Ask Client modal submit updates review queue",
        True,
        f"flagged={ask_payee!r}, cards {cards_before_ask} -> {cards_after_ask}",
    )

    # 2g. Post Ready
    ready_before = int(drv.eval("parseInt((document.getElementById('ag-ready-count') || {}).innerText || '0', 10) || 0"))
    if ready_before > 0:
        drv.click("#ag-btn-post-ready")
        drv.wait_for(
            """(() => {
              const b = document.getElementById('ag-decision-banner');
              const rc = parseInt((document.getElementById('ag-ready-count') || {}).innerText || '0', 10) || 0;
              return Boolean(b && !b.classList.contains('hidden') && b.innerText.includes('Posted') && rc === 0);
            })()""",
            "Post Ready journal entry commit",
        )
    suite.record(
        "J2: Post Ready commits ready transactions to hash-chained ledger",
        ready_before > 0,
        f"posted from ready_count={ready_before} -> 0",
    )

    # 2h. Click all Right-Pane Report tabs + GL drill-down modal (open + Escape close)
    report_tabs = ["schedule-c", "pnl", "balance-sheet", "cash-flow", "trial-balance", "1099"]
    tab_details: list[str] = []
    all_tabs_ok = True
    for rtab in report_tabs:
        drv.click(f'#ag-report-tabs button[data-ag-report="{rtab}"]')
        drv.wait_for(
            f"""(() => {{
              const btn = document.querySelector('#ag-report-tabs button[data-ag-report="{rtab}"]');
              const canvas = document.getElementById('ag-report-canvas');
              if (!btn || !btn.classList.contains('active') || !canvas) return false;
              const txt = canvas.innerText.trim();
              return txt.length > 20 && !txt.startsWith('Loading');
            }})()""",
            f"right-pane report tab {rtab}",
        )
        has_err = bool(drv.eval("Boolean(document.querySelector('#ag-report-canvas .banner-err'))"))
        if has_err:
            all_tabs_ok = False
        tab_details.append(f"{rtab}:{'ERR' if has_err else 'ok'}")
    suite.record(
        "J2: All 6 Right-Pane Report tabs render cleanly",
        all_tabs_ok,
        ", ".join(tab_details),
    )

    # Switch to trial-balance for deterministic GL drill-down row
    drv.click('#ag-report-tabs button[data-ag-report="trial-balance"]')
    drv.wait_for(
        "Boolean(document.querySelector('#ag-report-canvas tr[data-drill-acct], #ag-report-canvas tr[data-drill-tax-line]'))",
        "clickable GL drill-down row in trial-balance",
    )
    drv.click("#ag-report-canvas tr[data-drill-acct], #ag-report-canvas tr[data-drill-tax-line]")
    drv.wait_for(
        """(() => {
          const m = document.getElementById('modal-gl');
          const b = document.getElementById('gl-modal-body');
          return Boolean(m && !m.classList.contains('hidden') && b && b.innerText.includes('Entries:'));
        })()""",
        "#modal-gl open with GL lines",
    )
    drv.press_escape()
    gl_closed = bool(drv.eval("document.getElementById('modal-gl').classList.contains('hidden')"))
    suite.record(
        "J2: GL drill-down #modal-gl opens cleanly and closes via Escape",
        gl_closed,
        "opened with GL entries and closed via Escape" if gl_closed else "#modal-gl stayed open after Escape",
    )
    if not gl_closed:
        drv.click('#modal-gl [data-close-modal="modal-gl"]')

    # 2i. Build Year-End Binder (.zip) -> Download .zip -> Download Excel (.xlsx) via native_save_handler
    drv.click("#ag-btn-build-packet")
    drv.wait_for(
        """(() => {
          const dl = document.getElementById('ag-btn-download-packet');
          const box = document.getElementById('ag-packet-result');
          return Boolean(dl && !dl.classList.contains('hidden') && box && box.innerText.includes('Built'));
        })()""",
        "Year-End Binder (.zip) build completion",
        timeout=25.0,
    )

    with save_lock:
        before_zip = len(saved_files)
    drv.click("#ag-btn-download-packet")
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        with save_lock:
            if len(saved_files) > before_zip:
                break
        time.sleep(0.05)
    with save_lock:
        zip_rec = saved_files[before_zip] if len(saved_files) > before_zip else None
    drv.wait_for(
        """(() => {
          const box = document.getElementById('ag-packet-result');
          return Boolean(box && !box.classList.contains('hidden') && box.innerText.includes('Saved'));
        })()""",
        '#ag-packet-result showing "Saved" after .zip download',
    )
    zip_box_txt = str(drv.eval("(document.getElementById('ag-packet-result') || {}).innerText || ''"))
    zip_ok = bool(
        zip_rec
        and zip_rec["filename"].endswith(".zip")
        and zip_rec["magic"] == ZIP_MAGIC
        and zip_rec["token_valid"]
        and zip_rec["size"] > 200
        and "Saved" in zip_box_txt
    )
    suite.record(
        "J2: Year-End Binder .zip native_save_handler (PK\\x03\\x04 + verified token + Saved banner)",
        zip_ok,
        f"file={zip_rec['filename'] if zip_rec else None}, bytes={zip_rec['size'] if zip_rec else 0}, "
        f"magic={(zip_rec['magic'] if zip_rec else None)!r}, token={zip_rec['token_valid'] if zip_rec else False}",
    )

    # Clear banner text check by watching for new native_save call + Saved text for .xlsx
    with save_lock:
        before_xlsx = len(saved_files)
    drv.click("#ag-btn-download-xlsx")
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        with save_lock:
            if len(saved_files) > before_xlsx:
                break
        time.sleep(0.05)
    with save_lock:
        xlsx_rec = saved_files[before_xlsx] if len(saved_files) > before_xlsx else None
    # Wait for UI banner to reflect the .xlsx save (avoiding race with async fetch response)
    try:
        drv.wait_for(
            """(() => {
              const box = document.getElementById('ag-packet-result');
              if (!box || box.classList.contains('hidden')) return false;
              const txt = box.innerText || '';
              return txt.includes('Saved') && (txt.includes('.xlsx') || txt.toLowerCase().includes('workpapers'));
            })()""",
            '#ag-packet-result showing "Saved" for .xlsx download',
            timeout=5.0,
        )
    except TimeoutError:
        pass
    xlsx_box_txt = str(drv.eval("(document.getElementById('ag-packet-result') || {}).innerText || ''"))
    xlsx_ok = bool(
        xlsx_rec
        and xlsx_rec["filename"].endswith(".xlsx")
        and xlsx_rec["magic"] == ZIP_MAGIC
        and xlsx_rec["token_valid"]
        and xlsx_rec["size"] > 200
        and "Saved" in xlsx_box_txt
        and (".xlsx" in xlsx_box_txt or "workpapers" in xlsx_box_txt.lower())
    )
    suite.record(
        "J2: Excel .xlsx native_save_handler (PK\\x03\\x04 + verified token + #ag-packet-result Saved)",
        xlsx_ok,
        f"file={xlsx_rec['filename'] if xlsx_rec else None}, bytes={xlsx_rec['size'] if xlsx_rec else 0}, "
        f"magic={(xlsx_rec['magic'] if xlsx_rec else None)!r}, banner={xlsx_box_txt[:80]!r}",
    )

    drv.check_telemetry(suite, "J2 Sample Client Agent Flow")


def run_journey_3_tieout_variance_and_isolation(
    drv: BrowserDriver,
    suite: CheckSuite,
    csv_dir: Path,
) -> None:
    """Journey 3: Tie-Out variance honesty & cross-client state isolation."""
    print("\n--- Journey 3: Tie-Out Variance Honesty & Cross-Client State Isolation ---", flush=True)

    tied_csv = csv_dir / "redteam_jan_2026_tied.csv"
    tied_csv.write_text(
        "Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #\n"
        'CREDIT,01/05/2026,"SQUARE PAYOUT BAKERY SALES",2500.00,ACH_CREDIT,3500.00,,\n'
        'DEBIT,01/12/2026,"RESTAURANT DEPOT FLOUR SUPPLY",-420.50,DEBIT_CARD,3079.50,,\n',
        encoding="utf-8",
    )
    variance_csv = csv_dir / "redteam_feb_2026_variance.csv"
    variance_csv.write_text(
        "Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #\n"
        'CREDIT,02/04/2026,"SQUARE PAYOUT BAKERY SALES",1200.00,ACH_CREDIT,4279.50,,\n'
        'DEBIT,02/15/2026,"PACIFIC GAS ELECTRIC UTILITY",-179.50,ACH_DEBIT,4100.00,,\n',
        encoding="utf-8",
    )

    # 3a. Create new client: RedTeam Bakery LLC
    drv.click("#btn-open-new-client")
    drv.wait_for(
        "!document.getElementById('modal-new-client').classList.contains('hidden')",
        "#modal-new-client open",
    )
    drv.set_value("#nc-name", "RedTeam Bakery LLC")
    drv.set_value("#nc-year", "2026")
    drv.click('#form-new-client button[type="submit"]')
    drv.wait_for(
        """(() => {
          const m = document.getElementById('modal-new-client');
          const sw = document.getElementById('client-switcher');
          const card = document.getElementById('agent-import-card');
          return Boolean(
            m && m.classList.contains('hidden') &&
            sw && sw.value.includes('redteam-bakery') &&
            card && !card.classList.contains('hidden')
          );
        })()""",
        "RedTeam Bakery LLC created and selected",
    )
    suite.record("J3: Created new client workspace (RedTeam Bakery LLC)", True)

    # 3b. Import synthetic Chase CSV with exact $0.00 tie-out (1000.00 + 2500.00 - 420.50 = 3079.50)
    drv.set_value("#ag-opening", "1000.00")
    drv.set_value("#ag-closing", "3079.50")
    drv.set_file_input("#ag-file-input", tied_csv)
    drv.click("#ag-btn-import")
    drv.wait_for(
        """(() => {
          const box = document.getElementById('ag-import-result');
          return Boolean(box && !box.classList.contains('hidden') && box.innerText.includes('$0.00 TIED'));
        })()""",
        "exact $0.00 tie-out import result",
    )
    tied_pill = drv.eval(
        """(() => {
          const p = document.getElementById('agent-tieout-pill');
          const box = document.getElementById('ag-import-result');
          return {
            pillText: p ? p.innerText.trim() : '',
            pillClass: p ? p.className : '',
            boxText: box ? box.innerText.trim() : '',
            boxClass: box ? box.className : '',
          };
        })()"""
    )
    tied_ok = (
        "$0.00 TIED" in tied_pill["boxText"]
        and "banner-ok" in tied_pill["boxClass"]
        and "ok" in tied_pill["pillClass"].split()
    )
    suite.record(
        "J3: Chase CSV exact $0.00 tie-out shows green tie-out",
        tied_ok,
        f"pill={tied_pill['pillText']!r} ({tied_pill['pillClass']}), result={tied_pill['boxText'][:70]!r}",
    )

    # 3c. Import second Chase CSV with intentional $1.00 closing-balance variance (4101.00 vs 4100.00)
    is_import_hidden = bool(drv.eval("document.getElementById('agent-import-card').classList.contains('hidden')"))
    if is_import_hidden:
        drv.click("#ag-btn-toggle-import")
        drv.wait_for("!document.getElementById('agent-import-card').classList.contains('hidden')", "import card open")

    drv.set_value("#ag-opening", "3079.50")
    drv.set_value("#ag-closing", "4101.00")
    drv.set_file_input("#ag-file-input", variance_csv)
    drv.click("#ag-btn-import")
    drv.wait_for(
        """(() => {
          const box = document.getElementById('ag-import-result');
          return Boolean(box && !box.classList.contains('hidden') && box.innerText.includes('Variance:'));
        })()""",
        "intentional $1.00 variance import result",
    )
    var_pill = drv.eval(
        """(() => {
          const p = document.getElementById('agent-tieout-pill');
          const box = document.getElementById('ag-import-result');
          return {
            pillText: p ? p.innerText.trim() : '',
            pillClass: p ? p.className : '',
            boxText: box ? box.innerText.trim() : '',
          };
        })()"""
    )
    honest_pill = ("Exact $0.00 Tie-Out" not in var_pill["pillText"]) and ("ok" not in var_pill["pillClass"].split())
    suite.record(
        'J3: $1.00 variance -> #agent-tieout-pill does NOT claim "Exact $0.00 Tie-Out"',
        honest_pill,
        f"pill={var_pill['pillText']!r} ({var_pill['pillClass']}), result={var_pill['boxText'][:70]!r}",
    )

    # 3d. Switch back to Apex Plumbing & Drain LLC -> verify inputs & import banner do NOT leak
    # Ensure #ag-opening/#ag-closing are populated prior to switching so the test proves workspace switch clears them.
    if not drv.eval("(document.getElementById('ag-opening') || {}).value"):
        drv.set_value("#ag-opening", "3079.50")
    if not drv.eval("(document.getElementById('ag-closing') || {}).value"):
        drv.set_value("#ag-closing", "4101.00")
    drv.set_value("#client-switcher", "apex-plumbing-demo", trigger_input=False)
    drv.wait_for(
        """(() => {
          const h = document.getElementById('ag-report-heading');
          return Boolean(h && h.innerText.includes('Apex Plumbing'));
        })()""",
        "workspace switch back to Apex Plumbing & Drain LLC",
    )
    iso = drv.eval(
        """(() => {
          const op = document.getElementById('ag-opening');
          const cl = document.getElementById('ag-closing');
          const box = document.getElementById('ag-import-result');
          return {
            opening: op ? op.value : null,
            closing: cl ? cl.value : null,
            importBoxHidden: box ? box.classList.contains('hidden') : true,
            importBoxText: box ? box.innerText.trim() : '',
          };
        })()"""
    )
    iso_ok = (
        iso["opening"] == ""
        and iso["closing"] == ""
        and (iso["importBoxHidden"] or iso["importBoxText"] == "")
    )
    suite.record(
        "J3: Cross-client isolation (#ag-opening/#ag-closing cleared, import banner does not leak)",
        iso_ok,
        f"opening={iso['opening']!r}, closing={iso['closing']!r}, "
        f"bannerHidden={iso['importBoxHidden']}, bannerText={iso['importBoxText'][:60]!r}",
    )

    drv.check_telemetry(suite, "J3 Tie-Out Honesty & Cross-Client Isolation")


def run_journey_4_setup_and_connections(
    drv: BrowserDriver,
    suite: CheckSuite,
) -> None:
    """Journey 4: Setup & Connections Modal verification."""
    print("\n--- Journey 4: Setup & Connections Modal ---", flush=True)

    drv.click("#btn-open-setup")
    drv.wait_for(
        """(() => {
          const m = document.getElementById('modal-setup');
          const scan = document.getElementById('setup-machine-scan-line');
          const doc = document.getElementById('setup-doctor-summary');
          return Boolean(
            m && !m.classList.contains('hidden') &&
            scan && !scan.innerText.includes('Checking your computer') &&
            doc && !doc.innerText.includes('Checking local vault')
          );
        })()""",
        "#modal-setup open with hardware scan + doctor loaded",
        timeout=25.0,
    )
    drv.screenshot("j4_setup_modal_tab1")

    tab1_state = drv.eval(
        """(() => {
          const voice = document.getElementById('setup-bundle-include-voice');
          const btn = document.getElementById('btn-setup-local-ai-enable');
          const br = btn ? btn.getBoundingClientRect() : null;
          const st = btn ? getComputedStyle(btn) : null;
          return {
            voiceExists: Boolean(voice),
            voiceChecked: voice ? Boolean(voice.checked) : null,
            enableVisible: Boolean(
              btn && !btn.classList.contains('hidden') &&
              st && st.display !== 'none' && st.visibility !== 'hidden' &&
              br && br.width > 0 && br.height > 0
            ),
            enableText: btn ? btn.innerText.trim() : '',
          };
        })()"""
    )
    suite.record(
        "J4: #setup-bundle-include-voice is UNCHECKED by default",
        tab1_state["voiceExists"] and (tab1_state["voiceChecked"] is False),
        f"checked={tab1_state['voiceChecked']}",
    )
    suite.record(
        "J4: Enable Private Offline AI button is visible",
        bool(tab1_state["enableVisible"]),
        f"text={tab1_state['enableText']!r}",
    )

    # Switch to Tab 2 (Cloud / Agent Prompt)
    drv.click("#tab-btn-mode-cloud")
    drv.wait_for(
        "!document.getElementById('setup-pane-cloud').classList.contains('hidden')",
        "Setup Tab 2 (#setup-pane-cloud) visible",
    )

    # Check Claude Desktop details collapsed when Claude Desktop isn't installed
    claude_state = drv.eval(
        """(async () => {
          const tok = document.querySelector('meta[name="local-cpa-token"]')?.getAttribute('content') || '';
          const r = await fetch('/api/doctor', { headers: { 'X-LocalCPA-Token': tok } });
          const doc = await r.json();
          const det = document.getElementById('setup-claude-desktop-details');
          return {
            installed: Boolean(doc && doc.claude_desktop && doc.claude_desktop.installed),
            detailsOpen: Boolean(det && det.open),
          };
        })()""",
        await_promise=True,
    )
    claude_ok = (not claude_state["detailsOpen"]) if (not claude_state["installed"]) else bool(claude_state["detailsOpen"])
    suite.record(
        "J4: #setup-claude-desktop-details collapsed when Claude Desktop is not installed",
        claude_ok,
        f"claude_installed={claude_state['installed']}, details.open={claude_state['detailsOpen']}",
    )

    # Click Copy Prompt for Your AI Agent
    drv.click("#btn-setup-copy-prompt")
    drv.wait_for(
        """(() => {
          const el = document.getElementById('setup-action-result');
          return Boolean(el && !el.classList.contains('hidden') && el.innerText.trim().length > 0);
        })()""",
        "#setup-action-result confirmation after Copy Prompt",
    )
    copy_msg = str(drv.eval("(document.getElementById('setup-action-result') || {}).innerText.trim()"))
    suite.record(
        "J4: Copy Prompt for Your AI Agent displays confirmation",
        bool(copy_msg),
        f"result={copy_msg[:80]!r}",
    )

    # Open Support Diagnostics
    drv.click("#setup-support-details > summary")
    drv.wait_for(
        "Boolean(document.getElementById('setup-support-details')?.open)",
        "#setup-support-details expanded",
    )
    sup_text = str(drv.eval("(document.getElementById('setup-doctor-summary') || {}).innerText.trim()"))
    suite.record(
        "J4: Support Diagnostics expands with redacted local doctor info",
        ("Version:" in sup_text) or ("Local Vault" in sup_text),
        f"summary={sup_text.splitlines()[0][:80] if sup_text else ''!r}",
    )

    # Close Setup modal via Escape
    drv.press_escape()
    setup_closed = bool(drv.eval("document.getElementById('modal-setup').classList.contains('hidden')"))
    suite.record(
        "J4: Setup & Connections modal closes via Escape",
        setup_closed,
        "hidden after Escape" if setup_closed else "#modal-setup remained open after Escape",
    )
    if not setup_closed:
        drv.click('#modal-setup [data-close-modal="modal-setup"]')

    drv.check_telemetry(suite, "J4 Setup & Connections Modal")


def run_journey_5_classic_view_and_tabs(
    drv: BrowserDriver,
    suite: CheckSuite,
) -> None:
    """Journey 5: Toggle Dark Mode + Classic View via ⋯ menu & verify all 7 Classic tabs."""
    print("\n--- Journey 5: Classic View & All 7 Tabs (Dark Mode) ---", flush=True)

    drv.set_viewport(1280, 800)

    # Toggle Dark Mode via ⋯ menu
    drv.click("#topbar-menu > summary")
    drv.wait_for("Boolean(document.getElementById('topbar-menu')?.open)", "⋯ menu open for Dark Mode")
    drv.click("#btn-toggle-theme")
    drv.wait_for("document.body.classList.contains('theme-dark')", "Dark Mode enabled via ⋯ menu")
    suite.record("J5: Toggle Dark Mode via ⋯ menu", True, "body.theme-dark active")

    # Toggle Classic View via ⋯ menu
    drv.click("#topbar-menu > summary")
    drv.wait_for("Boolean(document.getElementById('topbar-menu')?.open)", "⋯ menu open for Classic View")
    drv.click("#btn-toggle-view-mode")
    drv.wait_for(
        """(() => {
          const nav = document.getElementById('classic-nav');
          const main = document.getElementById('classic-main');
          const ag = document.getElementById('agent-shell');
          return Boolean(
            nav && !nav.classList.contains('hidden') &&
            main && !main.classList.contains('hidden') &&
            ag && ag.classList.contains('hidden')
          );
        })()""",
        "Classic View visible",
    )
    suite.record("J5: Toggle Classic View via ⋯ menu", True, "#classic-nav & #classic-main active")

    classic_tabs = [
        ("firm", "1. Firm / Home"),
        ("review", "2. Statements & Review"),
        ("reconcile", "3. Reconcile"),
        ("reports", "4. Workpapers & Reports"),
        ("tax", "5. 1099s & Tax Planner"),
        ("ask", "6. Ask (Read-Only)"),
        ("advanced", "7. Institutional / Advanced"),
    ]

    for tab_id, label in classic_tabs:
        drv.click(f'#classic-nav button[data-tab="{tab_id}"]')
        drv.wait_for(
            f"""(() => {{
              const sec = document.getElementById('tab-{tab_id}');
              return Boolean(sec && sec.classList.contains('active'));
            }})()""",
            f"Classic tab {label}",
        )
        time.sleep(0.25)
        drv.cdp.drain_events(0.10)
        ovf = int(drv.eval("Math.max(0, Math.round(document.documentElement.scrollWidth - window.innerWidth))"))
        drv.screenshot(f"j5_classic_{tab_id}")
        suite.record(
            f"J5: Classic tab {label} renders with 0px overflow",
            ovf == 0,
            f"overflow={ovf}px",
        )

        if tab_id == "advanced":
            for adv_id, adv_label in (
                ("ledger", "Manual / GASB Ledger"),
                ("rag", "Hybrid Standards RAG"),
                ("calc", "Deterministic Calculators"),
            ):
                drv.click(f'#adv-subtabs button[data-adv="{adv_id}"]')
                drv.wait_for(
                    f"Boolean(document.getElementById('adv-{adv_id}')?.classList.contains('active'))",
                    f"Advanced subtab {adv_label}",
                )
                if adv_id == "ledger":
                    try:
                        drv.wait_for(
                            "Boolean((document.getElementById('ledger-status') || {}).innerText.trim().length > 0)",
                            "Manual / GASB Ledger summary response",
                            timeout=8.0,
                        )
                    except TimeoutError:
                        pass
                elif adv_id == "rag":
                    try:
                        drv.wait_for(
                            "Boolean(!((document.getElementById('rag-stats') || {}).innerText || '').includes('Loading index status'))",
                            "Hybrid Standards RAG stats response",
                            timeout=8.0,
                        )
                    except TimeoutError:
                        pass
                else:
                    time.sleep(0.15)
                drv.cdp.drain_events(0.10)
                sub_ovf = int(drv.eval("Math.max(0, Math.round(document.documentElement.scrollWidth - window.innerWidth))"))
                suite.record(
                    f"J5: Advanced subtab {adv_label} renders with 0px overflow",
                    sub_ovf == 0,
                    f"overflow={sub_ovf}px",
                )

    drv.check_telemetry(suite, "J5 Classic View & All 7 Tabs")


def _wait_for_server_health(base_url: str, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{base_url}/api/health", timeout=1.0) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.08)
    raise RuntimeError(f"LocalCPA test server did not become healthy at {base_url}")


def _wait_for_chrome_ws(debug_port: int, timeout: float = 12.0) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            raw = urllib.request.urlopen(f"http://127.0.0.1:{debug_port}/json/list", timeout=1.0).read()
            targets = json.loads(raw)
            pages = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
            if pages:
                return str(pages[0]["webSocketDebuggerUrl"])
        except Exception:
            time.sleep(0.12)
    raise RuntimeError("Timed out waiting for headless Chrome CDP endpoint")


def run_suite(args: argparse.Namespace) -> int:
    chrome_bin = find_chrome_binary(args.chrome)
    if not chrome_bin:
        print(
            "Error: Google Chrome / Chromium not found. Pass --chrome /path/to/chrome "
            "or set LOCALCPA_CHROME_BIN.",
            file=sys.stderr,
        )
        return 2

    tmpdir = Path(tempfile.mkdtemp(prefix="localcpa_e2e_chrome_"))
    data_dir = tmpdir / "data"
    chrome_profile = tmpdir / "chrome_profile"
    save_dir = tmpdir / "native_saves"
    csv_dir = tmpdir / "csv_fixtures"
    for d in (data_dir, chrome_profile, save_dir, csv_dir):
        d.mkdir(parents=True, exist_ok=True)

    srv = create_server(
        host="127.0.0.1",
        port=0,
        ledger_path=data_dir / "ledger.sqlite",
        rag_path=data_dir / "rag.sqlite",
        data_dir=data_dir,
        allow_shutdown=False,
    )
    actual_port = int(srv.server_address[1])
    base_url = f"http://127.0.0.1:{actual_port}"

    saved_files: list[dict[str, Any]] = []
    save_lock = threading.Lock()

    def mock_native_save(filename: str, raw_bytes: bytes, req_tok: str) -> dict[str, Any]:
        token_ok = bool(req_tok) and hmac.compare_digest(req_tok, srv.session_token)
        safe_name = Path(filename or "localcpa_export.bin").name
        with save_lock:
            idx = len(saved_files)
            dest = save_dir / f"{idx:02d}_{safe_name}"
            dest.write_bytes(raw_bytes)
            saved_files.append(
                {
                    "filename": safe_name,
                    "size": len(raw_bytes),
                    "magic": raw_bytes[:4],
                    "token_valid": token_ok,
                    "path": str(dest),
                }
            )
        if not token_ok:
            return {"ok": False, "saved": False, "error": "Invalid X-LocalCPA-Token"}
        return {
            "ok": True,
            "saved": True,
            "filename": safe_name,
            "path": str(dest),
            "bytes": len(raw_bytes),
        }

    srv.native_save_handler = mock_native_save

    srv_thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
    srv_thread.start()

    debug_port = _pick_free_port()
    chrome_proc: subprocess.Popen[bytes] | None = None
    cdp: MiniCDP | None = None
    suite = CheckSuite(strict=bool(args.strict))
    recorder = TelemetryRecorder()

    try:
        _wait_for_server_health(base_url)
        print(f"Booted ephemeral LocalCPA server at {base_url} (temp data_dir={data_dir})", flush=True)

        chrome_proc = subprocess.Popen(
            [
                chrome_bin,
                "--headless=new",
                f"--remote-debugging-port={debug_port}",
                f"--user-data-dir={chrome_profile}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-gpu",
                "--hide-scrollbars",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        ws_url = _wait_for_chrome_ws(debug_port)
        cdp = MiniCDP(ws_url, timeout=max(20.0, float(args.timeout)), on_event=recorder.ingest)
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        cdp.call("Log.enable")
        cdp.call("Network.enable")
        cdp.call("DOM.enable")
        cdp.call("Page.addScriptToEvaluateOnNewDocument", {"source": CSP_HOOK_JS})
        try:
            cdp.call(
                "Browser.grantPermissions",
                {
                    "origin": base_url,
                    "permissions": ["clipboardReadWrite", "clipboardSanitizedWrite"],
                },
            )
        except Exception:
            pass

        screenshots_dir = Path(args.screenshots) if args.screenshots else None
        drv = BrowserDriver(
            cdp,
            recorder,
            default_timeout=float(args.timeout),
            screenshots_dir=screenshots_dir,
        )

        journeys: list[tuple[str, Callable[[], None]]] = [
            ("Journey 1 (Fresh Launch)", lambda: run_journey_1_fresh_launch(drv, base_url, suite)),
            (
                "Journey 2 (Sample Client Agent Flow)",
                lambda: run_journey_2_sample_client_agent_flow(drv, suite, saved_files, save_lock),
            ),
            (
                "Journey 3 (Tie-Out Honesty & Cross-Client Isolation)",
                lambda: run_journey_3_tieout_variance_and_isolation(drv, suite, csv_dir),
            ),
            ("Journey 4 (Setup & Connections Modal)", lambda: run_journey_4_setup_and_connections(drv, suite)),
            ("Journey 5 (Classic View & All 7 Tabs)", lambda: run_journey_5_classic_view_and_tabs(drv, suite)),
        ]

        for jname, fn in journeys:
            try:
                fn()
            except Exception as exc:
                suite.record(f"{jname}: unhandled runner exception", False, f"{type(exc).__name__}: {exc}")

        return suite.print_summary()
    finally:
        if cdp is not None:
            cdp.close()
        if chrome_proc is not None:
            chrome_proc.terminate()
            try:
                chrome_proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                chrome_proc.kill()
        try:
            srv.shutdown()
        except Exception:
            pass
        try:
            srv.server_close()
        except Exception:
            pass
        if not args.keep_temp:
            shutil.rmtree(tmpdir, ignore_errors=True)
        else:
            print(f"Kept temporary directory for inspection: {tmpdir}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Zero-dependency headless Chrome E2E test suite for LocalCPA Web UI."
    )
    ap.add_argument(
        "--strict",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Strict mode (default: on). Exit 0 only if every functional, layout, and telemetry check passes.",
    )
    ap.add_argument(
        "--chrome",
        default="",
        help="Optional explicit path to Google Chrome / Chromium binary.",
    )
    ap.add_argument(
        "--timeout",
        type=float,
        default=20.0,
        help="Per-wait timeout in seconds (default: 20.0).",
    )
    ap.add_argument(
        "--screenshots",
        default="",
        help="Optional directory to save debug PNG screenshots for each journey.",
    )
    ap.add_argument(
        "--keep-temp",
        action="store_true",
        help="Preserve temporary data_dir and native-save files after exit for debugging.",
    )
    return run_suite(ap.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
