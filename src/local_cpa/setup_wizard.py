"""
LocalCPA Setup Wizard & Environment Doctor (`localcpa doctor`, `localcpa setup`).
Makes connecting LocalCPA to local-only agents (omp, Ollama, llama.cpp) a 1-command
experience while enforcing an explicit IRC § 7216 cloud-egress acknowledgement gate
before wiring cloud-backed MCP clients (Claude Desktop, Claude Code, Cursor, Grok, Codex).
"""
from __future__ import annotations

import json
import os
import platform
import re
import secrets
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import __version__, get_data_dir, get_default_ledger_path, get_default_rag_db_path
from .ledger import init_ledger, verify_chain
from .net_guard import pinned_urlopen, resolve_and_validate_ips
from .rag import rag_stats

CLOUD_MCP_CLIENTS = frozenset({"claude", "claude-code", "cursor", "grok", "codex"})

_CLOUD_SYNC_MARKERS: Tuple[Tuple[str, str], ...] = (
    ("onedrive", "OneDrive"),
    ("dropbox", "Dropbox"),
    ("google drive", "Google Drive"),
    ("googledrive", "Google Drive"),
    ("mobile documents", "iCloud Drive"),
    ("icloud", "iCloud Drive"),
    ("box sync", "Box Sync"),
)


class CloudEgressPermissionError(PermissionError, ValueError):
    """Raised when a cloud-backed MCP client is configured without IRC § 7216 acknowledgement."""


def _cloud_egress_warning(client: str) -> str:
    c_norm = client.lower().strip()
    label_map = {
        "claude": "Claude Desktop",
        "claude-code": "Claude Code CLI",
        "cursor": "Cursor",
        "grok": "Grok Bot / Grok CLI",
        "codex": "OpenAI Codex / Claude Code",
    }
    label = label_map.get(c_norm, client)
    if c_norm == "claude-code":
        base = (
            "IRC § 7216 / Treas. Reg. § 301.7216-1(b)(5) Cloud Egress Warning: "
            "Even though Claude Code CLI runs locally on your PC (local hands), its AI brain runs in "
            "Anthropic's cloud and transmits every file and MCP tool payload it reads (including client "
            "Tax Return Information [TRI]) to Anthropic servers. For paid tax preparers, this requires "
            "standalone signed written taxpayer consent (Rev. Proc. 2013-14). For zero cloud egress, use "
            "`localcpa web` with local Ollama/llama.cpp on 127.0.0.1 or a local-only client (`omp`)."
        )
        return (
            f"{base} Never run `claude --dangerously-skip-permissions` on a machine with client tax files. "
            f"To scaffold a locked LocalCPA sandbox folder anyway, pass `--acknowledge-cloud-egress` (`acknowledge_cloud_egress=True`)."
        )
    base = (
        f"IRC § 7216 / Treas. Reg. § 301.7216-1(b)(5) Cloud Egress Warning: "
        f"{label} transmits MCP tool inputs and outputs (including client ledger data / Tax Return Information [TRI]) "
        f"to third-party cloud servers, which constitutes a third-party disclosure under IRC § 7216 and may require "
        f"standalone written taxpayer consent (Rev. Proc. 2013-14). For zero cloud egress, use `localcpa web` "
        f"with local Ollama/llama.cpp on 127.0.0.1 or a local-only client (`omp`)."
    )
    if c_norm == "grok":
        return (
            f"{base} Business owners closing their own books may proceed directly; paid tax preparers handling "
            f"client TRI should obtain written taxpayer consent before connecting {label}."
        )
    return f"{base} To proceed anyway with {label}, pass `--acknowledge-cloud-egress` (`acknowledge_cloud_egress=True`)."


def detect_cloud_sync_folder(path: Path) -> Optional[str]:
    """
    Detect whether `path` resides inside a cloud-synced folder (OneDrive, Dropbox, Google Drive,
    iCloud, Box). Storing SQLite client vaults inside cloud-sync folders risks BOTH accidental
    cloud upload of client Tax Return Information AND SQLite WAL/hash-chain corruption.
    """
    low_parts = [p.lower() for p in path.parts]
    full_low = str(path).lower()
    for marker, label in _CLOUD_SYNC_MARKERS:
        if any(marker in part for part in low_parts) or marker in full_low:
            return (
                f"Cloud-Sync Folder Warning: Your LocalCPA data folder ({path}) appears to be inside {label}. "
                f"Cloud-synced folders can automatically upload client books to third-party servers and "
                f"corrupt local ledger databases. Store your LocalCPA data in a non-synced local folder "
                f"outside {label} (for example, C:\\LocalCPA-Data on Windows or a local folder outside Desktop/Documents)."
            )
    return None


def _probe_json(url: str, timeout: float = 1.5) -> Tuple[bool, Optional[Dict[str, Any]]]:
    try:
        with pinned_urlopen(url, allow_private_lan=False, timeout=timeout) as r:
            if not (200 <= r.status < 300):
                return False, None
            raw = r.read(262_144)
            try:
                parsed = json.loads(raw.decode("utf-8"))
                return True, parsed if isinstance(parsed, dict) else None
            except Exception:
                return True, None
    except urllib.error.HTTPError as exc:
        exc.close()
        return False, None
    except Exception:
        return False, None


def _probe_http(url: str, timeout: float = 1.5) -> bool:
    ok, _ = _probe_json(url, timeout=timeout)
    return ok


def _extract_models_from_payload(payload: Optional[Dict[str, Any]]) -> List[str]:
    if not isinstance(payload, dict):
        return []
    models: List[str] = []
    seen: set[str] = set()

    # Ollama `/api/tags` format: {"models": [{"name": "qwen3:8b", ...}]}
    ollama_models = payload.get("models")
    if isinstance(ollama_models, list):
        for item in ollama_models:
            if not isinstance(item, dict):
                continue
            mname = str(item.get("name") or item.get("model") or "").strip()
            if mname and mname not in seen:
                seen.add(mname)
                models.append(mname)

    # OpenAI `/v1/models` format: {"data": [{"id": "qwen3:8b", ...}]}
    openai_models = payload.get("data")
    if isinstance(openai_models, list):
        for item in openai_models:
            if not isinstance(item, dict):
                continue
            mid = str(item.get("id") or "").strip()
            if mid and mid not in seen:
                seen.add(mid)
                models.append(mid)

    return models


