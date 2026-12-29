#!/usr/bin/env bash
# Deterministic localcpa.app (`site/`) preflight, direct-upload Cloudflare Pages deploy,
# and quoted-URL HTTP 200 + CSP verification (eliminates zsh `?v=N` globbing errors).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SITE_DIR="$REPO_ROOT/site"
DRY_RUN=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help)
      echo "Usage: deployments/deploy_site.sh [--dry-run]"
      exit 0
      ;;
    *) echo "Unknown argument: $1" >&2; exit 64 ;;
  esac
done

echo "=== 1. Running site/AEO/CSP unit tests (tests.test_boomer_proof_docs) ==="
PYTHONPATH="$REPO_ROOT/src" python3 -m unittest tests.test_boomer_proof_docs -q

echo "=== 2. Verifying ?v=<N> asset cache-bust consistency across site/ ==="
ACTIVE_ASSETS="$(python3 - "$SITE_DIR" <<'PY'
import re, sys
from pathlib import Path

site = Path(sys.argv[1])
asset_re = re.compile(r'(?:href|src)="(/(?:home\.css|styles\.css|theme\.js|home\.js|download\.js)(?:\?v=[^"]+)?)')
seen: dict[str, set[str]] = {}
for html in sorted(site.rglob("*.html")):
    txt = html.read_text(encoding="utf-8")
    for m in asset_re.finditer(txt):
        full = m.group(1)
        base = full.split("?", 1)[0]
        seen.setdefault(base, set()).add(full)

errors = []
chosen = []
for base, variants in sorted(seen.items()):
    if len(variants) > 1:
        errors.append(f"Inconsistent cache-bust query strings for {base}: {sorted(variants)}")
    v = next(iter(variants))
    if "?v=" not in v:
        errors.append(f"Missing ?v=<N> cache-bust query string on {v} (Cloudflare caches static assets 4h)")
    chosen.append(v)

if errors:
    for e in errors:
        print("ERROR:", e, file=sys.stderr)
    sys.exit(1)
print(" ".join(chosen))
PY
)"
echo "Verified consistent asset URLs: $ACTIVE_ASSETS"

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "[DRY RUN] Preflight passed; skipping wrangler pages deploy."
  exit 0
fi

echo "=== 3. Deploying site/ directly to Cloudflare Pages (project: localcpa, branch: main) ==="
if command -v wrangler >/dev/null 2>&1; then
  wrangler pages deploy "$SITE_DIR" --project-name localcpa --branch main
else
  (cd /tmp && npx wrangler pages deploy "$SITE_DIR" --project-name localcpa --branch main)
fi

echo "=== 4. Verifying live https://localcpa.app/ HTTP 200 & strict CSP ==="
for path in "/" "/download/" "/llms.txt" "/llms-full.txt" "/pricing/" $ACTIVE_ASSETS; do
  url="https://localcpa.app${path}"
  hdrs="$(curl -fsSI --retry 3 --retry-delay 2 --retry-all-errors "$url")"
  code="$(printf '%s\n' "$hdrs" | head -n 1 | awk '{print $2}')"
  if [[ "$code" != "200" ]]; then
    echo "ERROR: $url returned HTTP $code" >&2
    exit 1
  fi
  if [[ "$path" == "/" ]] && ! printf '%s\n' "$hdrs" | grep -qi "content-security-policy:"; then
    echo "ERROR: missing Content-Security-Policy header on $url" >&2
    exit 1
  fi
  echo "  [200 OK] $url"
done
echo "=== 5. Running 4-viewport light/dark headless Chrome QA on live https://localcpa.app/ ==="
if [[ -f "$HOME/.agents/skills/web-mobile-qa/scripts/cdp_qa.py" ]]; then
  python3 "$HOME/.agents/skills/web-mobile-qa/scripts/cdp_qa.py" "https://localcpa.app/"
fi
