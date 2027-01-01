"""
Deterministic LocalCPA Product Help Retrieval for "Ask Your Local Assistant".

Pure Python stdlib (zero external dependencies, zero schema-token overhead on
`SMB_ASK_TOOLS`). Detects user questions about how to use LocalCPA's UI,
workflows, settings, privacy invariants, or guardrails, and retrieves compact,
exact-UI grounded snippets (<400 tokens) so 4B–30B local models give accurate
answers without hallucinating non-existent buttons or cloud features.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Tuple


@dataclass(frozen=True)
class AppHelpTopic:
    id: str
    title: str
    ui_path: str
    summary: str
    keywords: Tuple[str, ...]
    phrases: Tuple[str, ...]


APP_HELP_TOPICS: Tuple[AppHelpTopic, ...] = (
    AppHelpTopic(
        id="client_context_voice",
        title="Step 0 Client Context, Voice Ramble & Auto-Flip Settings",
        ui_path="Step 0 · Tell Local AI About This Client (or Settings → Active Client Context / Client Context button)",
        summary=(
            "Open Step 0 (or Settings → Active Client Context, or New Client Workspace) to choose Account Reality "
            "(Clean Business-Only, Commingled Personal + Business, or Personal / Household) and describe what is "
            "business vs. personal. Click Ramble by Voice (Offline) or Upload Voice Note (optional ~322 MB offline "
            "voice add-on), then click Auto-Flip Settings from Note (or Auto-Configure & Save Context in Step 0) "
            "to automatically fill Account Reality, Industry, Strictness, and a clean CPA summary locally."
        ),
        keywords=(
            "step", "context", "ramble", "voice", "mic", "microphone", "dictate",
            "audio", "note", "auto", "flip", "commingled", "personal", "household",
            "business", "industry", "setup", "configure", "tell",
        ),
        phrases=(
            "step 0", "client context", "ramble by voice", "voice note", "voice ramble",
            "auto-flip", "auto flip", "auto-configure", "tell local ai", "account reality",
            "commingled", "business-only", "clean business", "upload voice",
        ),
    ),
    AppHelpTopic(
        id="upload_statements",
        title="Uploading Statements & Supporting Docs (Add Files Here)",
        ui_path="Step 1 · Statements & Docs → Add Files Here (or + Import)",
        summary=(
            "Drag and drop CSV/PDF bank or credit-card statements onto Add Files Here (or click Choose Files). "
            "Target Account defaults to Auto-detect account, automatically sorting Checking vs. Credit Cards and "
            "filing supporting PDFs (insurance, mortgage, tax forms, CD notices, retirement/brokerage) into Documents. "
            "LocalCPA checks exact $0.00 tie-outs (opening + sum = closing), blocks cross-batch duplicates while keeping "
            "same-day repeats, and runs activity preview mode if Opening/Closing balances are left blank."
        ),
        keywords=(
            "upload", "import", "statement", "csv", "pdf", "drop", "file", "chute",
            "checking", "credit", "card", "sort", "route", "routing", "tie", "tieout",
            "opening", "closing", "balance", "preview", "duplicate", "bank", "folder",
        ),
        phrases=(
            "add files here", "choose files", "auto-detect", "auto-sort", "auto-route",
            "tie-out", "tie out", "$0.00", "preview mode", "activity preview",
            "upload statement", "import statement", "bank statement", "credit card statement",
            "supporting doc", "cross-batch", "same-day repeat",
        ),
    ),
    AppHelpTopic(
        id="documents_vault",
        title="Uploaded Documents Vault (Documents Tab)",
        ui_path="Live Financial & Tax Reports → Documents tab (or Documents Vault in Classic View)",
        summary=(
            "Open the Documents tab in Live Financial & Tax Reports to view all uploaded statements and supporting docs. "
            "LocalCPA assigns smart display titles and auto-tags (Bank Statement, Credit Card, Insurance, Mortgage, "
            "Tax Form, Receipt, Supporting Docs). Filter by tag pills or use Search files or tags..., type a custom "
            "label into the + tag box on any row, or click Download to save the original file locally."
        ),
        keywords=(
            "document", "vault", "tag", "label", "search", "find", "download",
            "title", "insurance", "mortgage", "supporting", "tab", "filter", "file",
        ),
        phrases=(
            "documents tab", "documents vault", "document vault", "uploaded documents",
            "auto-tag", "auto tag", "custom tag", "+ tag", "add tag", "add a tag",
            "smart display title", "display title", "search files", "download document",
        ),
    ),
    AppHelpTopic(
        id="decisions_bulk_approve",
        title="Decisions Needing Your Call, Bulk Approve & Posting",
        ui_path="Step 2 · CPA Decisions → Decisions Needing Your Call",
        summary=(
            "Click Suggest with Local AI to get offline category suggestions on uncovered payees, then switch to "
            "the Ready to Approve filter tab. For bulk approval, click Select ≥90% AI (or Select Visible) → "
            "Approve Selected, then click Post Ready to post approved entries to the ledger. Toggle Compact vs. Cards "
            "for 1-row checklist vs. detailed cards, or click Full Screen / Exit Full Screen. Local AI never auto-posts."
        ),
        keywords=(
            "decision", "approve", "bulk", "batch", "post", "ready", "suggest",
            "classify", "payee", "compact", "card", "full", "screen", "expand",
            "select", "confidence", "90", "auto-post", "autopost", "review", "queue",
        ),
        phrases=(
            "decisions needing your call", "suggest with local ai", "ready to approve",
            "bulk approve", "batch approve", "approve selected", "select ≥90%",
            "select >=90%", "90% ai", "post ready", "full screen", "exit full screen",
            "compact", "auto-post", "auto post", "never auto-post", "review cards",
        ),
    ),
    AppHelpTopic(
        id="client_writeup_brief",
        title="Client Write-Up Brief",
        ui_path="Client Write-Up Brief card (top of workspace)",
        summary=(
            "In the Client Write-Up Brief card, click Generate Write-Up (changes to Refresh Write-Up after creation) "
            "to have Local AI draft a grounded CPA summary of statements, $0.00 tie-outs, uploaded documents, key flags, "
            "and next steps strictly from local books.sqlite facts. Use Edit (then Save Notes) to customize the memo, "
            "Copy to copy it, and Hide to collapse or reopen the brief."
        ),
        keywords=(
            "writeup", "write", "brief", "summary", "memo", "generate", "refresh",
            "edit", "copy", "hide", "notes", "narrative", "overview",
        ),
        phrases=(
            "write-up", "write up", "write-up brief", "client write-up", "generate write-up",
            "refresh write-up", "edit brief", "copy brief", "hide brief",
        ),
    ),
    AppHelpTopic(
        id="settings_ai_theme",
        title="Settings, AI Behavior & Dark/Light Mode",
        ui_path="Top bar → Settings (Preferences & AI Behavior) & Sun/Moon icon",
        summary=(
            "Click Settings in the top bar to configure Preferences & AI Behavior (saved locally in "
            "~/.local-cpa/preferences.json): toggle Auto-classify right after upload, pick Speed & Accuracy Mode "
            "(Fast 4B/9B, Flagship Accurate 30B, or Auto: Fast routine → Flagship 30B on hard/UNSURE cases), and set "
            "Classification Strictness (Conservative, Balanced, or Assertive). Switch dark/light theme anytime using "
            "the Sun/Moon icon in the top-right header."
        ),
        keywords=(
            "setting", "preference", "behavior", "classify", "speed", "accuracy",
            "mode", "fast", "accurate", "auto", "flagship", "strictness", "conservative",
            "balanced", "assertive", "dark", "light", "theme", "sun", "moon", "chime",
            "sound", "preparer", "9b", "30b", "4b",
        ),
        phrases=(
            "auto-classify", "auto classify", "speed & accuracy", "speed and accuracy",
            "classification strictness", "dark mode", "light mode", "sun/moon",
            "sun moon", "preferences", "9b→30b", "9b to 30b", "flagship accurate",
            "upload chime", "switch theme", "change theme",
        ),
    ),
    AppHelpTopic(
        id="office_lan_gpu",
        title="Connecting a Remote Office LAN GPU Server",
        ui_path="Top bar → Setup & Connections → 1. Private Offline AI → Connect to an Office LAN GPU Server",
        summary=(
            "Open Setup & Connections → 1. Private Offline AI (On This PC) and expand Connect to an Office LAN GPU "
            "Server (Another PC on Your Network). Enter your Office LAN Server URL (for example, "
            "http://192.168.1.50:18090/v1 running llama-server or Ollama) and click Test & Connect LAN Server (or "
            "Disconnect LAN later). Only RFC-1918 private LAN IPs (192.168.x.x, 10.x.x.x, 172.16-31.x.x) are allowed; "
            "public cloud IPs stay hard-blocked with zero cloud egress."
        ),
        keywords=(
            "lan", "office", "gpu", "remote", "server", "desktop", "network", "rtx",
            "mac", "studio", "mini", "connect", "connection", "setup", "llama", "ollama",
            "endpoint", "ip", "rfc", "1918", "192", "share", "workstation",
        ),
        phrases=(
            "office lan", "lan gpu", "gpu server", "remote server", "remote gpu",
            "setup & connections", "setup and connections", "test & connect lan",
            "rfc-1918", "rfc 1918", "another pc", "office network", "disconnect lan",
        ),
    ),
    AppHelpTopic(
        id="delete_client_workspace",
        title="Deleting a Client Workspace",
        ui_path="Top bar → Settings → Active Client Context → Delete Client Workspace",
        summary=(
            "To permanently remove a client workspace, open Settings → scroll to Active Client Context → expand "
            "Delete Client Workspace. Type the exact client slug shown in the confirmation prompt and click "
            "Delete Client. This permanently deletes that client's local books, statements, and documents from "
            "~/.local-cpa/books/."
        ),
        keywords=(
            "delete", "remove", "erase", "wipe", "purge", "client", "workspace",
            "slug", "confirm", "danger", "folder",
        ),
        phrases=(
            "delete client", "delete a client", "delete workspace", "delete client workspace",
            "remove client", "remove workspace", "active client context", "exact slug",
        ),
    ),
    AppHelpTopic(
        id="reconcile_and_lock",
        title="Step 3: Reconcile & Period Locks",
        ui_path="Step 3 · Reconcile & Lock (or 3. Reconcile in Classic View)",
        summary=(
            "Click Step 3 (Reconcile & Lock) in the progress bar—or switch to Classic View via the ⋯ menu and open "
            "3. Reconcile—to tie bank and credit-card statements to GL balances with exact $0.00 variance (zero plugs "
            "allowed). Run Step 1 (Compute Tie-Out), resolve any variance or unposted rows, then click "
            "2. Finalize & Sign Off to finalize and lock the period."
        ),
        keywords=(
            "reconcile", "reconciliation", "lock", "period", "finalize", "sign",
            "tieout", "variance", "plug", "gl", "classic", "step",
        ),
        phrases=(
            "reconcile & lock", "reconcile and lock", "period lock", "lock period",
            "lock a period", "bank rec", "compute tie-out", "finalize & sign off",
            "step 3", "zero plugs", "exact $0.00",
        ),
    ),
    AppHelpTopic(
        id="reports_and_binder",
        title="Step 4: Live Reports & Year-End Tax Binder",
        ui_path="Step 4 · Year-End Binder & Live Financial & Tax Reports pane",
        summary=(
            "Use the right-hand Live Financial & Tax Reports tabs for Tax Lead Sheet (Schedule C, 1120, 1120-S, "
            "1065, or Schedule E), Profit & Loss, Balance Sheet, Cash Flow, Trial Balance, 1099-NEC & W-9s, and "
            "Documents. In the Year-End Tax Binder (.zip) card, click Build Year-End Binder (.zip) → Download .zip "
            "(tamper-checked manifest for Drake, UltraTax, or Lacerte) or Download Excel (.xlsx)."
        ),
        keywords=(
            "report", "binder", "packet", "export", "zip", "excel", "xlsx", "schedule",
            "pnl", "profit", "loss", "balance", "sheet", "cash", "trial", "1099",
            "nec", "w9", "drake", "ultratax", "lacerte", "workpaper", "step", "lead",
        ),
        phrases=(
            "year-end binder", "year end binder", "tax binder", "build year-end binder",
            "download .zip", "download excel", ".xlsx", "live reports", "tax lead sheet",
            "step 4", "cpa binder", "workpaper packet", "export reports", "export binder",
        ),
    ),
    AppHelpTopic(
        id="privacy_security_7216",
        title="Privacy, Offline Security & IRC § 7216 Safety",
        ui_path="100% Offline badge · Local ~/.local-cpa/books/ SQLite ledger",
        summary=(
            "LocalCPA runs 100% offline on this computer (127.0.0.1 loopback, plus optional RFC-1918 Office LAN GPU "
            "only) with zero telemetry, zero external CDNs, and zero cloud uploads—IRC § 7216-safe by default. "
            "Client data stays in 0600 path-confined local SQLite files with an append-only, SHA-256 hash-chained "
            "Schema v2 ledger. Connecting Claude/Grok/Gemini via Setup & Connections tab 2 is strictly opt-in."
        ),
        keywords=(
            "privacy", "private", "offline", "security", "safe", "7216", "irc",
            "cloud", "telemetry", "upload", "internet", "wifi", "sqlite", "hash",
            "chain", "append", "immutable", "data", "leave", "computer", "send",
            "leak", "local",
        ),
        phrases=(
            "irc 7216", "irc § 7216", "7216", "zero cloud", "zero telemetry",
            "cloud upload", "leave my computer", "leave this computer", "send data",
            "send my data", "hash-chained", "hash chain", "append-only", "is my data safe",
            "is localcpa offline", "internet required", "work offline",
        ),
    ),
    AppHelpTopic(
        id="ambiguous_retail_ask_client",
        title="Why Amazon/Costco/ATM Are Flagged UNSURE & How Ask Client / Receipts Work",
        ui_path="Decisions Needing Your Call → Ask Client / Split / Attach Receipt",
        summary=(
            "Mixed or ambiguous payees like Amazon, Costco, Target, Walmart, Zelle, Venmo, and ATM cash withdrawals "
            "are flagged UNSURE (blocked from auto-approve, or suggested as Owner Draw on commingled accounts) "
            "because the bank line alone cannot prove business purpose. Click Ask Client on the card to flag it with "
            "a plain-English question (or quick templates), attach an itemized receipt, or click Split to break out "
            "business vs. personal lines or 1099-K fees."
        ),
        keywords=(
            "amazon", "costco", "atm", "target", "walmart", "zelle", "venmo",
            "unsure", "ambiguous", "retail", "draw", "owner", "flagged", "flag",
            "guardrail", "ask", "client", "receipt", "invoice", "split", "mixed",
            "personal", "chaser", "question",
        ),
        phrases=(
            "ask client", "owner draw", "ambiguous retail", "flagged unsure",
            "marked unsure", "why is amazon", "why are amazon", "why is costco",
            "why is atm", "why does amazon", "attach receipt", "itemized receipt",
            "split transaction", "mixed purchase", "business or personal",
        ),
    ),
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")

_STOPWORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does",
        "for", "from", "get", "how", "i", "if", "in", "into", "is", "it", "its",
        "me", "my", "of", "on", "or", "our", "should", "so", "that", "the",
        "their", "there", "these", "this", "to", "up", "us", "use", "using",
        "want", "was", "we", "what", "when", "where", "which", "who", "why",
        "will", "with", "would", "you", "your", "localcpa", "app",
    }
)

# Simple suffix normalization (pure stdlib) so "deleting" -> "delete", "tagging" -> "tag", etc.
_IRREGULAR_STEMS: Dict[str, str] = {
    "deleting": "delete",
    "deleted": "delete",
    "deletes": "delete",
    "removing": "remove",
    "removed": "remove",
    "uploading": "upload",
    "uploaded": "upload",
    "uploads": "upload",
    "importing": "import",
    "imported": "import",
    "imports": "import",
    "connecting": "connect",
    "connected": "connect",
    "connections": "connection",
    "tagging": "tag",
    "tagged": "tag",
    "tags": "tag",
    "approving": "approve",
    "approved": "approve",
    "approval": "approve",
    "posting": "post",
    "posted": "post",
    "reconciling": "reconcile",
    "reconciled": "reconcile",
    "locking": "lock",
    "locked": "lock",
    "locks": "lock",
    "exporting": "export",
    "exported": "export",
    "exports": "export",
    "switching": "switch",
    "switched": "switch",
    "settings": "setting",
    "preferences": "preference",
    "documents": "document",
    "docs": "document",
    "statements": "statement",
    "receipts": "receipt",
    "workspaces": "workspace",
    "clients": "client",
    "payees": "payee",
    "cards": "card",
    "decisions": "decision",
    "reports": "report",
    "files": "file",
    "flags": "flag",
    "flagging": "flag",
    "flagged": "flag",
    "guardrails": "guardrail",
    "splits": "split",
    "splitting": "split",
    "classifying": "classify",
    "classified": "classify",
    "classification": "classify",
    "suggestions": "suggest",
    "suggested": "suggest",
    "suggesting": "suggest",
    "generating": "generate",
    "generated": "generate",
    "refreshing": "refresh",
    "editing": "edit",
    "copying": "copy",
    "hiding": "hide",
    "rambling": "ramble",
    "dictating": "dictate",
    "dictation": "dictate",
    "duplicates": "duplicate",
    "tieouts": "tieout",
    "writeups": "writeup",
    "servers": "server",
    "gpus": "gpu",
    "themes": "theme",
    "modes": "mode",
    "tabs": "tab",
    "buttons": "button",
    "binders": "binder",
    "packets": "packet",
    "workpapers": "workpaper",
}

# Patterns indicating a question about how to use LocalCPA / UI / features / privacy
_HOWTO_CUE_RE = re.compile(
    r"\b(?:"
    r"how\s+(?:do\s+i|can\s+i|to|does\s+(?:localcpa|the\s+app|ask\s+client|auto[\s-]?flip|reconcile|preview|voice|ramble|write[\s-]?up|documents?))|"
    r"where\s+(?:do\s+i|can\s+i|is|are)\b|"
    r"can\s+i\s+(?:connect|delete|remove|switch|toggle|change|bulk|batch|add|upload|import|export|edit|copy|hide|use|run|ramble|dictate|tag|lock|reconcile|download)|"
    r"does\s+(?:localcpa|the\s+app|local\s+ai|ai)\b|"
    r"is\s+(?:localcpa|my\s+data|client\s+data)\b|"
    r"why\s+(?:is|are|does|did)\s+(?:amazon|costco|target|walmart|zelle|venmo|atm|local\s+ai|localcpa)\b|"
    r"what\s+does\s+(?:the\s+)?(?:step\s*0|auto[\s-]?flip|auto[\s-]?classify|strictness|speed\s*(?:&|and)\s*accuracy|compact|full\s*screen|preview\s*mode|write[\s-]?up|ask\s*client|post\s*ready|suggest\s+with\s+local\s+ai|documents?\s*(?:tab|vault))\b"
    r")",
    re.IGNORECASE,
)

# Strong app-feature / UI phrases that unmistakably indicate a product-usage question
_STRONG_APP_FEATURE_RE = re.compile(
    r"(?:"
    r"\boffice\s+lan\b|\blan\s+gpu\b|\bgpu\s+server\b|\brfc[\s-]?1918\b|"
    r"\bdark\s+mode\b|\blight\s+mode\b|\bsun\s*/\s*moon\b|"
    r"\bdelete\s+(?:a\s+)?client(?:\s+workspace)?\b|\bremove\s+(?:a\s+)?client\s+workspace\b|"
    r"\bramble\s+by\s+voice\b|\bauto[\s-]?flip\b|\bstep\s*0\b|"
    r"\badd\s+files\s+here\b|\bdocuments?\s+vault\b|\bcustom\s+tag\b|\+\s*tag\b|"
    r"\bbulk\s+approve\b|\bbatch\s+approve\b|\bselect\s*(?:>=|≥)\s*90%|\bapprove\s+selected\b|\bpost\s+ready\b|"
    r"\bsuggest\s+with\s+local\s+ai\b|\bready\s+to\s+approve\b|\bfull\s+screen\b|\bcompact\s+(?:vs\.?|mode|view)\b|"
    r"\bclient\s+write[\s-]?up\b|\bgenerate\s+write[\s-]?up\b|\brefresh\s+write[\s-]?up\b|"
    r"\bauto[\s-]?classify\b|\bspeed\s*(?:&|and)\s*accuracy\b|\bclassification\s+strictness\b|"
    r"\bsetup\s*(?:&|and)\s*connections\b|\bactive\s+client\s+context\b|"
    r"\bauto[\s-]?post\b|\bnever\s+auto[\s-]?post\b|"
    r"\bzero\s+telemetry\b|\bcloud\s+upload\b|\bleave\s+(?:my|this)\s+computer\b|\b7216[\s-]?safe\b|"
    r"\byear[\s-]?end\s+(?:tax\s+)?binder\b|\bbuild\s+year[\s-]?end\s+binder\b|"
    r"\breconcile\s*(?:&|and)\s*lock\b|\bperiod\s+lock\b|\bpreview\s+mode\b"
    r")",
    re.IGNORECASE,
)

# Cues indicating the user is asking about their live client's actual financial numbers / records
_LIVE_BOOKS_DATA_RE = re.compile(
    r"\b(?:"
    r"what\s+is\s+(?:my|our|the)\s+(?:net\s+profit|profit|income|revenue|gross\s+receipts|cash|balance|total|tax|1040[\s-]?es|quarterly|qbi|se\s+tax|expenses?|cogs|add[\s-]?back)|"
    r"how\s+much\s+(?:do\s+i|did\s+we|did\s+i|is\s+(?:my|our)|are\s+(?:my|our)|have\s+we|tax|profit|cash|owe)|"
    r"which\s+(?:vendors?|payees?|transactions?|accounts?|expenses?)\b|"
    r"who\s+(?:needs?|is\s+missing)\s+(?:a\s+)?(?:1099|w[\s-]?9)\b|"
    r"(?:list|show|summarize|give\s+me)\s+(?:all\s+|any\s+|my\s+|our\s+|the\s+)?(?:flagged|uncategorized|unreconciled|open|pending|largest|top|reportable|vendor|payee|transactions?|expenses?|profit|p&l|balance\s+sheet|cash\s+flow|1099|red\s+flags?)\b|"
    r"\bmy\s+\d+\s+(?:ready|flagged|open|unposted|uncategorized|pending)\b|"
    r"\b(?:our|my)\s+(?:schedule\s+c|p&l|profit\s+and\s+loss|balance\s+sheet|cash\s+flow|1099[\s-]?nec|1040[\s-]?es|w[\s-]?9s?|vendors?|transactions?|flagged|red\s+flags?)\b"
    r")",
    re.IGNORECASE,
)


def _normalize_text(text: str) -> str:
    low = str(text or "").lower()
    low = low.replace("≥", ">=").replace("§", " ")
    low = low.replace("write-up", "writeup").replace("tie-out", "tieout")
    low = low.replace("auto-flip", "auto flip").replace("auto-classify", "auto classify")
    low = low.replace("auto-post", "auto post").replace("year-end", "year end")
    return low


def _stem(tok: str) -> str:
    if tok in _IRREGULAR_STEMS:
        return _IRREGULAR_STEMS[tok]
    if len(tok) > 4 and tok.endswith("s") and not tok.endswith("ss"):
        base = tok[:-1]
        return _IRREGULAR_STEMS.get(base, base)
    return tok


def _tokenize(text: str) -> List[str]:
    norm = _normalize_text(text)
    out: List[str] = []
    for raw in _TOKEN_RE.findall(norm):
        st = _stem(raw)
        if st and st not in _STOPWORDS:
            out.append(st)
    return out


# Precompute normalized tokens per topic for fast deterministic retrieval
_TOPIC_INDEX: Tuple[Tuple[AppHelpTopic, frozenset[str], frozenset[str], Tuple[str, ...]], ...] = tuple(
    (
        topic,
        frozenset(_stem(k.lower()) for k in topic.keywords),
        frozenset(_tokenize(topic.title + " " + topic.ui_path + " " + topic.summary)),
        tuple(_normalize_text(p) for p in topic.phrases),
    )
    for topic in APP_HELP_TOPICS
)


def lookup_app_help(question: str, top_k: int = 3) -> List[Dict[str, Any]]:
    """
    Deterministically retrieve the top `top_k` LocalCPA product help topics
    matching `question` using pure-stdlib phrase + stemmed keyword scoring.
    """
    q_raw = str(question or "").strip()
    if not q_raw or top_k <= 0:
        return []

    q_norm = _normalize_text(q_raw)
    q_tokens = set(_tokenize(q_raw))
    if not q_tokens and not q_norm:
        return []

    scored: List[Tuple[float, str, AppHelpTopic]] = []
    for topic, kw_set, body_set, phrases in _TOPIC_INDEX:
        score = 0.0
        for ph in phrases:
            if ph and ph in q_norm:
                # Longer exact phrases carry higher precision weight
                score += 6.0 if " " in ph else 4.0

        kw_hits = q_tokens & kw_set
        score += 2.0 * len(kw_hits)

        body_only_hits = (q_tokens & body_set) - kw_hits
        score += 0.6 * len(body_only_hits)

        if score > 0.0:
            scored.append((score, topic.id, topic))

    scored.sort(key=lambda item: (-item[0], item[1]))

    results: List[Dict[str, Any]] = []
    for score, _tid, topic in scored[:top_k]:
        results.append(
            {
                "id": topic.id,
                "title": topic.title,
                "ui_path": topic.ui_path,
                "summary": topic.summary,
                "score": round(score, 2),
            }
        )
    return results


def is_app_help_question(question: str) -> bool:
    """
    Return True when `question` is asking how to use LocalCPA, where a UI
    feature/setting lives, why a LocalCPA guardrail/flag triggers, or about
    LocalCPA privacy/offline behavior (including hybrid questions like
    "how do I bulk approve my 39 ready payees?").

    Returns False for pure accounting/financial/tax data questions like
    "What is my net profit?" or "Which vendors need a 1099-NEC?".
    """
    q = str(question or "").strip()
    if not q:
        return False

    has_strong_feature = bool(_STRONG_APP_FEATURE_RE.search(q))
    has_howto_cue = bool(_HOWTO_CUE_RE.search(q))
    has_live_books_cue = bool(_LIVE_BOOKS_DATA_RE.search(q))

    # Pure accounting / live-books query without any how-to or UI feature intent
    if has_live_books_cue and not has_howto_cue and not has_strong_feature:
        return False

    hits = lookup_app_help(q, top_k=2)
    if not hits:
        return False

    top_score = float(hits[0]["score"])
    if has_strong_feature and top_score >= 4.0:
        return True
    if has_howto_cue and top_score >= 3.0:
        return True
    # Direct privacy / UI feature phrasing even without "how do I" (e.g. "Switch to light mode", "IRC 7216 privacy")
    if not has_live_books_cue and top_score >= 6.0:
        return True
    return False


def is_pure_app_help_question(question: str) -> bool:
    """
    Return True when `question` is strictly a LocalCPA product how-to/usage
    question that does NOT require querying live client books via SQL tools.
    """
    q = str(question or "").strip()
    if not is_app_help_question(q):
        return False
    if _LIVE_BOOKS_DATA_RE.search(q):
        return False
    # Hybrid cue: mentions specific counts/amounts of the user's own items alongside a how-to
    if re.search(r"\b(?:my|our)\s+\d+\b", q, re.IGNORECASE):
        return False
    return True


def format_app_help_context(
    question: str,
    *,
    top_k: int = 3,
    max_chars: int = 1450,
) -> str:
    """
    Format the top 2–3 matching LocalCPA product help snippets into a compact
    (<400 tokens) grounded reference block for the Ask system prompt.
    Returns "" if `question` is not an app-help question.
    """
    if not is_app_help_question(question):
        return ""

    hits = lookup_app_help(question, top_k=max(1, min(int(top_k), 3)))
    if not hits:
        return ""

    # Keep top 2-3 relevant topics; drop weak tail noise when top-1 is a decisive match
    top_score = float(hits[0]["score"])
    selected: List[Dict[str, Any]] = []
    for idx, h in enumerate(hits):
        if idx == 0 or float(h["score"]) >= max(2.5, top_score * 0.35):
            selected.append(h)

    lines: List[str] = ["LOCALCPA APP GUIDE (EXACT CURRENT UI):"]
    total_len = len(lines[0])
    for h in selected:
        block = f"- {h['title']} [{h['ui_path']}]: {h['summary']}"
        if total_len + len(block) + 1 > max_chars:
            if len(lines) == 1:
                remaining = max(120, max_chars - total_len - 4)
                lines.append(block[:remaining].rstrip() + "...")
            break
        lines.append(block)
        total_len += len(block) + 1

    return "\n".join(lines)


APP_HELP_PURE_SYSTEM_PROMPT = (
    "You are LocalCPA, a private offline Small Business CPA workbench assistant.\n"
    "The user is asking how to use the LocalCPA app itself.\n"
    "Rules:\n"
    "1. Answer directly in 2–4 crisp, plain-English bullet points using ONLY the exact LocalCPA UI buttons, "
    "tabs, menus, and paths given in the LOCALCPA APP GUIDE below.\n"
    "2. NEVER invent features, buttons, menus, cloud sync, subscriptions, or settings not present in the guide.\n"
    "3. Emphasize LocalCPA's real safety invariants when relevant: 100% offline / IRC § 7216-safe (RFC-1918 LAN only), "
    "exact $0.00 tie-outs, and Local AI never auto-posts without explicit CPA approval.\n"
    "4. Do NOT output tool calls or ask for file paths/slugs."
)

APP_HELP_HYBRID_ADDENDUM = (
    "\n\nLOCALCPA APP HELP RULE: The user is asking how to perform a workflow in LocalCPA. "
    "For UI steps, cite ONLY exact LocalCPA buttons, tabs, and paths from the LOCALCPA APP GUIDE below—NEVER "
    "invent menus, cloud sync, or features not listed. Answer in 2–4 crisp plain-English bullets. Only call "
    "accounting tools if you need live client balances, vendor lists, or counts not already stated by the user."
)