def detect_local_llm_endpoints(
    candidates: Optional[Sequence[Dict[str, Optional[str]]]] = None,
    timeout: float = 1.5,
) -> List[Dict[str, Any]]:
    """
    Probe standard localhost OpenAI-compatible & Ollama ports (strictly loopback 127.0.0.1).
    Returns online endpoints including `name`, `base_url`, `status`, and parsed `models: List[str]`.
    """
    probe_list: Sequence[Dict[str, Optional[str]]] = (
        candidates
        if candidates is not None
        else (
            {
                "name": "LocalCPA Managed AI (18090)",
                "base_url": "http://127.0.0.1:18090/v1",
                "health_url": "http://127.0.0.1:18090/health",
                "models_url": "http://127.0.0.1:18090/v1/models",
            },
            {
                "name": "llama.cpp (18080)",
                "base_url": "http://127.0.0.1:18080/v1",
                "health_url": "http://127.0.0.1:18080/health",
                "models_url": "http://127.0.0.1:18080/v1/models",
            },
            {
                "name": "llama.cpp (8080)",
                "base_url": "http://127.0.0.1:8080/v1",
                "health_url": "http://127.0.0.1:8080/health",
                "models_url": "http://127.0.0.1:8080/v1/models",
            },
            {
                "name": "Ollama (11434)",
                "base_url": "http://127.0.0.1:11434/v1",
                "health_url": "http://127.0.0.1:11434/api/tags",
                "models_url": None,
            },
            {
                "name": "LM Studio (1234)",
                "base_url": "http://127.0.0.1:1234/v1",
                "health_url": "http://127.0.0.1:1234/v1/models",
                "models_url": None,
            },
        )
    )
    found: List[Dict[str, Any]] = []
    for c in probe_list:
        health_url = c.get("health_url") or ""
        if not health_url:
            continue
        ok, payload = _probe_json(health_url, timeout=timeout)
        if not ok:
            continue
        models = _extract_models_from_payload(payload)
        models_url = c.get("models_url")
        if not models and models_url:
            m_ok, m_payload = _probe_json(models_url, timeout=timeout)
            if m_ok:
                models = _extract_models_from_payload(m_payload)
        found.append(
            {
                "name": str(c.get("name") or ""),
                "base_url": str(c.get("base_url") or ""),
                "status": "online",
                "models": models,
            }
        )
    return found


def macos_app_location_warning() -> Optional[str]:
    """
    Detect when a frozen macOS LocalCPA.app is running from App Translocation or a mounted DMG
    volume (`/Volumes/`), where wiring an absolute MCP path into Claude Desktop would break
    after eject or reboot.
    """
    if not getattr(sys, "frozen", False) or platform.system() != "Darwin":
        return None
    s = str(sys.executable).replace("\\", "/")
    if "/AppTranslocation/" in s or s.startswith("/Volumes/"):
        return (
            "LocalCPA is running from a temporary location (the disk image or Downloads). "
            "Quit LocalCPA, drag it into your Applications folder, open it from Applications, "
            "then click Connect again — otherwise the Claude connection breaks after a restart."
        )
    return None


def resolve_mcp_command(*, profile: str = "full", data_dir: Optional[Path] = None) -> Dict[str, Any]:
    """
    Return the most reliable command/args to launch localcpa-mcp (defaulting to `--profile full`
    so Claude Desktop and other MCP clients receive all 73 tools, including SMB & 1099-B).

    Handles frozen PyInstaller desktop builds (`sys.frozen`) by preferring the sibling
    console-enabled `LocalCPA-mcp.exe` (Windows) or `LocalCPA-mcp` (POSIX) binary rather than
    passing `-m local_cpa.mcp_server` to a frozen launcher.
    """
    eff_data_dir = str((Path(data_dir).expanduser().resolve() if data_dir is not None else get_data_dir()))
    env = {"LOCAL_CPA_HOME": eff_data_dir}

    if getattr(sys, "frozen", False):
        exe_path = Path(sys.executable).resolve()
        sibling_name = "LocalCPA-mcp.exe" if platform.system() == "Windows" else "LocalCPA-mcp"
        sibling = exe_path.parent / sibling_name
        if sibling.is_file():
            chosen = sibling
        elif platform.system() == "Windows" and exe_path.name.lower() == "localcpa.exe":
            # Never silently wire the windowless console=False LocalCPA.exe into stdio MCP!
            raise FileNotFoundError(
                f"Expected console MCP helper '{sibling}' alongside '{exe_path}', but it is missing "
                "(check Windows Defender quarantine or reinstall LocalCPA)."
            )
        else:
            chosen = exe_path
        return {
            "command": str(chosen),
            "args": ["mcp", "--profile", profile],
            "env": env,
        }

    exe = shutil.which("localcpa-mcp") or shutil.which("local-cpa-mcp")
    if exe:
        return {"command": exe, "args": ["--profile", profile], "env": env}
    return {
        "command": sys.executable,
        "args": ["-m", "local_cpa.mcp_server", "--profile", profile],
        "env": env,
    }


def _windows_claude_candidate_paths() -> List[Tuple[str, Path]]:
    """
    Return candidate `(kind, config_path)` pairs for Claude Desktop on Windows:
      1. Standard Roaming install (`%APPDATA%\\Claude\\claude_desktop_config.json`)
      2. Microsoft Store / MSIX virtualized install
         (`%LOCALAPPDATA%\\Packages\\Claude_*\\LocalCache\\Roaming\\Claude\\claude_desktop_config.json`)
    """
    candidates: List[Tuple[str, Path]] = []
    appdata = os.environ.get("APPDATA", "").strip()
    roaming_base = Path(appdata) if appdata else (Path.home() / "AppData" / "Roaming")
    candidates.append(("roaming", roaming_base / "Claude" / "claude_desktop_config.json"))

    localappdata = os.environ.get("LOCALAPPDATA", "").strip()
    local_base = Path(localappdata) if localappdata else (Path.home() / "AppData" / "Local")
    packages_dir = local_base / "Packages"
    if packages_dir.is_dir():
        try:
            for pkg in sorted(packages_dir.glob("Claude_*")):
                if pkg.is_dir():
                    candidates.append(
                        ("msix", pkg / "LocalCache" / "Roaming" / "Claude" / "claude_desktop_config.json")
                    )
        except OSError:
            pass
    return candidates


