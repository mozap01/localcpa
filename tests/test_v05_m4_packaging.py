"""Tests for LocalCPA v0.5.0 M4: Cross-Platform Packaging Prep, Version & Zero-Dep Invariants."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from local_cpa import __version__

ROOT = Path(__file__).resolve().parents[1]


class TestPackagingAndReleasePrep(unittest.TestCase):
    def test_version_and_zero_core_dependencies(self) -> None:
        self.assertEqual(__version__, "0.6.3")
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('version = "0.6.3"', pyproject)
        self.assertIn("dependencies = []", pyproject)

    def test_packaging_artifacts_exist_and_exclude_agpl_bloat(self) -> None:
        spec_path = ROOT / "packaging" / "local_cpa.spec"
        launcher_path = ROOT / "packaging" / "desktop_launcher.py"
        mac_script = ROOT / "packaging" / "build_macos.sh"
        mac_entitlements = ROOT / "packaging" / "entitlements.plist"
        win_script = ROOT / "packaging" / "build_windows.ps1"
        win_iss = ROOT / "packaging" / "localcpa_windows.iss"
        release_wf = ROOT / ".github" / "workflows" / "release-desktop.yml"
        doc_path = ROOT / "docs" / "release-packaging.md"

        for p in (spec_path, launcher_path, mac_script, mac_entitlements, win_script, win_iss, release_wf, doc_path):
            self.assertTrue(p.is_file(), f"Missing packaging artifact: {p}")

        entitlements_txt = mac_entitlements.read_text(encoding="utf-8")
        self.assertIn("com.apple.security.cs.allow-unsigned-executable-memory", entitlements_txt)
        self.assertIn("com.apple.security.cs.disable-library-validation", entitlements_txt)
        self.assertIn("com.apple.security.device.audio-input", entitlements_txt)

        mac_script_txt = mac_script.read_text(encoding="utf-8")
        self.assertNotIn("codesign --deep", mac_script_txt)
        self.assertIn("xcrun notarytool submit", mac_script_txt)
        self.assertIn("xcrun stapler staple", mac_script_txt)
        self.assertIn("hdiutil create", mac_script_txt)

        win_script_txt = win_script.read_text(encoding="utf-8")
        self.assertIn("SKIP_INNO_SETUP", win_script_txt)
        self.assertIn("INNO_ONLY", win_script_txt)
        self.assertIn("REQUIRE_INNO_SETUP", win_script_txt)
        self.assertIn("WINDOWS_SIGN_CERT", win_script_txt)

        win_iss_txt = win_iss.read_text(encoding="utf-8")
        self.assertIn(f'#define AppVersion "{__version__}"', win_iss_txt)

        wf_txt = release_wf.read_text(encoding="utf-8")
        for token in (
            "id-token: write",
            "azure/login@v2",
            "azure/artifact-signing-action@v2",
            "signing-account-name:",
            "certificate-profile-name:",
            "AZURE_SIGNING_ENDPOINT",
            "AZURE_SIGNING_ACCOUNT",
            "AZURE_CERT_PROFILE",
            "SKIP_INNO_SETUP",
            "INNO_ONLY",
            "Get-AuthenticodeSignature",
            "TimeStamperCertificate",
            "windows-signing",
            '$env:EVENT_NAME -ne "pull_request"',
            "enabled=false",
            "steps.azure_sign.outputs.enabled == 'true'",
        ):
            self.assertIn(token, wf_txt, f"release-desktop.yml missing Azure signing token {token!r}")
        self.assertEqual(wf_txt.count("azure/artifact-signing-action@v2"), 2)
        self.assertEqual(wf_txt.count("files-folder-recurse: false"), 2)

        spec_txt = spec_path.read_text(encoding="utf-8")
        self.assertIn("local_cpa/static", spec_txt)
        self.assertIn("merchant_pack.json", spec_txt)
        self.assertIn('"pymupdf"', spec_txt)  # excluded from binary bundle
        self.assertIn("LocalCPA.app", spec_txt)

    def test_desktop_launcher_check_only_binds_loopback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
            p = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "packaging" / "desktop_launcher.py"),
                    "--port",
                    "0",
                    "--data-dir",
                    td,
                    "--no-browser",
                    "--check-only",
                ],
                capture_output=True,
                text=True,
                env=env,
                check=True,
            )
            self.assertIn("desktop check OK", p.stdout)
            self.assertIn("http://127.0.0.1:", p.stdout)


if __name__ == "__main__":
    unittest.main()
