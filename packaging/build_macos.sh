#!/usr/bin/env bash
set -euo pipefail

# Build reproducible macOS LocalCPA.app (and optional signed + notarized .dmg) using PyInstaller.
# Requires a build-only venv with PyInstaller installed (never added to runtime deps).
#
# Optional signing & notarization environment variables:
#   CODESIGN_IDENTITY       - Apple Developer ID Application identity (e.g. "Developer ID Application: Name (TEAMID)")
#   NOTARY_KEYCHAIN_PROFILE - Local `xcrun notarytool store-credentials` profile name (e.g. "localcpa-notary")
#   APPLE_API_KEY_PATH      - Path to App Store Connect AuthKey_<KEYID>.p8 (for CI / headless notarization)
#   APPLE_API_KEY_ID        - App Store Connect API Key ID (required with APPLE_API_KEY_PATH)
#   APPLE_API_ISSUER_ID     - App Store Connect Issuer ID (required with APPLE_API_KEY_PATH)
#   BUILD_DMG=1             - Also build (and sign/notarize/staple if configured) dist/LocalCPA-<ver>-macos-<arch>.dmg
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PYTHON_BIN="${PYTHON_BIN:-python3}"
APP_VERSION="$("$PYTHON_BIN" -c "import sys; sys.path.insert(0, 'src'); import local_cpa; print(local_cpa.__version__)")"
ARCH="$(uname -m)"
ENTITLEMENTS="${CODESIGN_ENTITLEMENTS:-$ROOT_DIR/packaging/entitlements.plist}"
echo "Building LocalCPA v${APP_VERSION} for macOS (${ARCH})..."

"$PYTHON_BIN" -m PyInstaller --clean --noconfirm packaging/local_cpa.spec

APP_PATH="dist/LocalCPA.app"
echo "Built $APP_PATH"

# Smoke-test loopback startup and MCP CLI without opening a browser
"$APP_PATH/Contents/MacOS/LocalCPA-mcp" --check-only
"$APP_PATH/Contents/MacOS/LocalCPA-mcp" 1099b --help >/dev/null

notary_configured() {
  if [[ -n "${NOTARY_KEYCHAIN_PROFILE:-}" ]]; then
    return 0
  fi
  if [[ -n "${APPLE_API_KEY_PATH:-}" && -n "${APPLE_API_KEY_ID:-}" && -n "${APPLE_API_ISSUER_ID:-}" ]]; then
    return 0
  fi
  return 1
}

notary_submit_and_wait() {
  local artifact="$1"
  echo "Submitting ${artifact} to Apple notarization service..."
  if [[ -n "${NOTARY_KEYCHAIN_PROFILE:-}" ]]; then
    xcrun notarytool submit "$artifact" \
      --keychain-profile "$NOTARY_KEYCHAIN_PROFILE" \
      --wait
  else
    xcrun notarytool submit "$artifact" \
      --key "$APPLE_API_KEY_PATH" \
      --key-id "$APPLE_API_KEY_ID" \
      --issuer "$APPLE_API_ISSUER_ID" \
      --wait
  fi
}

if [[ -n "${CODESIGN_IDENTITY:-}" ]]; then
  if [[ ! -f "$ENTITLEMENTS" ]]; then
    echo "ERROR: Missing entitlements file: $ENTITLEMENTS" >&2
    exit 1
  fi
  echo "Signing $APP_PATH inside-out with Hardened Runtime (${CODESIGN_IDENTITY})..."

  # 1. Sign all nested Mach-O libraries/binaries inside Contents/ (excluding main executables signed below)
  while IFS= read -r -d '' bin_file; do
    if file -b "$bin_file" | grep -q 'Mach-O'; then
      codesign --force --options runtime --timestamp \
        --sign "$CODESIGN_IDENTITY" "$bin_file"
    fi
  done < <(find "$APP_PATH/Contents" -type f \
    ! -path "$APP_PATH/Contents/MacOS/LocalCPA" \
    ! -path "$APP_PATH/Contents/MacOS/LocalCPA-mcp" \
    -print0)

  # 2. Sign any nested .framework bundles bottom-up
  while IFS= read -r -d '' fw_dir; do
    codesign --force --options runtime --timestamp \
      --sign "$CODESIGN_IDENTITY" "$fw_dir"
  done < <(find "$APP_PATH/Contents" -depth -type d -name '*.framework' -print0)

  # 3. Sign main executables with Hardened Runtime entitlements
  for main_bin in "$APP_PATH/Contents/MacOS/LocalCPA-mcp" "$APP_PATH/Contents/MacOS/LocalCPA"; do
    codesign --force --options runtime --timestamp \
      --entitlements "$ENTITLEMENTS" \
      --sign "$CODESIGN_IDENTITY" "$main_bin"
  done

  # 4. Sign the top-level .app bundle last
  codesign --force --options runtime --timestamp \
    --entitlements "$ENTITLEMENTS" \
    --sign "$CODESIGN_IDENTITY" "$APP_PATH"

  codesign --verify --deep --strict --verbose=2 "$APP_PATH"
  echo "Verified Hardened Runtime signature on $APP_PATH"

  # 5. Notarize & staple LocalCPA.app BEFORE packaging the DMG so offline installs carry a stapled ticket
  if notary_configured; then
    APP_ZIP="dist/LocalCPA-${APP_VERSION}-macos-${ARCH}-notary.zip"
    rm -f "$APP_ZIP"
    ditto -c -k --keepParent "$APP_PATH" "$APP_ZIP"
    notary_submit_and_wait "$APP_ZIP"
    rm -f "$APP_ZIP"
    xcrun stapler staple "$APP_PATH"
    xcrun stapler validate "$APP_PATH"
    spctl -a -vv -t exec "$APP_PATH"
    echo "Notarized and stapled $APP_PATH"
  fi
fi

if [[ "${BUILD_DMG:-0}" == "1" ]]; then
  DMG_PATH="dist/LocalCPA-${APP_VERSION}-macos-${ARCH}.dmg"
  STAGE_DIR="dist/dmg-stage"
  rm -rf "$STAGE_DIR"
  mkdir -p "$STAGE_DIR"
  cp -R "$APP_PATH" "$STAGE_DIR/"
  ln -s /Applications "$STAGE_DIR/Applications"
  sync
  DMG_OK=0
  for attempt in 1 2 3 4 5; do
    rm -f "$DMG_PATH"
    if hdiutil create -volname "LocalCPA" -srcfolder "$STAGE_DIR" -ov -format UDZO "$DMG_PATH"; then
      DMG_OK=1
      break
    fi
    echo "WARN: hdiutil create failed on attempt ${attempt}/5 (transient Spotlight/XProtect lock); retrying in $((attempt * 2))s..." >&2
    sleep $((attempt * 2))
  done
  if [[ "$DMG_OK" != "1" ]]; then
    echo "ERROR: hdiutil create failed after 5 attempts." >&2
    exit 1
  fi
  rm -rf "$STAGE_DIR"

  if [[ -n "${CODESIGN_IDENTITY:-}" ]]; then
    echo "Signing $DMG_PATH..."
    codesign --force --timestamp --sign "$CODESIGN_IDENTITY" "$DMG_PATH"
    codesign --verify --verbose=2 "$DMG_PATH"

    if notary_configured; then
      notary_submit_and_wait "$DMG_PATH"
      xcrun stapler staple "$DMG_PATH"
      xcrun stapler validate "$DMG_PATH"
      spctl -a -vv -t open --context context:primary-signature "$DMG_PATH"
      echo "Notarized and stapled $DMG_PATH"
    fi
  fi

  shasum -a 256 "$DMG_PATH"
fi