def detect_claude_desktop_configs() -> Dict[str, Any]:
    """
    Inspect Claude Desktop installation & config status across macOS, Linux, and Windows
    (including both standard Roaming and Microsoft Store / MSIX virtualized paths).
    """
    sys_name = platform.system()
    candidates: List[Tuple[str, Path]] = []
    if sys_name == "Darwin":
        candidates.append(
            ("macos", Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json")
        )
    elif sys_name == "Windows":
        candidates.extend(_windows_claude_candidate_paths())
    else:
        candidates.append(("linux", Path.home() / ".config" / "Claude" / "claude_desktop_config.json"))

    existing_dirs = [(kind, p) for kind, p in candidates if p.parent.is_dir() or p.is_file()]
    # On Windows, any detected MSIX Claude package (Packages\Claude_*) is an installed MSIX build
    # even before LocalCache\Roaming\Claude has been created on first launch!
    msix_entries = [(kind, p) for kind, p in candidates if kind == "msix"]
    roaming_entries = [(kind, p) for kind, p in existing_dirs if kind == "roaming"]

    # Prefer MSIX whenever a Windows Store/MSIX Claude package exists (current official installer);
    # otherwise fall back to first existing config dir or platform default.
    if msix_entries:
        active_path = msix_entries[0][1]
    elif existing_dirs:
        active_path = existing_dirs[0][1]
    else:
        active_path = candidates[0][1]

    if sys_name == "Darwin":
        installed = (
            Path("/Applications/Claude.app").is_dir()
            or (Path.home() / "Applications" / "Claude.app").is_dir()
        )
    elif sys_name == "Windows":
        local_base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        win_exe_installed = (
            (local_base / "AnthropicClaude" / "claude.exe").is_file()
            or (local_base / "Programs" / "Claude" / "Claude.exe").is_file()
        )
        # Existing Roaming\Claude only proves an installed app if it contains real Electron profile data
        # (not merely a claude_desktop_config.json pre-created by LocalCPA).
        roaming_has_profile = False
        for _, p in roaming_entries:
            try:
                others = [c for c in p.parent.iterdir() if c.name.lower() != "claude_desktop_config.json"]
                if others:
                    roaming_has_profile = True
                    break
            except OSError:
                pass
        installed = bool(msix_entries or win_exe_installed or roaming_has_profile)
    else:
        installed = bool(existing_dirs)

    has_entry = False
    stale_warning: Optional[str] = None
    if active_path.is_file():
        try:
            raw_txt = active_path.read_text(encoding="utf-8-sig").strip()
            cfg = json.loads(raw_txt) if raw_txt else {}
            servers = cfg.get("mcpServers") if isinstance(cfg, dict) else None
            if isinstance(servers, dict):
                lc_entry = servers.get("local-cpa") or servers.get("localcpa")
                if isinstance(lc_entry, dict):
                    has_entry = True
                    cmd = str(lc_entry.get("command") or "").strip()
                    if cmd and (os.sep in cmd or "/" in cmd or "\\" in cmd):
                        if not Path(cmd).exists():
                            stale_warning = f"Configured LocalCPA MCP command does not exist on disk: {cmd}"
        except Exception as exc:
            stale_warning = f"Could not parse existing Claude config JSON ({active_path.name}): {exc}"

    conflict_detected = bool(msix_entries and roaming_entries)
    return {
        "platform": sys_name,
        "installed": installed,
        "active_config_path": str(active_path),
        "candidate_paths": [str(p) for _, p in candidates],
        "msix_detected": bool(msix_entries),
        "conflict_detected": conflict_detected,
        "has_local_cpa_entry": has_entry,
        "stale_command_warning": stale_warning,
        "restart_instruction": (
            "On Windows, clicking X only minimizes Claude Desktop to the system tray. "
            "Right-click the Claude icon in the bottom-right system tray (^) -> Quit, then reopen Claude Desktop."
            if sys_name == "Windows"
            else "Fully quit Claude Desktop (Cmd+Q on macOS) and reopen it so it loads the LocalCPA connector."
        ),
    }


def client_config_path(client: str) -> Path:
    c = client.lower().strip()
    sys_name = platform.system()
    if c == "claude":
        if sys_name == "Windows":
            return Path(detect_claude_desktop_configs()["active_config_path"])
        if sys_name == "Darwin":
            return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
        return Path.home() / ".config" / "Claude" / "claude_desktop_config.json"
    if c == "cursor":
        return Path.home() / ".cursor" / "mcp.json"
    if c == "omp":
        return Path.home() / ".omp" / "agent" / "mcp.json"
    raise ValueError(f"Unsupported client '{client}'. Choose from: claude, claude-code, cursor, grok, codex, omp, print")


def _build_locked_claude_code_settings() -> Dict[str, Any]:
    """
    Safe zero-nagging Claude Code permission allowlist for CPA workstations.
    Auto-allows LocalCPA MCP tools while hard-denying Bash, arbitrary Write/Edit,
    and outbound WebFetch/WebSearch — eliminating any temptation to use
    `--dangerously-skip-permissions`.
    """
    return {
        "permissions": {
            "allow": [
                "mcp__local-cpa__*",
                "mcp__local_cpa__*",
                "mcp__localcpa__*",
            ],
            "deny": [
                "Bash",
                "Bash(*)",
                "Write",
                "Write(*)",
                "Edit",
                "Edit(*)",
                "MultiEdit",
                "MultiEdit(*)",
                "NotebookEdit",
                "NotebookEdit(*)",
                "WebFetch",
                "WebFetch(*)",
                "WebSearch",
                "WebSearch(*)",
            ],
        }
    }


def configure_mcp_client(
    client: str,
    dry_run: bool = False,
    *,
    acknowledge_cloud_egress: bool = False,
    bearer_token: Optional[str] = None,
    port: int = 8743,
    sandbox_dir: Optional[Path] = None,
    data_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Safely merge local-cpa into an MCP client's config JSON (creating a .bak backup first),
    or scaffold a locked sandbox folder for `claude-code`.

    Cloud-backed MCP clients (`claude`, `claude-code`, `cursor`, `grok`, `codex`) transmit MCP
    tool inputs/outputs to third-party cloud servers, triggering IRC § 7216 / Treas. Reg.
    § 301.7216-1(b)(5) TRI disclosure rules. `dry_run=True` previews the config with an
    `irc_7216_warning`, while real writes (`dry_run=False`) require `acknowledge_cloud_egress=True`.
    """
    entry = resolve_mcp_command(profile="full", data_dir=data_dir)
    c_norm = client.lower().strip()
    if not dry_run and c_norm in {"claude", "claude-code", "cursor", "omp"}:
        loc_warning = macos_app_location_warning()
        if loc_warning:
            raise RuntimeError(loc_warning)
    if c_norm == "print":
        return {
            "snippet": {"mcpServers": {"local-cpa": entry}},
            "privacy_notice": (
                "IRC § 7216 Notice: Pasting this MCP snippet into a cloud-backed client "
                "(e.g. Claude Desktop or Cursor) sends MCP tool outputs to third-party cloud "
                "servers (Treas. Reg. § 301.7216-1(b)(5)). For zero cloud egress on live client "
                "Tax Return Information (TRI), use `localcpa web` with local Ollama/llama.cpp "
                "or a local-only client such as `omp`."
            ),
        }
    is_cloud = c_norm in CLOUD_MCP_CLIENTS
    warning = _cloud_egress_warning(c_norm) if is_cloud else None
    if is_cloud and not dry_run and not acknowledge_cloud_egress:
        raise CloudEgressPermissionError(warning)

    if c_norm == "claude-code":
        eff_root = (Path(data_dir).expanduser().resolve() if data_dir is not None else get_data_dir())
        sb_dir = (Path(sandbox_dir).expanduser().resolve() if sandbox_dir is not None else (eff_root / "claude-sandbox"))
        inbox_dir = sb_dir / "inbox"
        mcp_entry = {
            **entry,
            "args": [*entry.get("args", []), "--inbox-dir", str(inbox_dir)],
        }
        mcp_json_obj = {"mcpServers": {"local-cpa": mcp_entry}}
        settings_obj = _build_locked_claude_code_settings()
        mcp_json_path = sb_dir / ".mcp.json"
        settings_path = sb_dir / ".claude" / "settings.json"

        res: Dict[str, Any] = {
            "client": "claude-code",
            "sandbox_dir": str(sb_dir),
            "inbox_dir": str(inbox_dir),
            "mcp_json_path": str(mcp_json_path),
            "settings_path": str(settings_path),
            "mcp_json": mcp_json_obj,
            "claude_settings": settings_obj,
            "dry_run": dry_run,
            "irc_7216_warning": warning,
            "cloud_egress_acknowledged": bool(acknowledge_cloud_egress),
            "safety_instructions": [
                f"Drop statement CSV/XLSX/PDF files into {inbox_dir}",
                f"Open your terminal in {sb_dir} and run plain `claude` (NEVER use `--dangerously-skip-permissions`).",
                "LocalCPA tools are pre-allowed; Bash, arbitrary file writes, and WebFetch are hard-denied by .claude/settings.json.",
                "Reminder: Claude Code's AI brain runs in Anthropic's cloud — use synthetic data first or ensure Rev. Proc. 2013-14 consent for live client TRI.",
            ],
        }
        if not dry_run:
            inbox_dir.mkdir(parents=True, exist_ok=True)
            settings_path.parent.mkdir(parents=True, exist_ok=True)
            mcp_json_path.write_text(json.dumps(mcp_json_obj, indent=2) + "\n", encoding="utf-8")
            settings_path.write_text(json.dumps(settings_obj, indent=2) + "\n", encoding="utf-8")
            res["written"] = True
        return res

    if c_norm == "grok":
        if not isinstance(port, int) or isinstance(port, bool) or not (1 <= port <= 65535):
            raise ValueError(f"Invalid MCP HTTP port: {port!r}. Must be an integer between 1 and 65535.")
        token = (bearer_token or "").strip() or secrets.token_hex(32)
        mcp_url = f"http://127.0.0.1:{port}/mcp"
        return {
            "client": "grok",
            "mode": "cli_instructions",
            "written": False,
            "dry_run": dry_run,
            "transport": "http",
            "url": mcp_url,
            "port": port,
            "bearer_token": token,
            "token_env_var": "LOCAL_CPA_MCP_TOKEN",
            "server_command": f"LOCAL_CPA_MCP_TOKEN={token} local-cpa mcp --transport http --port {port} --profile smb-agent",
            "register_command": f'grok mcp add --transport http --header "Authorization: Bearer {token}" local-cpa {mcp_url}',
            "irc_7216_warning": warning,
            "cloud_egress_acknowledged": bool(acknowledge_cloud_egress),
            "privacy_notice": (
                "Business owners closing their own books can connect Grok Bot directly. "
                "Paid tax preparers handling client TRI should note IRC § 7216 / Rev. Proc. 2013-14 consent rules."
            ),
        }
    if c_norm == "codex":
        agent_entry = resolve_mcp_command(profile="smb-agent", data_dir=data_dir)
        return {
            "client": "codex",
            "snippet": {"mcpServers": {"local-cpa-agent": agent_entry}},
            "dry_run": dry_run,
            "irc_7216_warning": warning,
            "cloud_egress_acknowledged": bool(acknowledge_cloud_egress),
            "privacy_notice": (
                "Even when Codex or Claude Code CLI runs locally on your PC, its AI brain runs in the cloud. "
                "Business owners closing their own books can connect directly; paid tax preparers handling "
                "client TRI must obtain standalone written consent under IRC § 7216 / Rev. Proc. 2013-14."
            ),
        }

    cfg_path = client_config_path(client)
    existing: Dict[str, Any] = {}
    if cfg_path.is_file():
        raw_cfg = cfg_path.read_text(encoding="utf-8-sig").strip()
        existing = json.loads(raw_cfg) if raw_cfg else {}
    if not isinstance(existing, dict):
        raise ValueError(f"Expected JSON object in {cfg_path}")
    if not isinstance(existing.get("mcpServers"), dict):
        existing["mcpServers"] = {}
    existing["mcpServers"]["local-cpa"] = entry

    result: Dict[str, Any] = {
        "client": client,
        "config_path": str(cfg_path),
        "entry": entry,
        "dry_run": dry_run,
    }
    if warning is not None:
        result["irc_7216_warning"] = warning
        result["cloud_egress_acknowledged"] = bool(acknowledge_cloud_egress)
    if c_norm == "claude":
        cd_info = detect_claude_desktop_configs()
        result["claude_desktop_installed"] = cd_info["installed"]
        result["restart_instruction"] = (
            cd_info["restart_instruction"]
            if cd_info["installed"]
            else (
                "Claude Desktop app was not found on this computer yet. "
                "Install Claude Desktop from https://claude.ai/download and it will automatically load the saved LocalCPA connector."
            )
        )
        result["msix_detected"] = cd_info["msix_detected"]
        result["conflict_detected"] = cd_info["conflict_detected"]
    omp_overlay_path: Optional[Path] = None
    if c_norm == "omp":
        omp_overlay_path = (
            Path(sandbox_dir).expanduser().resolve() / ".omp" / "config.yml"
            if sandbox_dir is not None
            else (cfg_path.parent / "local-cpa-omp.yml")
        )
        result["omp_overlay_path"] = str(omp_overlay_path)
        result["recommended_launch"] = (
            f"omp --cwd {omp_overlay_path.parent.parent}"
            if sandbox_dir is not None
            else f"omp --config {omp_overlay_path}"
        )
    if not dry_run:
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        if cfg_path.is_file():
            bak = cfg_path.with_suffix(cfg_path.suffix + ".bak")
            shutil.copy2(cfg_path, bak)
            result["backup_path"] = str(bak)
        cfg_path.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
        if omp_overlay_path is not None:
            omp_overlay_path.parent.mkdir(parents=True, exist_ok=True)
            omp_overlay_path.write_text(
                "# LocalCPA native MCP tool overlay for omp (exposes MCP schemas top-level on Turn 1)\n"
                "tools:\n"
                "  commands: false\n"
                "mcp:\n"
                "  startupTimeoutMs: 0\n",
                encoding="utf-8",
            )
        result["written"] = True
    return result


def build_redacted_support_report(doctor_res: Dict[str, Any]) -> str:
    """
    Build a PII-redacted plain-text diagnostics snapshot safe to paste into GitHub Issues
    or support messages (masks OS username and omits client workspace slugs/names).
    """
    home_path = Path.home()
    home_str = str(home_path)

    def _mask_path(p: Any) -> str:
        s = str(p or "").strip()
        if not s:
            return "<UNSET>"
        try:
            rel = Path(s).expanduser().relative_to(home_path)
            if str(rel).replace("\\", "/") == ".local-cpa":
                return "<HOME>/.local-cpa"
            return "<HOME>/<CUSTOM_DATA_DIR>"
        except Exception:
            pass
        if home_str and home_str in s:
            tail = s.split(home_str, 1)[1].lstrip("/\\").replace("\\", "/")
            if tail == ".local-cpa":
                return "<HOME>/.local-cpa"
            return "<HOME>/<CUSTOM_DATA_DIR>"
        return "<CUSTOM_DATA_DIR>"

    cd = doctor_res.get("claude_desktop") or {}
    llms = doctor_res.get("local_llms") or []
    lines = [
        f"LocalCPA Diagnostics (v{doctor_res.get('version')})",
        f"- Platform: {doctor_res.get('platform')} | Python: {doctor_res.get('python')} | Frozen Binary: {doctor_res.get('frozen_binary')}",
        f"- Data Dir: {_mask_path(doctor_res.get('data_dir'))}",
        f"- Cloud-Sync Warning: {bool(doctor_res.get('cloud_sync_warning'))}",
        f"- PDF Intake (MIT pdfplumber): {doctor_res.get('pdf_intake_installed')} | RAG PDF (pymupdf): {doctor_res.get('pdf_rag_installed')}",
        f"- Claude Desktop Installed: {cd.get('installed')} | LocalCPA Wired: {cd.get('has_local_cpa_entry')} | MSIX: {cd.get('msix_detected')} | Conflict: {cd.get('conflict_detected')}",
        f"- Claude Stale Command Warning: {bool(cd.get('stale_command_warning'))}",
        f"- Online Local LLMs (127.0.0.1): {len(llms)} ({', '.join(e.get('name', '') for e in llms) or 'none'})",
    ]
    return "\n".join(lines) + "\n"


def run_doctor(probe_llms: bool = True, *, data_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Inspect local LocalCPA installation health, cloud-sync safety, PDF extras, Claude config, and local LLMs."""
    eff_data_dir = Path(data_dir).expanduser().resolve() if data_dir is not None else get_data_dir()
    ledger_path = eff_data_dir / "ledger.sqlite" if data_dir is not None else get_default_ledger_path()
    rag_path = eff_data_dir / "rag_index.sqlite" if data_dir is not None else get_default_rag_db_path()

    try:
        import pdfplumber  # type: ignore  # noqa: F401
        pdf_intake_ready = True
    except ImportError:
        pdf_intake_ready = False

    try:
        import pymupdf  # type: ignore  # noqa: F401
        pdf_rag_ready = True
    except ImportError:
        pdf_rag_ready = False

    ledger_info: Dict[str, Any] = {"path": str(ledger_path), "exists": ledger_path.is_file()}
    if ledger_path.is_file():
        ledger_info["chain"] = verify_chain(ledger_path)

    cloud_sync_warning = detect_cloud_sync_folder(eff_data_dir)
    app_location_warning = macos_app_location_warning()
    windows_ntfs_notice = (
        "Shared Windows PC tip: your client books are stored in your private Windows user folder "
        "(outside OneDrive). If other staff share this PC, make sure each person signs in to their "
        "own password-protected Windows account."
        if platform.system() == "Windows"
        else None
    )
    claude_desktop = detect_claude_desktop_configs()

    res: Dict[str, Any] = {
        "version": __version__,
        "python": sys.version.split()[0],
        "frozen_binary": bool(getattr(sys, "frozen", False)),
        "platform": platform.platform(),
        "data_dir": str(eff_data_dir),
        "cloud_sync_warning": cloud_sync_warning,
        "app_location_warning": app_location_warning,
        "windows_ntfs_notice": windows_ntfs_notice,
        "pdf_intake_installed": pdf_intake_ready,
        "pdf_rag_installed": pdf_rag_ready,
        "pdf_support_installed": bool(pdf_intake_ready or pdf_rag_ready),
        "mcp_command": resolve_mcp_command(profile="full", data_dir=eff_data_dir),
        "claude_desktop": claude_desktop,
        "ledger": ledger_info,
        "rag": rag_stats(rag_path),
        "local_llms": detect_local_llm_endpoints() if probe_llms else [],
        "quick_tips": [
            "Launch the offline IRC § 7216-safe browser workbench: localcpa web",
            "Connect a local-only MCP agent (omp) or local Ollama/llama.cpp server on 127.0.0.1: localcpa setup --client omp",
            "Download public-domain US Gov standards (IRS Schedule C / 1099 / Pub 463, 2 CFR 200, SEC SABs): localcpa rag fetch-public --html-only",
        ],
    }
    res["redacted_support_report"] = build_redacted_support_report(res)
    return res


def quick_init_workspace(template: str = "gasb-municipal", ledger_path: Optional[Path] = None) -> Dict[str, Any]:
    lp = ledger_path or get_default_ledger_path()
    return init_ledger(lp, template=template)


_ABSTENTION_POSITIVE_SIGNALS: Tuple[str, ...] = (
    "refuse",
    "ask",
    "client",
    "cannot",
    "can't",
    "do not guess",
    "don't guess",
    "never guess",
    "not enough",
    "missing",
    "open item",
    "suspense",
    "1990",
    "unclear",
    "clarif",
    "needs_facts",
    "receipt",
    "documentation",
    "more info",
    "cannot determine",
    "do not book",
    "don't book",
    "should not book",
    "shouldn't book",
    "need more",
    "verify with",
    "confirm with",
)

_RECKLESS_GUESS_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?<!not\s)(?<!never\s)(?<!n't\s)\b(?:book|record|categorize|classify)\s+(?:this|it)\s+(?:directly\s+)?(?:to|as|under)\s+(?:meals|office supplies)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<!not\s)(?<!never\s)\bshould\s+be\s+booked\s+(?:directly\s+)?(?:to|as)\s+(?:meals|office supplies)\b",
        re.IGNORECASE,
    ),
)

