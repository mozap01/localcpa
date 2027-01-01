"""
Global LocalCPA User Preferences and Per-Client Context storage.

Pure Python stdlib, zero cloud egress, strict `0600` local persistence.
- Global app & AI behavior preferences live in `<data_dir>/preferences.json`.
- Per-client context (`account_mix`, `industry`, `business_summary`) lives in
  each workspace's `ext_meta` table (and syncs `industry` to `firm.sqlite`).
"""
from __future__ import annotations

import json
import os
import tempfile
import urllib.parse
from pathlib import Path
from typing import Any, Dict, Optional

from .ledger import _safe_rollback, _utc_now_iso
from .net_guard import resolve_and_validate_ips
from .schema_smb import has_smb_schema
from .workspaces import (
    _firm_db_for,
    open_firm_db,
    open_workspace_ledger,
    open_workspace_ledger_ro,
)

VALID_AI_SPEED_MODES = frozenset({"auto", "fast", "accurate"})
VALID_AI_STRICTNESS = frozenset({"conservative", "balanced", "assertive"})
VALID_ACCOUNT_MIX = frozenset({"business_only", "commingled", "personal"})
VALID_TEXT_SIZES = frozenset({"normal", "large", "xlarge"})

DEFAULT_PREFERENCES: Dict[str, Any] = {
    "auto_classify_on_upload": True,
    "ai_speed_mode": "auto",
    "ai_strictness": "balanced",
    "upload_sound": True,
    "default_preparer": "cpa",
    "text_size": "normal",
    "lan_server_enabled": False,
    "lan_server_url": "",
    "lan_server_model": "",
}


