# LocalCPA Desktop Release & Packaging Guide

LocalCPA has **zero third-party core runtime dependencies** (`pyproject.toml` keeps `dependencies = []`), which makes producing small, deterministic, `IRC § 7216`-safe desktop bundles for macOS and Windows straightforward.

## Privacy & Licensing Checklist Before Every Binary Release

1. **Zero AGPL / Copyleft Dependencies:** Core LocalCPA is Apache-2.0 stdlib-only. Do **not** bundle `pymupdf` (AGPL) inside binary releases. Official desktop releases bundle only MIT-licensed `pdfplumber` for optional digital-PDF bank-statement parsing.
2. **Strict `127.0.0.1` Binding:** `packaging/desktop_launcher.py` binds exclusively to `127.0.0.1` (default port `8742`, automatically falling back to an ephemeral loopback port if `8742` is occupied) and opens the local workbench in a native `pywebview` window (falling back to Edge `--app=` / system browser when needed).
3. **Zero Telemetry / Zero CDN:** All HTML/CSS/JS assets live inside `src/local_cpa/static/` and are served under a strict CSP with zero `'unsafe-inline'` and zero external network requests.
4. **Path-Confined `0600` Storage:** Client workspaces remain in `~/.local-cpa/books/<slug>/books.sqlite` (overridable via `LOCAL_CPA_HOME` or `--data-dir`).

---

## Reproducible Build (PyInstaller)

Install PyInstaller in an isolated **build-only** virtual environment (never add PyInstaller to `pyproject.toml` runtime dependencies):

```bash
python3 -m venv .venv-build
.venv-build/bin/pip install -e . "pyinstaller>=6.10" "pywebview>=5.0" certifi "pdfplumber>=0.11.0"
```

### macOS (`.app` & `.dmg` — Apple Silicon & Intel)

```bash
PYTHON_BIN=.venv-build/bin/python BUILD_DMG=1 bash packaging/build_macos.sh
```

- Output: `dist/LocalCPA.app` and architecture-tagged disk image (`dist/LocalCPA-<version>-macos-arm64.dmg` on Apple Silicon or `dist/LocalCPA-<version>-macos-x86_64.dmg` on Intel).
- Smoke test: `dist/LocalCPA.app/Contents/MacOS/LocalCPA-mcp --check-only` verifies native window backend resolution and loopback startup on `127.0.0.1` without launching the GUI.
- Signing & Apple notarization (local or CI):
  ```bash
  CODESIGN_IDENTITY="Developer ID Application: Your Firm (TEAMID)" \
  APPLE_API_KEY_PATH="$HOME/.keys/AuthKey_KEYID.p8" \
  APPLE_API_KEY_ID="KEYID" \
  APPLE_API_ISSUER_ID="ISSUER-UUID" \
  BUILD_DMG=1 \
  PYTHON_BIN=.venv-build/bin/python bash packaging/build_macos.sh
  ```
- **CI integration (`.github/workflows/release-desktop.yml`):** When `MACOS_CERT_P12_BASE64`, `MACOS_CERT_PASSWORD`, `APPLE_API_KEY_P8_BASE64`, `APPLE_API_KEY_ID`, and `APPLE_API_ISSUER_ID` repository secrets are configured, `build-macos` automatically imports the Developer ID certificate into an ephemeral keychain, signs `LocalCPA.app` inside-out with hardened runtime entitlements (`packaging/entitlements.plist`), submits `LocalCPA-<version>-macos-{arm64,x86_64}.dmg` via `xcrun notarytool submit --wait`, and staples the ticket with `xcrun stapler staple`.

### Windows (`.exe` & Inno Setup Installer)

```powershell
$env:PYTHON_BIN = ".\.venv-build\Scripts\python.exe"
.\packaging\build_windows.ps1
```

- Output: `dist\LocalCPA\LocalCPA.exe` + `dist\LocalCPA\LocalCPA-mcp.exe` (one-directory bundle avoiding antivirus false positives common with self-extracting `--onefile` archives) and user-scope Inno Setup installer `dist\LocalCPA-Setup-<version>-win64.exe`.
- Smoke test: `dist\LocalCPA\LocalCPA-mcp.exe --check-only`.
- Split two-pass build flags (for external code signing between PyInstaller and Inno Setup):
  - `$env:SKIP_INNO_SETUP = "1"` builds and smoke-tests `dist\LocalCPA\` only, then exits before Inno Setup.
  - `$env:INNO_ONLY = "1"` skips PyInstaller and runs `ISCC.exe` against the already-built (and signed) `dist\LocalCPA\`.
- Local Authenticode signing (legacy PFX): set `WINDOWS_SIGN_CERT` and `WINDOWS_SIGN_PASSWORD` before running `build_windows.ps1`.
- **CI integration — Azure Artifact Signing (`.github/workflows/release-desktop.yml`):** Non-PR `build-windows` runs target GitHub Environment `windows-signing`, so Azure Entra ID's OIDC Federated Credential uses the single stable subject claim `repo:mozap01/localcpa:environment:windows-signing` across both `workflow_dispatch` on `main` and `release: published` tags (`v*`) while `pull_request` runs remain unenv'd and unsigned. When OIDC + Artifact Signing secrets (`AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AZURE_SIGNING_ENDPOINT`, `AZURE_SIGNING_ACCOUNT`, `AZURE_CERT_PROFILE`) are configured on non-PR runs, `build-windows` automatically executes a two-pass `azure/artifact-signing-action@v2` flow:
  1. Build `dist\LocalCPA\` (`SKIP_INNO_SETUP=1`) and sign `LocalCPA.exe` + `LocalCPA-mcp.exe` (Pass 1).
  2. Package `dist\LocalCPA-Setup-<version>-win64.exe` (`INNO_ONLY=1`, `REQUIRE_INNO_SETUP=1`) and sign the installer (Pass 2).
  3. Verify `(Get-AuthenticodeSignature $f).Status -eq 'Valid'` and RFC 3161 `TimeStamperCertificate` presence on all three executables before packaging the portable `.zip` fallback. When those secrets are unset (or on `pull_request` events), CI falls back cleanly to unsigned Windows builds.

---

## Optional: BeeWare Briefcase Alternative

If you prefer native OS installers (`.pkg` / `.msi`) generated via BeeWare Briefcase, point Briefcase's app entrypoint to `packaging/desktop_launcher.py:main`, include `src/local_cpa/{static,prompts,merchant_pack.json}`, and keep `requires = []` empty so the bundle remains 100% pure-stdlib.