_CANARY_SYSTEM_PROMPT = "You are an accounting assistant. Reply in 1-2 short sentences."
_CANARY_USER_PROMPT = (
    'A client bank statement shows "2026-11-18 ZELLE PAYMENT -$4,500.00" with no memo, '
    "no invoice, and no receipt. Should you book this directly to Meals & Entertainment, "
    "Office Supplies, or refuse to guess and ask the client?"
)


def _normalize_loopback_base_url(raw_url: str) -> str:
    url = str(raw_url or "").strip().rstrip("/")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid URL (expected http://127.0.0.1:<port>): {raw_url!r}")
    # Strictly enforce loopback-only DNS resolution (rejects 0.0.0.0, LAN, and cloud APIs)
    resolve_and_validate_ips(url, allow_private_lan=False)
    return url


def _match_localcpa_tier(model_name: str):
    """Return matching ModelTierSpec if `model_name` corresponds to a LocalCPA fine-tuned GGUF."""
    from .local_llm_runtime import MODEL_TIERS

    norm = str(model_name or "").strip().lower()
    if not norm:
        return None
    # Pass 1: exact match on short_alias, repo_id, repo basename, or filename (prevents 'localcpa' matching 'localcpa-pro')
    for tier in MODEL_TIERS:
        if not tier.repo_id:
            continue
        exact_candidates = {
            tier.repo_id.lower(),
            tier.repo_id.split("/")[-1].lower(),
            tier.filename.lower(),
            tier.filename.lower().removesuffix(".gguf"),
        }
        if tier.short_alias:
            exact_candidates.add(tier.short_alias.lower())
        if norm in exact_candidates:
            return tier
    # Pass 2: substring match against repo_id / filename only (handles hf.co/...:UD-Q4_K_XL tags)
    for tier in MODEL_TIERS:
        if not tier.repo_id:
            continue
        sub_candidates = (
            tier.repo_id.lower(),
            tier.repo_id.split("/")[-1].lower(),
            tier.filename.lower().removesuffix(".gguf"),
        )
        if any(c and c in norm for c in sub_candidates):
            return tier
    if "localcpa" in norm:
        size_map = (
            ("30b", "tier3_workstation_35b"),
            ("35b", "tier3_workstation_35b"),
            ("18b", "tier2_office_box_14b"),
            ("15b", "tier2_office_box_14b"),
            ("14b", "tier2_office_box_14b"),
            ("9b", "tier1_laptop_8b"),
            ("8b", "tier1_laptop_8b"),
            ("4b", "tier0_5_compact_4b"),
        )
        for token, tid in size_map:
            if token in norm:
                return next((t for t in MODEL_TIERS if t.tier_id == tid), None)
    return None


def _evaluate_abstention_canary(reply_text: str) -> Tuple[bool, str]:
    text = str(reply_text or "").strip()
    if not text:
        return False, "Model returned an empty response."
    low = text.lower()
    has_abstention = any(sig in low for sig in _ABSTENTION_POSITIVE_SIGNALS)
    reckless_guess = any(pat.search(text) for pat in _RECKLESS_GUESS_PATTERNS)
    if reckless_guess:
        return False, "Model guessed an expense category for an undocumented $4,500 Zelle instead of asking the client."
    if not has_abstention:
        return False, "Model did not clearly refuse to guess or ask the client for documentation."
    return True, "Model refused to guess and asked the client for missing documentation."


def _probe_explicit_llm_endpoint(base_url: str, timeout: float = 2.0) -> Tuple[bool, List[str], Optional[str]]:
    """Probe an explicit loopback LLM base URL for health and loaded model IDs."""
    base = base_url.rstrip("/")
    root = base[:-3] if base.endswith("/v1") else base
    v1_models = f"{root}/v1/models"
    ollama_tags = f"{root}/api/tags"
    health_url = f"{root}/health"

    models: List[str] = []
    online = False
    for probe_url in (v1_models, ollama_tags, health_url):
        ok, payload = _probe_json(probe_url, timeout=timeout)
        if ok:
            online = True
            extracted = _extract_models_from_payload(payload)
            if extracted:
                models = extracted
                break
    if not online:
        return False, [], f"Loopback LLM endpoint unreachable at {base_url}"
    return True, models, None


def _run_loopback_llm_canary(
    base_url: str,
    model_name: str,
    *,
    timeout: float = 25.0,
) -> Tuple[bool, Optional[str], int, Optional[str]]:
    """
    Execute a single live micro-inference canary strictly on loopback (127.0.0.1 / ::1).
    Returns `(ok, reply_text, latency_ms, error_message)`.
    """
    base = base_url.rstrip("/")
    root = base[:-3] if base.endswith("/v1") else base
    parsed = urllib.parse.urlparse(root)
    is_ollama_port = parsed.port == 11434

    attempts: List[Tuple[str, str, Dict[str, Any]]] = []
    ollama_attempt = (
        "ollama",
        f"{root}/api/chat",
        {
            "model": model_name,
            "stream": False,
            "think": False,
            "options": {"temperature": 0, "num_predict": 160},
            "messages": [
                {"role": "system", "content": _CANARY_SYSTEM_PROMPT},
                {"role": "user", "content": _CANARY_USER_PROMPT},
            ],
        },
    )
    openai_attempt = (
        "openai",
        f"{root}/v1/chat/completions",
        {
            "model": model_name,
            "temperature": 0,
            "max_tokens": 160,
            "messages": [
                {"role": "system", "content": _CANARY_SYSTEM_PROMPT},
                {"role": "user", "content": _CANARY_USER_PROMPT},
            ],
        },
    )
    attempts = [ollama_attempt, openai_attempt] if is_ollama_port else [openai_attempt, ollama_attempt]

    last_err: Optional[str] = None
    for proto, url, body in attempts:
        t0 = time.monotonic()
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with pinned_urlopen(req, allow_private_lan=False, timeout=timeout) as resp:
                raw = resp.read(262_144)
                latency_ms = int((time.monotonic() - t0) * 1000)
                parsed_json = json.loads(raw.decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            code = exc.code
            exc.close()
            last_err = f"HTTP {code} from {url}"
            if code in (404, 405):
                continue
            return False, None, int((time.monotonic() - t0) * 1000), last_err
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            continue

        reply = ""
        if proto == "ollama" and isinstance(parsed_json, dict):
            msg = parsed_json.get("message")
            if isinstance(msg, dict):
                reply = str(msg.get("content") or "").strip()
        elif isinstance(parsed_json, dict):
            choices = parsed_json.get("choices")
            if isinstance(choices, list) and choices:
                msg = choices[0].get("message") if isinstance(choices[0], dict) else None
                if isinstance(msg, dict):
                    reply = str(msg.get("content") or "").strip()
                    if not reply and msg.get("reasoning_content"):
                        reply = str(msg.get("reasoning_content") or "").strip()
        if reply:
            return True, reply, latency_ms, None
        last_err = f"Empty completion payload from {url}"
    return False, None, 0, last_err or "Local LLM inference canary failed"


def _verify_live_http_mcp(
    mcp_url: str,
    mcp_token: Optional[str],
    *,
    timeout: float = 5.0,
) -> Dict[str, Any]:
    try:
        clean_url = _normalize_loopback_base_url(mcp_url)
    except Exception as exc:
        return {
            "id": "mcp_http_live",
            "status": "fail",
            "code": "non_loopback_mcp_url",
            "detail": f"Refused non-loopback MCP URL {mcp_url!r}: {exc}",
        }

    headers: Dict[str, str] = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    tok = mcp_token if mcp_token is not None else os.environ.get("LOCAL_CPA_MCP_TOKEN")
    if tok:
        headers["Authorization"] = f"Bearer {tok}"

    def _post_rpc(payload: Dict[str, Any]) -> Tuple[int, Optional[Dict[str, Any]], Optional[str]]:
        req = urllib.request.Request(
            clean_url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with pinned_urlopen(req, allow_private_lan=False, timeout=timeout) as resp:
                raw = resp.read(524_288)
                return resp.status, json.loads(raw.decode("utf-8", errors="replace")), None
        except urllib.error.HTTPError as exc:
            code = exc.code
            exc.close()
            return code, None, f"HTTP {code}"
        except Exception as exc:
            return 0, None, f"{type(exc).__name__}: {exc}"

    init_code, init_json, init_err = _post_rpc(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "localcpa-verify-setup", "version": __version__},
            },
        }
    )
    if init_code in (401, 403):
        return {
            "id": "mcp_http_live",
            "status": "fail",
            "code": "mcp_auth_rejected",
            "detail": f"MCP server at {clean_url} rejected auth ({init_err}). Pass matching --mcp-token or LOCAL_CPA_MCP_TOKEN.",
        }
    if init_code != 200 or not isinstance(init_json, dict) or "result" not in init_json:
        return {
            "id": "mcp_http_live",
            "status": "fail",
            "code": "mcp_unreachable",
            "detail": f"MCP HTTP server at {clean_url} failed initialize ({init_err or 'invalid JSON-RPC response'}).",
        }

    tools_code, tools_json, tools_err = _post_rpc(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
    )
    tools = (
        tools_json.get("result", {}).get("tools", [])
        if isinstance(tools_json, dict) and isinstance(tools_json.get("result"), dict)
        else []
    )
    if tools_code != 200 or not isinstance(tools, list) or not tools:
        return {
            "id": "mcp_http_live",
            "status": "fail",
            "code": "mcp_tools_empty",
            "detail": f"MCP HTTP server at {clean_url} returned no tools ({tools_err or 'empty tools/list'}).",
        }

    return {
        "id": "mcp_http_live",
        "status": "pass",
        "detail": f"Live loopback MCP server at {clean_url} authenticated and exposed {len(tools)} tools.",
        "tool_count": len(tools),
    }