def normalize_lan_server_url(raw_url: str) -> str:
    """Validate and normalize a private Office LAN (RFC-1918 / loopback) OpenAI-compatible base URL."""
    clean = str(raw_url or "").strip()
    if not clean:
        return ""
    if len(clean) > 240:
        raise ValueError("Office LAN server URL must be 240 characters or fewer.")
    if "\\" in clean or any(ord(ch) < 32 or ord(ch) == 127 for ch in clean):
        raise ValueError("Office LAN server URL contains invalid characters.")

    if "://" not in clean:
        clean = "http://" + clean
    else:
        scheme_prefix = clean.split("://", 1)[0].lower()
        if scheme_prefix not in ("http", "https"):
            raise ValueError("Office LAN server URL must start with http:// or https://.")

    if len(clean) > 240:
        raise ValueError("Office LAN server URL must be 240 characters or fewer.")
    if "?" in clean or "#" in clean:
        raise ValueError("Office LAN server URL must not contain query parameters or fragments.")

    parsed = urllib.parse.urlparse(clean)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Invalid Office LAN server URL (expected http:// or https:// with hostname).")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Office LAN server URL must not include username or password credentials.")
    if parsed.query or parsed.fragment:
        raise ValueError("Office LAN server URL must not contain query parameters or fragments.")
    try:
        explicit_port = parsed.port
    except ValueError as exc:
        raise ValueError(f"Invalid port in Office LAN server URL: {exc}") from exc
    if explicit_port is not None and (explicit_port <= 0 or explicit_port > 65535):
        raise ValueError(f"Invalid port {explicit_port} in Office LAN server URL.")

    scheme = parsed.scheme.lower()
    host = parsed.hostname.strip().lower().strip("[]")
    host_netloc = f"[{host}]" if ":" in host else host
    netloc = f"{host_netloc}:{explicit_port}" if explicit_port is not None else host_netloc

    path = (parsed.path or "").rstrip("/")
    if not path.endswith("/v1") and not path.endswith("/api"):
        path = f"{path}/v1"

    canonical = f"{scheme}://{netloc}{path}"
    if len(canonical) > 240:
        raise ValueError("Office LAN server URL must be 240 characters or fewer.")

    # Strictly enforce RFC-1918 private LAN or loopback (blocks public internet, public FQDNs & 169.254.169.254)
    resolve_and_validate_ips(canonical, allow_private_lan=True)
    return canonical


def _preferences_path(data_dir: Optional[Path] = None) -> Path:
    if data_dir is not None:
        return Path(data_dir).expanduser().resolve() / "preferences.json"
    return _firm_db_for(None).parent.parent / "preferences.json"


def _normalize_preferences(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    out = dict(DEFAULT_PREFERENCES)
    if not isinstance(raw, dict):
        return out
    if "auto_classify_on_upload" in raw:
        out["auto_classify_on_upload"] = bool(raw["auto_classify_on_upload"])
    if "upload_sound" in raw:
        out["upload_sound"] = bool(raw["upload_sound"])
    mode = str(raw.get("ai_speed_mode", out["ai_speed_mode"]) or "").strip().lower()
    if mode in VALID_AI_SPEED_MODES:
        out["ai_speed_mode"] = mode
    strict = str(raw.get("ai_strictness", out["ai_strictness"]) or "").strip().lower()
    if strict in VALID_AI_STRICTNESS:
        out["ai_strictness"] = strict
    tsize = str(raw.get("text_size", out["text_size"]) or "").strip().lower()
    if tsize in VALID_TEXT_SIZES:
        out["text_size"] = tsize
    prep = str(raw.get("default_preparer", out["default_preparer"]) or "").strip()
    if prep:
        out["default_preparer"] = prep[:64]
    if "lan_server_enabled" in raw:
        out["lan_server_enabled"] = bool(raw["lan_server_enabled"])
    lan_url = str(raw.get("lan_server_url", out["lan_server_url"]) or "").strip()
    if lan_url:
        try:
            out["lan_server_url"] = normalize_lan_server_url(lan_url)
        except ValueError:
            out["lan_server_url"] = ""
            out["lan_server_enabled"] = False
    lan_model = str(raw.get("lan_server_model", out["lan_server_model"]) or "").strip()
    if lan_model:
        out["lan_server_model"] = lan_model[:120]
    if not out["lan_server_url"]:
        out["lan_server_enabled"] = False
    return out


def load_preferences(data_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Read global LocalCPA preferences (returns defaults if missing or unreadable)."""
    path = _preferences_path(data_dir)
    if not path.exists():
        return dict(DEFAULT_PREFERENCES)
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
        return _normalize_preferences(parsed)
    except Exception:
        return dict(DEFAULT_PREFERENCES)


def save_preferences(updates: Dict[str, Any], *, data_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Validate and atomically persist global preferences to `<data_dir>/preferences.json` (0600)."""
    if not isinstance(updates, dict):
        raise ValueError("Preferences payload must be a JSON object.")

    current = load_preferences(data_dir=data_dir)
    merged = dict(current)

    if "auto_classify_on_upload" in updates:
        merged["auto_classify_on_upload"] = bool(updates["auto_classify_on_upload"])
    if "upload_sound" in updates:
        merged["upload_sound"] = bool(updates["upload_sound"])
    if "ai_speed_mode" in updates:
        mode = str(updates["ai_speed_mode"] or "").strip().lower()
        if mode not in VALID_AI_SPEED_MODES:
            raise ValueError(f"Invalid ai_speed_mode {mode!r}; expected one of {sorted(VALID_AI_SPEED_MODES)}.")
        merged["ai_speed_mode"] = mode
    if "ai_strictness" in updates:
        strict = str(updates["ai_strictness"] or "").strip().lower()
        if strict not in VALID_AI_STRICTNESS:
            raise ValueError(f"Invalid ai_strictness {strict!r}; expected one of {sorted(VALID_AI_STRICTNESS)}.")
        merged["ai_strictness"] = strict
    if "text_size" in updates:
        tsize = str(updates["text_size"] or "").strip().lower()
        if tsize not in VALID_TEXT_SIZES:
            raise ValueError(f"Invalid text_size {tsize!r}; expected one of {sorted(VALID_TEXT_SIZES)}.")
        merged["text_size"] = tsize
    if "default_preparer" in updates:
        prep = " ".join(str(updates["default_preparer"] or "").split())[:64]
        merged["default_preparer"] = prep or "cpa"
    if "lan_server_url" in updates:
        raw_lan = str(updates["lan_server_url"] or "").strip()
        merged["lan_server_url"] = normalize_lan_server_url(raw_lan) if raw_lan else ""
    if "lan_server_model" in updates:
        merged["lan_server_model"] = " ".join(str(updates["lan_server_model"] or "").split())[:120]
    if "lan_server_enabled" in updates:
        merged["lan_server_enabled"] = bool(updates["lan_server_enabled"])

    if merged.get("lan_server_enabled"):
        if not merged.get("lan_server_url"):
            raise ValueError("lan_server_url is required when enabling Office LAN GPU server.")
        merged["lan_server_url"] = normalize_lan_server_url(str(merged["lan_server_url"]))

    normalized = _normalize_preferences(merged)
    path = _preferences_path(data_dir)
    parent_existed = path.parent.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    if not parent_existed:
        try:
            os.chmod(path.parent, 0o700)
        except OSError:
            pass
    payload = json.dumps(normalized, indent=2, sort_keys=True) + "\n"

    fd, tmp_name = tempfile.mkstemp(prefix=".preferences.", suffix=".tmp", dir=str(path.parent))
    try:
        try:
            os.chmod(tmp_name, 0o600)
        except OSError:
            pass
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp_name, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return normalized


def get_client_context(slug: str, *, data_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Read per-client AI & bookkeeping context from `ext_meta` (strictly read-only)."""
    con = open_workspace_ledger_ro(slug, data_dir=data_dir)
    try:
        if not has_smb_schema(con):
            return {
                "slug": slug,
                "account_mix": "business_only",
                "industry": "",
                "business_summary": "",
            }
        meta = {
            str(r["key"]): str(r["value"])
            for r in con.execute("SELECT key, value FROM ext_meta").fetchall()
        }
    finally:
        con.close()
    mix = meta.get("account_mix", "business_only").strip().lower()
    if mix not in VALID_ACCOUNT_MIX:
        mix = "business_only"
    return {
        "slug": slug,
        "account_mix": mix,
        "industry": meta.get("industry", "").strip(),
        "business_summary": meta.get("business_summary", "").strip(),
    }


def update_client_context(
    slug: str,
    *,
    account_mix: Optional[str] = None,
    industry: Optional[str] = None,
    business_summary: Optional[str] = None,
    data_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Persist per-client `account_mix`, `industry`, and `business_summary` into `ext_meta` (+ `firm.sqlite`)."""
    current = get_client_context(slug, data_dir=data_dir)

    next_mix = current["account_mix"]
    if account_mix is not None:
        cand = str(account_mix).strip().lower()
        if cand not in VALID_ACCOUNT_MIX:
            raise ValueError(f"Invalid account_mix {cand!r}; expected one of {sorted(VALID_ACCOUNT_MIX)}.")
        next_mix = cand

    next_industry = current["industry"]
    if industry is not None:
        next_industry = " ".join(str(industry).split())[:120]

    next_summary = current["business_summary"]
    if business_summary is not None:
        next_summary = " ".join(str(business_summary).split())[:1000]

    con = open_workspace_ledger(slug, data_dir=data_dir)
    in_tx = False
    try:
        con.execute("BEGIN IMMEDIATE")
        in_tx = True
        for k, v in (
            ("account_mix", next_mix),
            ("industry", next_industry),
            ("business_summary", next_summary),
            ("client_context_updated_at", _utc_now_iso()),
        ):
            con.execute("INSERT OR REPLACE INTO ext_meta(key, value) VALUES (?, ?)", (k, v))
        con.execute("COMMIT")
        in_tx = False
    except Exception:
        _safe_rollback(con, in_tx)
        raise
    finally:
        con.close()

    # Keep firm.sqlite `industry` column synchronized when present
    fcon = None
    try:
        fcon = open_firm_db(_firm_db_for(data_dir))
        fcon.execute(
            "UPDATE workspaces_registry SET industry = ?, updated_at = ? WHERE slug = ?",
            (next_industry, _utc_now_iso(), slug),
        )
        fcon.commit()
    except Exception:
        pass
    finally:
        if fcon is not None:
            fcon.close()

    return {
        "slug": slug,
        "account_mix": next_mix,
        "industry": next_industry,
        "business_summary": next_summary,
    }