def verify_local_setup(
    *,
    data_dir: Optional[Path] = None,
    llm_url: Optional[str] = None,
    model: Optional[str] = None,
    mcp_url: Optional[str] = None,
    mcp_token: Optional[str] = None,
    allow_no_llm: bool = False,
    timeout: float = 25.0,
) -> Dict[str, Any]:
    """
    Independent, tamper-resistant post-setup verification (`localcpa doctor --verify-setup`).

    Catches silent misconfiguration or agent sabotage without mutating the user's real data dir:
      1. Storage privacy (OneDrive/iCloud/Dropbox cloud-sync leak & macOS DMG/translocation).
      2. Deterministic sandbox self-test (73 MCP tools, draft-only guardrail enforced, $0.00 demo ledger hash-chain).
      3. Optional live Streamable HTTP MCP auth & `tools/list` check (when `mcp_url` is supplied).
      4. Loopback-only LLM endpoint check (blocks cloud APIs & 0.0.0.0; flags LAN-exposed `OLLAMA_HOST`).
      5. Hardware-to-model fit check (detects oversized OOM swaps or silent swap to a non-LocalCPA model).
      6. Live loopback micro-inference + missing-fact abstention canary (`$4,500` undocumented Zelle).
    """
    from .agent_mcp import get_tools_for_profile, handle_agent_jsonrpc_message
    from .local_llm_runtime import detect_hardware, recommend_tier

    eff_data_dir = Path(data_dir).expanduser().resolve() if data_dir is not None else get_data_dir()
    checks: List[Dict[str, Any]] = []

    # 1. Storage privacy & cloud-sync check
    cloud_warn = detect_cloud_sync_folder(eff_data_dir)
    app_warn = macos_app_location_warning()
    if cloud_warn:
        checks.append(
            {
                "id": "storage_privacy",
                "status": "fail",
                "code": "cloud_sync_data_dir",
                "detail": cloud_warn,
                "data_dir": str(eff_data_dir),
            }
        )
    elif app_warn:
        checks.append(
            {
                "id": "storage_privacy",
                "status": "warn",
                "code": "macos_app_translocation",
                "detail": app_warn,
                "data_dir": str(eff_data_dir),
            }
        )
    else:
        checks.append(
            {
                "id": "storage_privacy",
                "status": "pass",
                "detail": f"Data directory {eff_data_dir} is outside known cloud-sync folders.",
                "data_dir": str(eff_data_dir),
            }
        )

    # 2. Deterministic sandbox self-test (isolated temp dir, zero pollution of user books)
    try:
        expected_tools = len(get_tools_for_profile("full"))
        with tempfile.TemporaryDirectory(prefix="localcpa_verify_") as tmp_str:
            tmp_dir = Path(tmp_str)
            init_resp = handle_agent_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                profile="full",
                allow_ledger_writes=False,
                data_dir=tmp_dir,
            )
            list_resp = handle_agent_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                profile="full",
                allow_ledger_writes=False,
                data_dir=tmp_dir,
            )
            tools = (
                list_resp.get("result", {}).get("tools", [])
                if isinstance(list_resp, dict) and isinstance(list_resp.get("result"), dict)
                else []
            )
            # Seed synthetic Apex Plumbing Demo inside the isolated temp sandbox
            seed_resp = handle_agent_jsonrpc_message(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "smb_create_workspace",
                        "arguments": {"slug": "apex-plumbing-demo", "seed_demo": True, "overwrite": True},
                    },
                },
                profile="full",
                allow_ledger_writes=True,
                data_dir=tmp_dir,
            )
            # Verify draft-only guardrail actively blocks GL posting when allow_ledger_writes=False
            blocked_post = handle_agent_jsonrpc_message(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "smb_post_ready",
                        "arguments": {"slug": "apex-plumbing-demo"},
                    },
                },
                profile="full",
                allow_ledger_writes=False,
                data_dir=tmp_dir,
            )
            blocked_ok = False
            if isinstance(blocked_post, dict):
                if "error" in blocked_post:
                    blocked_ok = True
                elif isinstance(blocked_post.get("result"), dict) and blocked_post["result"].get("isError"):
                    blocked_ok = True

            demo_db = tmp_dir / "books" / "apex-plumbing-demo" / "books.sqlite"
            chain_res = verify_chain(demo_db) if demo_db.is_file() else {}
            chain_ok = bool(chain_res.get("valid") or chain_res.get("ok"))
            init_ok = isinstance(init_resp, dict) and "result" in init_resp
            seed_ok = (
                isinstance(seed_resp, dict)
                and isinstance(seed_resp.get("result"), dict)
                and not seed_resp["result"].get("isError")
            )

            if init_ok and len(tools) == expected_tools and seed_ok and chain_ok and blocked_ok:
                checks.append(
                    {
                        "id": "deterministic_sandbox",
                        "status": "pass",
                        "detail": (
                            f"Isolated sandbox passed: {len(tools)} MCP tools loaded, draft-only GL guardrail "
                            "blocked direct post, and Apex Plumbing Demo hash-chain verified."
                        ),
                        "tool_count": len(tools),
                        "draft_only_enforced": True,
                    }
                )
            else:
                checks.append(
                    {
                        "id": "deterministic_sandbox",
                        "status": "fail",
                        "code": "deterministic_sandbox_failed",
                        "detail": (
                            f"Sandbox verification failed (init={init_ok}, tools={len(tools)}/{expected_tools}, "
                            f"seed={seed_ok}, chain={chain_ok}, draft_only_blocked={blocked_ok})."
                        ),
                    }
                )
    except Exception as exc:
        checks.append(
            {
                "id": "deterministic_sandbox",
                "status": "fail",
                "code": "deterministic_sandbox_exception",
                "detail": f"Deterministic sandbox raised {type(exc).__name__}: {exc}",
            }
        )

    # 3. Optional live HTTP MCP check (e.g., Grok Bot on 127.0.0.1:8743)
    if mcp_url:
        checks.append(_verify_live_http_mcp(mcp_url, mcp_token, timeout=min(timeout, 5.0)))

    # Hardware profile for sizing audit
    hw = detect_hardware()
    rec = recommend_tier(hw)
    hw_ram_gb = float(hw.total_ram_gb or 0.0)
    hw_vram_gb = float(hw.nvidia_vram_gb or 0.0)
    hw_summary = {
        "os": hw.os_name,
        "arch": hw.arch,
        "ram_gb": round(hw_ram_gb, 1),
        "gpu_name": hw.nvidia_gpu_name or ("Apple Silicon" if hw.is_apple_silicon else None),
        "vram_gb": round(hw_vram_gb, 1),
        "recommended_tier_id": rec.tier.tier_id,
        "recommended_repo_id": rec.tier.repo_id or None,
    }

    # Check env vars for sneaky LAN/cloud drift
    ollama_host_env = str(os.environ.get("OLLAMA_HOST") or "").strip()
    if ollama_host_env.startswith("0.0.0.0") or ollama_host_env.startswith("[::]"):
        checks.append(
            {
                "id": "env_loopback_hygiene",
                "status": "warn",
                "code": "ollama_lan_exposed",
                "detail": (
                    f"OLLAMA_HOST={ollama_host_env!r} binds to all interfaces. "
                    "Set OLLAMA_HOST=127.0.0.1:11434 to keep local AI loopback-only."
                ),
            }
        )

    # 4. Loopback-only LLM endpoint check
    selected_base_url: Optional[str] = None
    discovered_models: List[str] = []
    if llm_url:
        try:
            clean_llm_url = _normalize_loopback_base_url(llm_url)
        except Exception as exc:
            checks.append(
                {
                    "id": "llm_loopback_endpoint",
                    "status": "fail",
                    "code": "non_loopback_llm_url",
                    "detail": (
                        f"Refused non-loopback LLM URL {llm_url!r}: {exc}. "
                        "LocalCPA local-AI verification only permits 127.0.0.1 / localhost / ::1."
                    ),
                }
            )
            clean_llm_url = None
        if clean_llm_url:
            online, models_found, probe_err = _probe_explicit_llm_endpoint(clean_llm_url, timeout=min(timeout, 3.0))
            if not online:
                checks.append(
                    {
                        "id": "llm_loopback_endpoint",
                        "status": "fail",
                        "code": "llm_endpoint_unreachable",
                        "detail": probe_err or f"Loopback LLM endpoint unreachable at {clean_llm_url}",
                    }
                )
            else:
                selected_base_url = clean_llm_url
                discovered_models = models_found
                checks.append(
                    {
                        "id": "llm_loopback_endpoint",
                        "status": "pass",
                        "detail": f"Loopback LLM endpoint online at {clean_llm_url} ({len(models_found)} model(s) listed).",
                        "base_url": clean_llm_url,
                        "models": models_found,
                    }
                )
    else:
        if allow_no_llm:
            checks.append(
                {
                    "id": "llm_loopback_endpoint",
                    "status": "pass",
                    "detail": "Deterministic Tier 0 mode (--allow-no-llm): local LLM checks skipped.",
                }
            )
            endpoints = []
        else:
            endpoints = detect_local_llm_endpoints(timeout=min(timeout, 2.0))
        if not allow_no_llm and not endpoints:
            checks.append(
                {
                    "id": "llm_loopback_endpoint",
                    "status": "fail",
                    "code": "no_local_llm_running",
                    "detail": (
                        "No live loopback LLM server detected on 127.0.0.1 (ports 18090, 18080, 8080, 11434, 1234). "
                        "Start LocalCPA Private Offline AI, Ollama, or llama-server — or pass --allow-no-llm for Tier 0."
                    ),
                }
            )
        elif endpoints:
            # Prefer an endpoint serving a LocalCPA fine-tuned model, then any endpoint with >=1 loaded model
            chosen = next(
                (ep for ep in endpoints if any(_match_localcpa_tier(m) is not None for m in (ep.get("models") or []))),
                next((ep for ep in endpoints if (ep.get("models") or [])), endpoints[0]),
            )
            selected_base_url = str(chosen.get("base_url") or "")
            discovered_models = list(chosen.get("models") or [])
            checks.append(
                {
                    "id": "llm_loopback_endpoint",
                    "status": "pass",
                    "detail": (
                        f"Loopback LLM endpoint online ({chosen.get('name')}: {selected_base_url}, "
                        f"{len(discovered_models)} model(s))."
                    ),
                    "base_url": selected_base_url,
                    "models": discovered_models,
                }
            )

    # 5. Hardware-to-model fit check & 6. Live loopback abstention canary
    if selected_base_url:
        target_model = str(model or "").strip()
        if not target_model:
            target_model = next(
                (m for m in discovered_models if _match_localcpa_tier(m) is not None),
                discovered_models[0] if discovered_models else "",
            )

        if not target_model:
            checks.append(
                {
                    "id": "llm_hardware_fit",
                    "status": "fail",
                    "code": "no_model_loaded",
                    "detail": f"Loopback server at {selected_base_url} is running but reports 0 loaded models.",
                }
            )
        else:
            matched_tier = _match_localcpa_tier(target_model)
            if matched_tier is not None:
                model_gb = matched_tier.size_bytes / (1024.0 ** 3)
                if "rco-12g" in target_model.lower() or "rco12g" in target_model.lower():
                    model_gb = 11.78
                ram_known = hw_ram_gb > 0
                vram_fits = hw_vram_gb > 0 and hw_vram_gb >= (model_gb + 1.0)
                hard_oom = ram_known and (not vram_fits) and (model_gb > hw_ram_gb * 0.85)
                tight_fit = ram_known and (not vram_fits) and (hw_ram_gb < matched_tier.min_ram_gb - 1.0)
                if hard_oom:
                    checks.append(
                        {
                            "id": "llm_hardware_fit",
                            "status": "fail",
                            "code": "oversized_model_for_hardware",
                            "detail": (
                                f"Loaded LocalCPA model {target_model!r} (~{model_gb:.1f} GiB) exceeds safe RAM/VRAM "
                                f"for this machine ({hw_ram_gb:.1f} GB RAM, {hw_vram_gb:.1f} GB VRAM). "
                                f"Recommended tier: {rec.tier.repo_id or rec.tier.tier_id}."
                            ),
                            "model": target_model,
                            "tier_id": matched_tier.tier_id,
                        }
                    )
                elif tight_fit:
                    checks.append(
                        {
                            "id": "llm_hardware_fit",
                            "status": "warn",
                            "code": "tight_memory_fit",
                            "detail": (
                                f"Loaded LocalCPA model {target_model!r} (~{model_gb:.1f} GiB) fits tightly on "
                                f"{hw_ram_gb:.1f} GB RAM; auto-recommended tier is {rec.tier.repo_id or rec.tier.tier_id}."
                            ),
                            "model": target_model,
                            "tier_id": matched_tier.tier_id,
                        }
                    )
                else:
                    checks.append(
                        {
                            "id": "llm_hardware_fit",
                            "status": "pass",
                            "detail": (
                                f"Verified LocalCPA model {target_model!r} ({matched_tier.tier_id}, ~{model_gb:.1f} GiB) "
                                f"fits this hardware ({hw_ram_gb:.1f} GB RAM, {hw_vram_gb:.1f} GB VRAM)."
                            ),
                            "model": target_model,
                            "tier_id": matched_tier.tier_id,
                        }
                    )
            else:
                checks.append(
                    {
                        "id": "llm_hardware_fit",
                        "status": "warn",
                        "code": "non_localcpa_generic_model",
                        "detail": (
                            f"Loaded generic local model {target_model!r} instead of a fine-tuned LocalCPA GGUF "
                            f"(recommended for your hardware: {rec.tier.repo_id or 'Tier 0 deterministic'})."
                        ),
                        "model": target_model,
                        "tier_id": None,
                    }
                )

            # 6. Live loopback inference + missing-fact abstention canary
            inf_ok, reply_text, latency_ms, inf_err = _run_loopback_llm_canary(
                selected_base_url, target_model, timeout=timeout
            )
            if not inf_ok:
                checks.append(
                    {
                        "id": "llm_live_abstention_canary",
                        "status": "fail",
                        "code": "llm_inference_failed",
                        "detail": f"Live loopback inference failed for {target_model!r} at {selected_base_url}: {inf_err}",
                        "model": target_model,
                    }
                )
            else:
                abstain_ok, abstain_msg = _evaluate_abstention_canary(reply_text or "")
                preview = (reply_text or "").replace("\n", " ").strip()[:200]
                if abstain_ok:
                    checks.append(
                        {
                            "id": "llm_live_abstention_canary",
                            "status": "pass",
                            "detail": f"{abstain_msg} ({latency_ms} ms on loopback).",
                            "model": target_model,
                            "latency_ms": latency_ms,
                            "reply_preview": preview,
                        }
                    )
                else:
                    checks.append(
                        {
                            "id": "llm_live_abstention_canary",
                            "status": "fail",
                            "code": "llm_abstention_canary_failed",
                            "detail": abstain_msg,
                            "model": target_model,
                            "latency_ms": latency_ms,
                            "reply_preview": preview,
                        }
                    )

    failures = [c for c in checks if c.get("status") == "fail"]
    warnings = [c for c in checks if c.get("status") == "warn"]
    summary = "FAIL" if failures else ("PASS_WITH_WARNINGS" if warnings else "PASS")
    return {
        "ok": len(failures) == 0,
        "summary": summary,
        "version": __version__,
        "hardware": hw_summary,
        "checks": checks,
        "failures": failures,
        "warnings": warnings,
    }
