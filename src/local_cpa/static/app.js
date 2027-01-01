(() => {
  "use strict";

  const tokenMeta = document.querySelector('meta[name="local-cpa-token"]');
  const SESSION_TOKEN = tokenMeta ? tokenMeta.content : "";
  const nativeMeta = document.querySelector('meta[name="local-cpa-native-window"]');
  const DEFAULT_ASK_OFFLINE_HINT = 'Optional: "Ask" and "Suggest with Local AI" use the free offline AI add-on. Tie-outs, review cards, reports, and Excel/.zip exports work without it.';

  const STATE = {
    activeSlug: "",
    activeTab: "firm",
    activeReport: "schedule-c",
    activeAdv: "calc",
    workspaces: [],
    workspaceDetail: null,
    queueData: null,
    docsData: null,
    docsQuery: "",
    docsTag: "",
    agentDecisionFilter: "all",
    agentDecisionLimit: 12,
    agentDecisionsExpanded: false,
    agentDecisionCompact: false,
    agentSelectedIdx: new Set(),
    chuteExpandedManual: false,
    briefCollapsed: false,
    briefEditing: false,
    clientSetupDismissed: {},
    setupHeroMix: "business_only",
    preferences: {
      auto_classify_on_upload: true,
      ai_speed_mode: "auto",
      ai_strictness: "balanced",
      upload_sound: true,
      default_preparer: "cpa",
      text_size: "normal",
    },
    appVersion: "",
    visibleGroups: [],
    selectedGroupIdx: 0,
    expandedGroups: new Set(),
    routineCollapsed: true,
    receiptPreviewCache: {},
    calcMeta: {},
    chatHistory: [],
    pendingRuleGroup: null,
    pendingSplitTxn: null,
    pendingAskTxnIds: [],
    lastReconCheck: null,
    selectedCsvFile: null,
    selectedAgentFile: null,
    ncSlugTouched: false,
    onboardingDismissed: false,
    aiCalloutDismissed: false,
    bootComplete: false,
    allowShutdown: false,
    nativeWindow: Boolean(nativeMeta && nativeMeta.content === "1"),
    llmReady: false,
    llmCheckedOnce: false,
    llmActiveModel: "",
    llmActiveModelLabel: "",
    llmServerNoModels: false,
    llmServerNames: "",
    localAiLifecycle: "",
    localAiPercent: 0,
    localAiErrorMsg: "",
    llmEndpoints: [],
    detectedModels: [],
    activeAskController: null,
    activeClassifyController: null,
    askRequestToken: 0,
  };

  function $(id) {
    return document.getElementById(id);
  }

  function esc(val) {
    return String(val == null ? "" : val).replace(/[&<>"']/g, (m) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[m]));
  }

  function formatInlineMd(raw) {
    const parts = String(raw == null ? "" : raw).split(/(`[^`\n]+`)/g);
    return parts
      .map((part) => {
        if (part.length >= 2 && part.startsWith("`") && part.endsWith("`")) {
          return '<code class="md-code">' + esc(part.slice(1, -1)) + "</code>";
        }
        let s = esc(part);
        s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
        s = s.replace(/__([^_]+)__/g, "<strong>$1</strong>");
        s = s.replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
        return s;
      })
      .join("");
  }

  function renderMarkdownSafe(rawMd) {
    const lines = String(rawMd == null ? "" : rawMd).replace(/\r\n/g, "\n").split("\n");
    const out = [];
    const listStack = [];
    let paraLines = [];
    let quoteLines = [];
    let inFence = false;
    let fenceLines = [];

    function flushPara() {
      if (!paraLines.length) return;
      out.push("<p>" + paraLines.map(formatInlineMd).join("<br />") + "</p>");
      paraLines = [];
    }

    function flushQuote() {
      if (!quoteLines.length) return;
      out.push('<blockquote class="md-quote">' + quoteLines.map(formatInlineMd).join("<br />") + "</blockquote>");
      quoteLines = [];
    }

    function closeListsAbove(targetIndent) {
      while (listStack.length > 0 && listStack[listStack.length - 1].indent > targetIndent) {
        const top = listStack.pop();
        if (top.liOpen) out.push("</li>");
        out.push("</" + top.type + ">");
      }
    }

    function flushAll() {
      flushPara();
      flushQuote();
      closeListsAbove(-1);
    }

    function splitTableRow(rowStr) {
      let s = rowStr.trim();
      if (s.startsWith("|")) s = s.slice(1);
      if (s.endsWith("|")) s = s.slice(0, -1);
      return s.split("|").map((c) => c.trim());
    }

    for (let i = 0; i < lines.length; i += 1) {
      const line = lines[i];

      if (/^\s*```/.test(line)) {
        if (inFence) {
          out.push('<pre class="code-out"><code>' + esc(fenceLines.join("\n")) + "</code></pre>");
          fenceLines = [];
          inFence = false;
        } else {
          flushAll();
          inFence = true;
          fenceLines = [];
        }
        continue;
      }

      if (inFence) {
        fenceLines.push(line);
        continue;
      }

      if (!line.trim()) {
        flushAll();
        continue;
      }

      // Markdown pipe table (header + separator row)
      if (
        line.includes("|") &&
        i + 1 < lines.length &&
        /^\s*\|?[\s:-]+\|[\s|:-]*$/.test(lines[i + 1])
      ) {
        flushAll();
        const headers = splitTableRow(line);
        i += 2;
        const bodyRows = [];
        while (i < lines.length && lines[i].trim() && lines[i].includes("|")) {
          bodyRows.push(splitTableRow(lines[i]));
          i += 1;
        }
        i -= 1;
        let tbl = '<div class="md-table-wrap"><table class="md-table"><thead><tr>';
        headers.forEach((h) => { tbl += "<th>" + formatInlineMd(h) + "</th>"; });
        tbl += "</tr></thead><tbody>";
        bodyRows.forEach((r) => {
          tbl += "<tr>";
          headers.forEach((_, idx) => { tbl += "<td>" + formatInlineMd(r[idx] || "") + "</td>"; });
          tbl += "</tr>";
        });
        tbl += "</tbody></table></div>";
        out.push(tbl);
        continue;
      }

      // Horizontal rule
      if (/^\s*(?:---+|\*\*\*+|___+)\s*$/.test(line)) {
        flushAll();
        out.push('<hr class="divider" />');
        continue;
      }

      // Headings
      const mHead = /^\s*(#{1,6})\s+(.+?)\s*$/.exec(line);
      if (mHead) {
        flushAll();
        const lvl = mHead[1].length;
        const tag = lvl <= 2 ? "h3" : lvl === 3 ? "h4" : "h5";
        out.push("<" + tag + ' class="md-h">' + formatInlineMd(mHead[2]) + "</" + tag + ">");
        continue;
      }

      // Blockquotes
      const mQuote = /^\s*>\s?(.*)$/.exec(line);
      if (mQuote) {
        flushPara();
        closeListsAbove(-1);
        quoteLines.push(mQuote[1]);
        continue;
      }
      flushQuote();

      // Unordered & ordered lists (supports nested 2/4-space sub-lists)
      const mList = /^(\s*)([-*+]|\d+\.)\s+(.+)$/.exec(line);
      if (mList) {
        flushPara();
        const indent = mList[1].replace(/\t/g, "  ").length;
        const listType = /^\d+\./.test(mList[2]) ? "ol" : "ul";
        const itemHtml = formatInlineMd(mList[3]);

        if (!listStack.length) {
          listStack.push({ type: listType, indent, liOpen: true });
          out.push("<" + listType + "><li>" + itemHtml);
        } else {
          const top = listStack[listStack.length - 1];
          if (indent > top.indent) {
            listStack.push({ type: listType, indent, liOpen: true });
            out.push("<" + listType + "><li>" + itemHtml);
          } else {
            closeListsAbove(indent);
            const cur = listStack[listStack.length - 1];
            if (!cur) {
              listStack.push({ type: listType, indent, liOpen: true });
              out.push("<" + listType + "><li>" + itemHtml);
            } else if (cur.type !== listType) {
              if (cur.liOpen) out.push("</li>");
              out.push("</" + cur.type + ">");
              listStack.pop();
              listStack.push({ type: listType, indent, liOpen: true });
              out.push("<" + listType + "><li>" + itemHtml);
            } else {
              if (cur.liOpen) out.push("</li>");
              cur.liOpen = true;
              out.push("<li>" + itemHtml);
            }
          }
        }
        continue;
      }

      closeListsAbove(-1);
      paraLines.push(line);
    }

    if (inFence) {
      out.push('<pre class="code-out"><code>' + esc(fenceLines.join("\n")) + "</code></pre>");
    }
    flushAll();
    return '<div class="md-prose">' + out.join("") + "</div>";
  }

  function fmtCents(cents) {
    const n = Number(cents || 0);
    const neg = n < 0;
    const abs = Math.abs(Math.trunc(n));
    const dollars = Math.floor(abs / 100);
    const rem = String(abs % 100).padStart(2, "0");
    return (neg ? "-$" : "$") + dollars.toLocaleString("en-US") + "." + rem;
  }

  function parseDollarsToCents(raw) {
    const cleaned = String(raw == null ? "" : raw).replace(/[$,\s]/g, "");
    if (!cleaned) return null;
    const m = /^([+-]?)(\d+)(?:\.(\d{1,2}))?$/.exec(cleaned);
    if (!m) {
      throw new Error("Invalid dollar amount: " + raw + " (use e.g. 1234.56 or -45.00)");
    }
    const sign = m[1] === "-" ? -1 : 1;
    const whole = parseInt(m[2], 10);
    const frac = parseInt((m[3] || "").padEnd(2, "0"), 10);
    return sign * (whole * 100 + frac);
  }

  let _bannerAutoHideTimer = null;

  function showBanner(msg, kind = "info") {
    if (_bannerAutoHideTimer) {
      clearTimeout(_bannerAutoHideTimer);
      _bannerAutoHideTimer = null;
    }
    ["global-banner", "agent-banner"].forEach((id) => {
      const el = $(id);
      if (!el) return;
      el.className = "banner banner-dismissible banner-" + kind + (id === "agent-banner" ? " mb-10" : "");
      el.textContent = "";
      const txt = document.createElement("span");
      txt.className = "banner-text";
      txt.textContent = msg;
      const closeBtn = document.createElement("button");
      closeBtn.type = "button";
      closeBtn.className = "banner-close";
      closeBtn.setAttribute("aria-label", "Dismiss message");
      closeBtn.title = "Dismiss";
      closeBtn.textContent = "×";
      closeBtn.addEventListener("click", () => hideBanner());
      el.appendChild(txt);
      el.appendChild(closeBtn);
      el.classList.remove("hidden");
    });
    if (kind === "ok" || kind === "info") {
      _bannerAutoHideTimer = setTimeout(() => {
        _bannerAutoHideTimer = null;
        hideBanner();
      }, 8000);
    }
  }

  function hideBanner() {
    if (_bannerAutoHideTimer) {
      clearTimeout(_bannerAutoHideTimer);
      _bannerAutoHideTimer = null;
    }
    ["global-banner", "agent-banner"].forEach((id) => {
      const el = $(id);
      if (el) el.classList.add("hidden");
    });
  }

  function setInlineError(id, msg) {
    const el = $(id);
    if (!el) return;
    if (!msg) {
      el.textContent = "";
      el.classList.add("hidden");
    } else {
      el.textContent = msg;
      el.classList.remove("hidden");
    }
  }

  let _modalReturnFocus = null;

  function restoreModalFocus() {
    let target = _modalReturnFocus;
    _modalReturnFocus = null;
    if (!target || !document.contains(target)) return;
    const closedDetails = target.closest("details:not([open])");
    if (closedDetails) {
      target = closedDetails.querySelector("summary") || closedDetails;
    }
    if (target && typeof target.focus === "function" && !target.closest(".hidden") && !target.closest(".modal-backdrop.hidden")) {
      target.focus();
    }
  }

  function openModal(id) {
    const el = $(id);
    if (!el) return;
    const active = document.activeElement;
    if (
      !_modalReturnFocus &&
      !anyModalOpen() &&
      active &&
      active !== document.body &&
      !el.contains(active) &&
      !active.closest(".modal-backdrop") &&
      !active.closest(".hidden")
    ) {
      const closedOrMenuDetails = active.closest("details");
      _modalReturnFocus = closedOrMenuDetails ? (closedOrMenuDetails.querySelector("summary") || active) : active;
    }
    document.querySelectorAll(".modal-backdrop:not(.hidden)").forEach((other) => {
      if (other !== el) other.classList.add("hidden");
    });
    el.classList.remove("hidden");
    document.body.classList.add("modal-open");
    const focusTarget = el.querySelector(".btn-close, [data-close-modal], button");
    if (focusTarget && typeof focusTarget.focus === "function") {
      focusTarget.focus();
    }
  }

  function closeModal(id, opts) {
    const el = $(id);
    if (el) el.classList.add("hidden");
    if (!anyModalOpen()) {
      document.body.classList.remove("modal-open");
    }
    const skipRestoreFocus = opts === true || Boolean(opts && opts.skipRestoreFocus);
    const preserveReturnFocus = Boolean(opts && opts.preserveReturnFocus);
    if (skipRestoreFocus) {
      if (!preserveReturnFocus) _modalReturnFocus = null;
    } else if (!anyModalOpen()) {
      restoreModalFocus();
    }
  }

  function anyModalOpen() {
    return Boolean(document.querySelector(".modal-backdrop:not(.hidden)"));
  }

  function closeTopmostModal() {
    const openModals = document.querySelectorAll(".modal-backdrop:not(.hidden)");
    if (!openModals.length) return false;
    openModals[openModals.length - 1].classList.add("hidden");
    if (!anyModalOpen()) {
      document.body.classList.remove("modal-open");
      restoreModalFocus();
    }
    return true;
  }

  function formatByteSize(bytes) {
    const n = Number(bytes || 0);
    if (!Number.isFinite(n) || n <= 0) return "0 KB";
    if (n >= 1024 * 1024) return (n / (1024 * 1024)).toFixed(1) + " MB";
    return Math.max(1, Math.round(n / 1024)) + " KB";
  }

  function formatContinuityStatus(status) {
    const s = String(status || "").toLowerCase();
    const map = {
      first_batch: "First statement imported",
      continuous: "Matches prior statement",
      ok: "Matches prior statement",
      gap_detected: "Gap from prior statement — check dates or balances",
      overlap_detected: "Overlaps prior statement dates",
      no_balances: "Balances not entered yet",
    };
    return map[s] || (s ? s.replace(/_/g, " ") : "Matches prior statement");
  }

  async function streamSmbClassify(payload, onProgress, signal) {
    const fetchOpts = {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-LocalCPA-Token": SESSION_TOKEN,
      },
      body: JSON.stringify(payload),
    };
    if (signal) fetchOpts.signal = signal;
    const resp = await fetch("/api/smb/classify/stream", fetchOpts);
    if (!resp.ok) {
      let msg = "HTTP " + resp.status;
      try {
        const j = await resp.json();
        if (j && j.error) msg = j.error;
      } catch (_e) {}
      throw new Error(msg);
    }
    if (!resp.body || !resp.body.getReader) {
      return await api("/api/smb/classify", payload);
    }
    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buf = "";
    let finalResult = null;
    while (true) {
      const chunk = await reader.read();
      if (chunk.done) break;
      buf += decoder.decode(chunk.value, { stream: true });
      let nl = buf.indexOf("\n");
      while (nl !== -1) {
        const line = buf.slice(0, nl).trim();
        buf = buf.slice(nl + 1);
        if (line) {
          const ev = JSON.parse(line);
          if (ev.type === "error") {
            throw new Error(ev.error || "Local AI classifier failed.");
          } else if (ev.type === "done") {
            finalResult = ev.result || {};
          } else if (onProgress) {
            onProgress(ev);
          }
        }
        nl = buf.indexOf("\n");
      }
    }
    if (buf.trim()) {
      const ev = JSON.parse(buf.trim());
      if (ev.type === "error") throw new Error(ev.error || "Local AI classifier failed.");
      if (ev.type === "done") finalResult = ev.result || {};
    }
    return finalResult || {};
  }

  async function api(path, body) {
    const headers = { "X-LocalCPA-Token": SESSION_TOKEN };
    const opts = { headers };
    if (body !== undefined) {
      opts.method = "POST";
      headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const resp = await fetch(path, opts);
    const data = await resp.json();
    if (!resp.ok) {
      throw new Error(data.error || "HTTP " + resp.status);
    }
    return data;
  }

  function blobToBase64(blob) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        const res = String(reader.result || "");
        const commaIdx = res.indexOf(",");
        resolve(commaIdx >= 0 ? res.slice(commaIdx + 1) : res);
      };
      reader.onerror = () => reject(new Error("Failed to encode file for native save dialog"));
      reader.readAsDataURL(blob);
    });
  }

  async function saveBlobFile(blob, filename) {
    const safeName = filename || "localcpa_export.bin";
    const nativeApi = window.pywebview && window.pywebview.api;
    if (nativeApi && typeof nativeApi.save_base64_file === "function") {
      const b64 = await blobToBase64(blob);
      const res = await nativeApi.save_base64_file(safeName, b64, SESSION_TOKEN);
      if (res && res.ok === false) {
        throw new Error(res.error || "Native save dialog failed");
      }
      if (res && res.saved) {
        showBanner("Saved " + (res.filename || safeName) + (res.path ? " to " + res.path : "") + ".", "ok");
      }
      return res;
    }
    if (STATE.nativeWindow) {
      const resp = await fetch("/api/desktop/save-file?filename=" + encodeURIComponent(safeName), {
        method: "POST",
        headers: {
          "Content-Type": "application/octet-stream",
          "X-LocalCPA-Token": SESSION_TOKEN,
        },
        body: blob,
      });
      const res = await resp.json().catch(() => ({ ok: false, error: "HTTP " + resp.status }));
      if (!resp.ok || (res && res.ok === false)) {
        throw new Error((res && res.error) || "Native save dialog failed");
      }
      if (res && res.saved) {
        showBanner("Saved " + (res.filename || safeName) + (res.path ? " to " + res.path : "") + ".", "ok");
      }
      return res;
    }
    const objUrl = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = objUrl;
    a.download = safeName;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(objUrl), 5000);
    return { ok: true, saved: true, filename: safeName };
  }

  async function copyTextToClipboard(text) {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (_e) {
        // WKWebView on http://127.0.0.1 may block async clipboard API; try execCommand fallback
      }
    }
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "readonly");
      ta.className = "sr-only";
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      ta.remove();
      return Boolean(ok);
    } catch (_e) {
      return false;
    }
  }

  function sourceBadge(src) {
    const map = {
      guardrail: ["Guardrail", "badge-warn"],
      firm_rule: ["Firm Rule", "badge-ok"],
      client_rule: ["Client Rule", "badge-ok"],
      merchant_pack: ["Merchant Pack", "badge-info"],
      history: ["History", "badge-ok"],
      llm: ["Local LLM", "badge-purple"],
      manual: ["Manual", "badge-muted"],
      none: ["Uncovered", "badge-muted"],
    };
    const pair = map[src] || [src || "None", "badge-muted"];
    return '<span class="' + pair[1] + '">' + esc(pair[0]) + "</span>";
  }

  function statusBadge(st) {
    const map = {
      needs_review: ["Needs Review", "badge-warn"],
      ready: ["Ready", "badge-info"],
      ask_client: ["Ask Client", "badge-err"],
      posted: ["Posted", "badge-ok"],
      excluded_dup: ["Excluded Dup", "badge-muted"],
    };
    const pair = map[st] || [st, "badge-muted"];
    return '<span class="' + pair[1] + '">' + esc(pair[0]) + "</span>";
  }

  function accountOptionsHtml(selectedCode, excludeCodes) {
    const accts = (STATE.workspaceDetail && STATE.workspaceDetail.accounts) || [];
    const skip = excludeCodes instanceof Set ? excludeCodes : new Set(Array.isArray(excludeCodes) ? excludeCodes : []);
    let html = '<option value="">-- Select GL Account --</option>';
    accts.forEach((a) => {
      if (skip.has(a.code) && a.code !== selectedCode) return;
      const sel = a.code === selectedCode ? " selected" : "";
      const tag = a.tax_line && a.tax_line !== "NONE_balance_sheet" ? " [" + a.tax_line + "]" : "";
      html += '<option value="' + esc(a.code) + '"' + sel + ">" + esc(a.code + " · " + a.name + tag) + "</option>";
    });
    return html;
  }

  function switchTab(tabName) {
    STATE.activeTab = tabName;
    document.querySelectorAll(".nav-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === tabName);
    });
    document.querySelectorAll(".panel").forEach((p) => {
      p.classList.toggle("active", p.id === "tab-" + tabName);
    });

    if (tabName === "firm") loadFirmOverview();
    if (tabName === "review" && STATE.activeSlug) loadReviewTab();
    if (tabName === "reconcile" && STATE.activeSlug) loadReconcileTab();
    if (tabName === "reports" && STATE.activeSlug) runActiveReport();
    if (tabName === "tax" && STATE.activeSlug) loadTaxTab();
    if (tabName === "ask") detectLlms();
    if (tabName === "advanced") {
      if (STATE.activeAdv === "ledger") refreshAdvLedger();
      if (STATE.activeAdv === "rag") loadRagStats();
    }
  }

  function isNativeDesktopWindow() {
    return Boolean(STATE.nativeWindow || (window.pywebview && window.pywebview.api));
  }

  function syncStopServerButtonVisibility() {
    const btnStop = $("btn-stop-server");
    if (!btnStop) return;
    btnStop.classList.toggle("hidden", isNativeDesktopWindow() || !STATE.allowShutdown);
  }

  function updateWorkspaceSwitcherVisibility() {
    const wsSwitcher = document.querySelector(".workspace-switcher");
    if (wsSwitcher) {
      wsSwitcher.classList.toggle("hidden", STATE.workspaces.length === 0);
    }
  }

  function updateClientVisibility() {
    const hasClient = Boolean(STATE.activeSlug);
    const agEmpty = $("agent-empty-state");
    const agBody = $("agent-active-body");
    if (agEmpty) agEmpty.classList.toggle("hidden", hasClient || !STATE.bootComplete);
    if (agBody) agBody.classList.toggle("hidden", !hasClient);
    updateWorkspaceSwitcherVisibility();
    const chainPill = $("pill-chain-status");
    if (chainPill && !hasClient) {
      chainPill.className = "pill pill-neutral hidden";
      chainPill.textContent = "Firm View";
    }
    $("active-client-home").classList.toggle("hidden", !hasClient);
    $("review-no-client").classList.toggle("hidden", hasClient);
    $("review-workspace-content").classList.toggle("hidden", !hasClient);
    $("reconcile-no-client").classList.toggle("hidden", hasClient);
    $("reconcile-workspace-content").classList.toggle("hidden", !hasClient);
    $("reports-no-client").classList.toggle("hidden", hasClient);
    $("reports-workspace-content").classList.toggle("hidden", !hasClient);
    $("tax-no-client").classList.toggle("hidden", hasClient);
    $("tax-workspace-content").classList.toggle("hidden", !hasClient);

    const scopeBadge = $("ask-scope-badge");
    if (scopeBadge) {
      if (hasClient) {
        scopeBadge.className = "badge-ok";
        scopeBadge.textContent = "Scope: 8-Tool Read-Only SMB Ask (" + STATE.activeSlug + ")";
      } else {
        scopeBadge.className = "badge-info";
        scopeBadge.textContent = "Scope: Institutional / Firm View (click a demo chip to auto-load Apex Plumbing)";
      }
    }
  }

  async function selectWorkspace(slug) {
    const nextSlug = slug || "";
    const switchedClient = nextSlug !== STATE.activeSlug;
    STATE.activeSlug = nextSlug;
    try {
      sessionStorage.setItem("local_cpa_active_slug", STATE.activeSlug);
      if (STATE.activeSlug) {
        localStorage.setItem("local_cpa_active_slug", STATE.activeSlug);
      } else {
        localStorage.removeItem("local_cpa_active_slug");
      }
    } catch (_e) {
      // Ignore storage errors in strict browser modes
    }
    if (switchedClient) {
      if (STATE.activeAskController) {
        try { STATE.activeAskController.abort(); } catch (_e) {}
        STATE.activeAskController = null;
      }
      if (STATE.activeClassifyController) {
        try { STATE.activeClassifyController.abort(); } catch (_e) {}
        STATE.activeClassifyController = null;
      }
      STATE.askRequestToken = (STATE.askRequestToken || 0) + 1;
      STATE.selectedAgentFile = null;
      STATE.selectedAgentFiles = [];
      STATE.agentDecisionFilter = "all";
      STATE.agentDecisionLimit = 12;
      STATE.agentSelectedIdx = new Set();
      STATE.chuteExpandedManual = false;
      STATE.briefCollapsed = false;
      STATE.briefEditing = false;
      STATE.docsData = null;
      STATE.docsQuery = "";
      STATE.docsTag = "";
      if ($("ag-opening")) $("ag-opening").value = "";
      if ($("ag-closing")) $("ag-closing").value = "";
      if ($("ag-file-input")) $("ag-file-input").value = "";
      if ($("ag-file-label")) $("ag-file-label").textContent = "Auto-sorts Checking & Card statements · $0.00 tie-outs · Auto-files supporting tax, insurance & mortgage PDFs";
      ["ag-import-result", "ag-decision-banner", "ag-packet-result", "agent-banner", "ag-ask-output"].forEach((id) => {
        const el = $(id);
        if (el) {
          el.textContent = "";
          el.classList.add("hidden");
        }
      });
      if ($("ag-btn-download-packet")) $("ag-btn-download-packet").classList.add("hidden");
      if ($("agent-import-card")) $("agent-import-card").classList.remove("hidden");
    }
    STATE.workspaceDetail = null;
    STATE.queueData = null;
    STATE.expandedGroups.clear();
    STATE.selectedGroupIdx = 0;
    $("client-switcher").value = STATE.activeSlug;
    updateClientVisibility();

    const chainPill = $("pill-chain-status");
    if (!STATE.activeSlug) {
      chainPill.className = "pill pill-neutral hidden";
      chainPill.textContent = "Firm View";
      await loadFirmOverview();
      return;
    }

    try {
      const detail = await api("/api/smb/workspace?slug=" + encodeURIComponent(STATE.activeSlug));
      STATE.workspaceDetail = detail;
      const c = detail.chain || {};
      if (c.valid) {
        chainPill.className = "pill pill-ok";
        chainPill.textContent = "Audit Trail Verified (" + c.entries_verified + " JEs)";
      } else {
        chainPill.className = "pill pill-err";
        chainPill.textContent = "Audit Trail Error";
      }

      const ty = String((detail.workspace && detail.workspace.tax_year) || 2026);
      $("report-year").value = ty;
      $("report-start").value = ty + "-01-01";
      $("report-end").value = ty + "-12-31";
      $("tax-1099-year").value = ty === "2025" ? "2025" : "2026";
      $("packet-year").value = ty === "2025" ? "2025" : "2026";
      $("lock-through").value = ty + "-12-31";

      populateWorkspaceSelects();
      renderActiveClientHome();

      if (STATE.activeTab === "review") await loadReviewTab();
      if (STATE.activeTab === "reconcile") await loadReconcileTab();
      if (STATE.activeTab === "reports") await runActiveReport();
      if (STATE.activeTab === "tax") await loadTaxTab();
      await refreshAgentWorkspace();
    } catch (err) {
      showBanner("Failed to load workspace: " + err.message, "err");
    }
  }

  function populateWorkspaceSelects() {
    const detail = STATE.workspaceDetail;
    if (!detail) return;

    const acctHtml = accountOptionsHtml("");
    $("active-account-picker").innerHTML = acctHtml;
    $("rule-account").innerHTML = acctHtml;

    const bankAccts = detail.bank_accounts || [];
    const baOpts = bankAccts.length
      ? bankAccts.map((b) => '<option value="' + esc(b.id) + '">' + esc(b.account_code + " · " + b.account_name + (b.last4 ? " (••" + b.last4 + ")" : "") + " [" + b.kind + "]") + "</option>").join("")
      : '<option value="">-- Add a Bank / Card Account First --</option>';

    $("csv-bank-account").innerHTML = baOpts;
    $("recon-account").innerHTML = baOpts;
    $("queue-acct-filter").innerHTML = '<option value="">All Accounts</option>' + (bankAccts.length ? baOpts : "");

    // Bank accounts list card
    if (!bankAccts.length) {
      $("bank-accounts-list").innerHTML = '<p class="hint">No bank or credit-card accounts added yet. Click "+ Add Account" to configure checking/card CSV sign conventions and opening balances.</p>';
    } else {
      let html = '<div class="table-scroll-wrap"><table><thead><tr><th>GL</th><th>Account</th><th>Kind</th><th>Sign</th></tr></thead><tbody>';
      bankAccts.forEach((b) => {
        html += "<tr><td><code>" + esc(b.account_code) + "</code></td><td>" +
          esc(b.account_name) + (b.institution ? " <span class=\"hint\">(" + esc(b.institution) + (b.last4 ? " ••" + esc(b.last4) : "") + ")</span>" : "") +
          "</td><td>" + esc(b.kind) + "</td><td><code>" + esc(b.sign_convention) + "</code></td></tr>";
      });
      html += "</tbody></table></div>";
      $("bank-accounts-list").innerHTML = html;
    }

    // Populate recon batches dropdown
    const batches = detail.batches || [];
    let batchHtml = '<option value="">Manual Period Entry</option>';
    batches.forEach((b) => {
      batchHtml += '<option value="' + esc(b.id) + '" data-ba="' + esc(b.bank_account_id) +
        '" data-start="' + esc(b.period_start) + '" data-end="' + esc(b.period_end) +
        '" data-open="' + esc(b.opening_cents == null ? "" : b.opening_cents) +
        '" data-close="' + esc(b.closing_cents == null ? "" : b.closing_cents) + '">' +
        esc("Batch #" + b.id + " · " + b.period_start + " → " + b.period_end + " (" + b.row_count + " rows)") +
        "</option>";
    });
    $("recon-batch").innerHTML = batchHtml;

    // Populate Tax Profile fields
    const tp = detail.tax_profile || {};
    $("tp-status").value = tp.filing_status || (detail.workspace && detail.workspace.filing_status) || "single";
    $("tp-prior-tax").value = ((Number(tp.prior_year_tax_cents || 0)) / 100).toFixed(2);
    $("tp-prior-agi").value = ((Number(tp.prior_year_agi_cents || 0)) / 100).toFixed(2);
    $("tp-w2").value = ((Number(tp.w2_wages_cents || 0)) / 100).toFixed(2);
    $("tp-sstb").checked = Boolean(tp.is_sstb);
  }

  // ==================== TAB 1: FIRM / HOME ====================

  async function loadFirmOverview() {
    try {
      const data = await api("/api/smb/firm-overview");
      STATE.workspaces = data.clients || [];
      updateWorkspaceSwitcherVisibility();

      const sw = $("client-switcher");
      const current = STATE.activeSlug;
      sw.innerHTML = '<option value="">All Clients — Firm Dashboard</option>' +
        STATE.workspaces.map((c) => '<option value="' + esc(c.slug) + '">' + esc(c.display_name + " (" + c.slug + " · TY" + c.tax_year + ")") + "</option>").join("");
      sw.value = current;

      $("kpi-clients").textContent = String(data.client_count || 0);
      const t = data.totals || {};
      $("kpi-needs-review").textContent = String(t.needs_review_count || 0);
      $("kpi-ready").textContent = String(t.ready_unposted_count || 0);
      $("kpi-ask").textContent = String(t.ask_client_count || 0);
      $("kpi-unrecon").textContent = String(t.unreconciled_batches_count || 0);
      $("kpi-w9").textContent = String(t.missing_w9_1099_count || 0);

      if (!STATE.workspaces.length) {
        $("firm-clients-table").innerHTML =
          '<div class="empty-state"><p class="hint">No client workspaces created yet. Load the 1-click 12-month sample client or create a new Schedule C workspace.</p>' +
          '<div class="btn-row btn-row-center mt-10"><button type="button" class="btn btn-accent-sm" data-action="seed-demo">Load Sample Client (Apex Plumbing Demo)</button></div></div>';
      } else {
        let html = "<table><thead><tr><th>Client</th><th>Tax Year</th><th class=\"num\">Needs Review</th><th class=\"num\">Ready</th><th class=\"num\">Ask Client</th><th class=\"num\">Unreconciled</th><th class=\"num\">Missing W-9</th><th>Lock</th><th>Hash Chain</th></tr></thead><tbody>";
        STATE.workspaces.forEach((c) => {
          const lockLabel = c.active_period_lock
            ? '<span class="badge-info">' + esc(c.active_period_lock.event_type + " " + c.active_period_lock.lock_through_date) + "</span>"
            : '<span class="badge-muted">Open</span>';
          const chainLabel = c.chain_valid
            ? '<span class="badge-ok">Verified (' + esc(c.entries_verified) + ")</span>"
            : '<span class="badge-err">Invalid</span>';
          html += '<tr class="clickable-row" data-select-slug="' + esc(c.slug) + '">' +
            "<td><strong>" + esc(c.display_name) + "</strong><div class=\"reason-sub\">" + esc(c.slug) + "</div></td>" +
            "<td>" + esc(c.tax_year) + "</td>" +
            '<td class="num">' + esc(c.needs_review_count) + "</td>" +
            '<td class="num">' + esc(c.ready_unposted_count) + "</td>" +
            '<td class="num">' + esc(c.ask_client_count) + "</td>" +
            '<td class="num">' + esc(c.unreconciled_batches_count) + "</td>" +
            '<td class="num">' + esc(c.missing_w9_1099_count) + "</td>" +
            "<td>" + lockLabel + "</td>" +
            "<td>" + chainLabel + "</td></tr>";
        });
        html += "</tbody></table>";
        $("firm-clients-table").innerHTML = html;
      }

      if (STATE.activeSlug) {
        renderActiveClientHome();
      }
    } catch (err) {
      showBanner("Firm overview failed: " + err.message, "err");
    }
  }

  function renderActiveClientHome() {
    const detail = STATE.workspaceDetail;
    if (!detail) return;
    const ws = detail.workspace;
    const firmRow = STATE.workspaces.find((c) => c.slug === ws.slug) || {};
    const chain = detail.chain || {};
    const batches = detail.batches || [];

    const checkHtml =
      "<p><strong>" + esc(ws.display_name) + "</strong> · <code>" + esc(ws.slug) + "</code> · TY" + esc(ws.tax_year) + " · " + esc(ws.filing_status.toUpperCase()) + "</p>" +
      "<table><tbody>" +
      "<tr><td>Bank / Card Accounts Configured</td><td class=\"num\">" + esc((detail.bank_accounts || []).length) + "</td></tr>" +
      "<tr><td>Imported Statements</td><td class=\"num\">" + esc(batches.length) + "</td></tr>" +
      "<tr><td>Transactions Needing Review</td><td class=\"num\">" + esc(firmRow.needs_review_count ?? 0) + "</td></tr>" +
      "<tr><td>Transactions Ready to Post</td><td class=\"num\">" + esc(firmRow.ready_unposted_count ?? 0) + "</td></tr>" +
      "<tr><td>Open Ask-Client Items</td><td class=\"num\">" + esc(firmRow.ask_client_count ?? 0) + "</td></tr>" +
      "<tr><td>Unreconciled Statement Batches</td><td class=\"num\">" + esc(firmRow.unreconciled_batches_count ?? 0) + "</td></tr>" +
      "<tr><td>1099 Vendors Missing W-9</td><td class=\"num\">" + esc(firmRow.missing_w9_1099_count ?? 0) + "</td></tr>" +
      "<tr><td>Ledger Hash Chain Head</td><td class=\"num\"><code>" + esc(String(chain.head_hash || "GENESIS").slice(0, 16)) + "</code></td></tr>" +
      "</tbody></table>";
    $("client-checklist-body").innerHTML = checkHtml;

    const lk = detail.active_lock;
    $("client-lock-status").innerHTML = lk
      ? '<span class="badge-info">Active: ' + esc(lk.event_type) + " through " + esc(lk.lock_through_date) + "</span> <span class=\"hint\">" + esc(lk.reason) + "</span>"
      : '<span class="badge-muted">No period lock recorded (all dates open).</span>';
  }

  // ==================== TAB 2: STATEMENTS & REVIEW ====================

  async function loadReviewTab() {
    if (!STATE.activeSlug) return;
    setInlineError("queue-action-error", "");
    try {
      const st = $("queue-status-filter").value;
      const ba = $("queue-acct-filter").value;
      let url = "/api/smb/review-queue?slug=" + encodeURIComponent(STATE.activeSlug);
      if (st && st !== "all") url += "&status=" + encodeURIComponent(st);
      if (ba) url += "&bank_account_id=" + encodeURIComponent(ba);
      const data = await api(url);
      STATE.queueData = data;
      renderReviewQueue();
      if (typeof loadReceiptsAndMatches === "function") {
        await loadReceiptsAndMatches();
      }
      if (typeof refreshDocumentsVault === "function") {
        await refreshDocumentsVault();
      }
    } catch (err) {
      setInlineError("queue-action-error", "Failed to load review queue: " + err.message);
    }
  }

  function exceptionBucketBadge(bucket) {
    if (bucket === "guardrail_block") return '<span class="badge-err">Guardrail</span>';
    if (bucket === "category_drift") return '<span class="badge-warn">Category Drift</span>';
    if (bucket === "low_confidence") return '<span class="badge-purple">Low Confidence</span>';
    if (bucket === "uncategorized") return '<span class="badge-muted">Uncategorized</span>';
    return '<span class="badge-ok">Routine Match</span>';
  }

  async function loadReceiptDataUrl(receiptId) {
    if (!STATE.activeSlug || !receiptId) return null;
    const cacheKey = STATE.activeSlug + "|" + receiptId;
    if (STATE.receiptPreviewCache[cacheKey]) {
      return STATE.receiptPreviewCache[cacheKey];
    }
    const url = "/api/smb/receipts/file?slug=" + encodeURIComponent(STATE.activeSlug) + "&receipt_id=" + encodeURIComponent(receiptId);
    const resp = await fetch(url, {
      headers: { "X-LocalCPA-Token": SESSION_TOKEN },
    });
    if (!resp.ok) return null;
    const blob = await resp.blob();
    const dataUrl = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error("Failed to read receipt preview"));
      reader.readAsDataURL(blob);
    });
    STATE.receiptPreviewCache[cacheKey] = dataUrl;
    return dataUrl;
  }

  async function openReceiptFile(receiptId, filename) {
    if (!STATE.activeSlug || !receiptId) return;
    try {
      const url = "/api/smb/receipts/file?slug=" + encodeURIComponent(STATE.activeSlug) + "&receipt_id=" + encodeURIComponent(receiptId);
      const resp = await fetch(url, {
        headers: { "X-LocalCPA-Token": SESSION_TOKEN },
      });
      if (!resp.ok) {
        throw new Error("Could not load receipt file (" + resp.status + ")");
      }
      const blob = await resp.blob();
      await saveBlobFile(blob, filename || ("receipt_" + receiptId));
    } catch (err) {
      setInlineError("queue-action-error", err.message);
    }
  }

  function renderEvidencePane() {
    const pane = $("review-evidence-pane");
    if (!pane) return;
    const g = getSelectedGroup();
    if (!g) {
      pane.innerHTML =
        '<div class="evidence-pane-head"><div><div class="evidence-pane-title">Side-by-Side Evidence</div>' +
        '<div class="hint">Select any payee group to inspect raw bank memos, source citations, drift history, and attached receipts.</div></div></div>';
      return;
    }

    const acctLabel = g.suggested_account_code
      ? (g.suggested_account_code + (g.suggested_account_name ? " " + g.suggested_account_name : ""))
      : "Uncategorized";
    const ev = g.evidence || {};
    const receipts = ev.receipts || [];
    const txns = g.transactions || [];

    let html =
      '<div class="evidence-pane-head">' +
      '<div><div class="evidence-pane-title">' + esc(g.norm_payee) + "</div>" +
      '<div class="hint">' + esc(g.txn_count) + " txn(s) · Net <strong>" + esc(fmtCents(g.net_cents)) + "</strong> · Suggested: <code>" + esc(acctLabel) + "</code></div></div>" +
      "<div>" + exceptionBucketBadge(g.exception_bucket) + "</div>" +
      "</div>";

    if (g.category_drift && g.drift_summary) {
      html += '<div class="drift-banner">⚠ Category Drift: ' + esc(g.drift_summary) + "</div>";
    }

    if ((g.guardrail_flags && g.guardrail_flags.length) || g.has_de_minimis_flag || g.status === "ask_client") {
      html += '<div class="evidence-section"><div class="evidence-section-label">Guardrails &amp; Flags</div><div class="btn-row">';
      if (g.status === "ask_client") html += '<span class="badge-err">Awaiting Client Answer</span>';
      if (g.has_de_minimis_flag) html += '<span class="badge-warn">&ge;$2,500 De Minimis Review</span>';
      (g.guardrail_flags || []).forEach((fl) => {
        html += '<span class="badge-warn">' + esc(fl) + "</span>";
      });
      html += "</div></div>";
    }

    html += '<div class="evidence-section"><div class="evidence-section-label">Raw Bank Memo &amp; Source Lineage</div>';
    const shownTxns = txns.slice(0, 5);
    shownTxns.forEach((t) => {
      const tev = t.evidence || {};
      const cit = tev.source_citation || "";
      html +=
        '<div class="evidence-txn-card">' +
        '<div class="evidence-txn-meta"><span>#' + esc(t.bank_txn_id) + " · " + esc(t.txn_date) + " · <code>" + esc(t.bank_account_code) + "</code></span><strong>" + esc(fmtCents(t.signed_cents)) + "</strong></div>" +
        '<div class="evidence-memo">' + esc(tev.raw_memo || t.raw_description || "") + "</div>" +
        (cit ? '<div class="evidence-citation" title="Source lineage citation">' + esc(cit) + "</div>" : "") +
        (t.client_question ? '<div class="reason-sub">Client Q: ' + esc(t.client_question) + "</div>" : "") +
        (t.client_answer ? '<div class="reason-sub">Client A: ' + esc(t.client_answer) + "</div>" : "") +
        "</div>";
    });
    if (txns.length > shownTxns.length) {
      html += '<div class="hint">+ ' + esc(txns.length - shownTxns.length) + " more transaction(s) in this group (expand row to view all).</div>";
    }
    html += "</div>";

    html += '<div class="evidence-section"><div class="evidence-section-label">Attached Receipts (' + esc(receipts.length) + ")</div>";
    if (!receipts.length) {
      html += '<div class="hint">No receipts attached to this group yet.</div>';
    } else {
      receipts.forEach((rc) => {
        const isImg = rc.mime_type === "image/png" || rc.mime_type === "image/jpeg";
        const amtTxt = rc.amount_cents != null ? fmtCents(rc.amount_cents) : "—";
        html +=
          '<div class="receipt-evidence-card">' +
          '<div class="evidence-txn-meta"><strong>' + esc(rc.filename) + "</strong><span>" + esc(amtTxt) + "</span></div>" +
          '<div class="hint">' + esc(rc.mime_type || "file") +
          (rc.receipt_date ? " · " + esc(rc.receipt_date) : "") +
          (rc.vendor_hint ? " · " + esc(rc.vendor_hint) : "") + "</div>" +
          (rc.note ? '<div class="reason-sub">' + esc(rc.note) + "</div>" : "") +
          (isImg ? '<img class="receipt-thumb hidden" data-receipt-preview-id="' + esc(rc.receipt_id) + '" alt="' + esc(rc.filename) + '" />' : "") +
          '<div class="mt-10"><button type="button" class="btn btn-sec btn-xs" data-action="open-receipt-file" data-receipt-id="' + esc(rc.receipt_id) + '" data-receipt-filename="' + esc(rc.filename) + '">Open / Download</button></div>' +
          "</div>";
      });
    }
    html += "</div>";

    pane.innerHTML = html;

    // Hydrate inline image previews via authenticated fetch -> data: URL (CSP-safe)
    pane.querySelectorAll("img[data-receipt-preview-id]").forEach((img) => {
      const rid = img.getAttribute("data-receipt-preview-id");
      loadReceiptDataUrl(rid).then((dataUrl) => {
        if (dataUrl && img.isConnected) {
          img.src = dataUrl;
          img.classList.remove("hidden");
        }
      }).catch(() => {});
    });
  }

  function renderGroupTableHtml(entries) {
    let html = "<table><thead><tr><th>Payee Group</th><th>Priority</th><th class=\"num\">Txns</th><th class=\"num\">Net Amount</th><th>Suggested GL</th><th>Provenance &amp; Guardrails</th><th>Status</th><th>Actions</th></tr></thead><tbody>";

    entries.forEach(({ group: g, idx }) => {
      const key = g.norm_payee + "|" + g.status;
      const isSel = idx === STATE.selectedGroupIdx;
      const isExp = STATE.expandedGroups.has(key);
      const arrow = isExp ? "▾" : "▸";
      const hasRepeat = (g.transactions || []).some((t) => t.within_batch_repeat);
      const confTxt = g.confidence != null ? " · " + Math.round(Number(g.confidence) * 100) + "%" : "";
      const rcCount = ((g.evidence && g.evidence.receipts) || []).length;

      let flagsHtml = "";
      if (g.has_prior_month_drift) {
        flagsHtml += ' <span class="badge-warn">Drift vs Prior (' + esc(g.drift_prior_account || g.prior_posted_account_code || "?") + ")</span>";
      }
      if (g.has_de_minimis_flag) {
        flagsHtml += ' <span class="badge-warn">$2,500 De Minimis</span>';
      }
      if (hasRepeat) {
        flagsHtml += ' <span class="badge-info">Repeat Charge</span>';
      }
      if (g.paired_count > 0) {
        flagsHtml += ' <span class="badge-ok">Paired XFER (' + esc(g.paired_count) + ")</span>";
      }
      if (rcCount > 0) {
        flagsHtml += ' <span class="badge-info">Receipt (' + esc(rcCount) + ")</span>";
      }
      (g.guardrail_flags || []).forEach((fl) => {
        flagsHtml += ' <span class="badge-warn">' + esc(fl) + "</span>";
      });

      const canAct = g.status !== "posted";
      html += '<tr class="group-row' + (isSel ? " selected" : "") + '" data-group-idx="' + idx + '">' +
        '<td><button type="button" class="btn btn-sec btn-xs" data-action="toggle-expand" data-group-idx="' + idx + '">' + arrow + "</button> <strong>" + esc(g.norm_payee) + "</strong></td>" +
        "<td>" + exceptionBucketBadge(g.exception_bucket) + "</td>" +
        '<td class="num">' + esc(g.txn_count) + "</td>" +
        '<td class="num">' + esc(fmtCents(g.net_cents)) + "</td>" +
        "<td><code>" + esc(g.suggested_account_code || "—") + "</code></td>" +
        "<td>" + sourceBadge(g.suggestion_source) + '<span class="hint">' + esc(confTxt) + "</span>" + flagsHtml +
        (g.category_drift && g.drift_summary ? '<div class="reason-sub">' + esc(g.drift_summary) + "</div>" : "") +
        (g.reason ? '<div class="reason-sub">' + esc(g.reason) + "</div>" : "") + "</td>" +
        "<td>" + statusBadge(g.status) + "</td>" +
        '<td><div class="btn-row">' +
        (canAct
          ? '<button type="button" class="btn btn-primary btn-xs" data-action="approve-group" data-group-idx="' + idx + '">Approve</button>' +
            '<button type="button" class="btn btn-sec btn-xs" data-action="rule-group" data-group-idx="' + idx + '">+Rule</button>' +
            '<button type="button" class="btn btn-sec btn-xs" data-action="draw-group" data-group-idx="' + idx + '">Draw</button>' +
            '<button type="button" class="btn btn-sec btn-xs" data-action="xfer-group" data-group-idx="' + idx + '">Xfer</button>' +
            '<button type="button" class="btn btn-sec btn-xs" data-action="split-group" data-group-idx="' + idx + '">Split</button>' +
            '<button type="button" class="btn btn-sec btn-xs" data-action="ask-group" data-group-idx="' + idx + '">Ask</button>'
          : '<span class="hint">Posted</span>') +
        "</div></td></tr>";

      if (isExp) {
        html += '<tr class="detail-row"><td colspan="8"><table class="detail-table"><thead><tr><th>ID</th><th>Date</th><th>Acct</th><th>Raw Statement Description</th><th class="num">Amount</th><th>Flags / Notes</th><th>Row Actions</th></tr></thead><tbody>';
        (g.transactions || []).forEach((t) => {
          let rowFlags = "";
          if (t.category_drift || t.prior_month_drift) rowFlags += ' <span class="badge-warn">Drift vs ' + esc(t.drift_prior_account || t.prior_posted_account_code || "?") + "</span>";
          if (t.de_minimis_flag) rowFlags += ' <span class="badge-warn">&ge;$2,500</span>';
          if (t.within_batch_repeat) rowFlags += ' <span class="badge-info">Repeat #' + esc(t.duplicate_ordinal) + "</span>";
          if (t.paired_bank_txn_id) rowFlags += ' <span class="badge-ok">Paired #' + esc(t.paired_bank_txn_id) + "</span>";
          if (t.splits && t.splits.length) rowFlags += ' <span class="badge-info">Split (' + esc(t.splits.length) + ")</span>";
          if (t.evidence && t.evidence.source_citation) rowFlags += ' <span class="evidence-citation">' + esc(t.evidence.source_citation) + "</span>";
          if (t.client_question) rowFlags += '<div class="reason-sub">Q: ' + esc(t.client_question) + "</div>";
          html += "<tr><td>#" + esc(t.bank_txn_id) + "</td><td>" + esc(t.txn_date) + "</td><td><code>" + esc(t.bank_account_code) + "</code></td><td>" + esc(t.raw_description) + "</td>" +
            '<td class="num">' + esc(fmtCents(t.signed_cents)) + "</td><td>" + rowFlags + "</td><td><div class=\"btn-row\">" +
            (t.status !== "posted"
              ? '<button type="button" class="btn btn-sec btn-xs" data-action="split-txn" data-txn-id="' + esc(t.bank_txn_id) + '">Split</button>' +
                '<button type="button" class="btn btn-sec btn-xs" data-action="xfer-txn" data-txn-id="' + esc(t.bank_txn_id) + '">Xfer</button>' +
                '<button type="button" class="btn btn-sec btn-xs" data-action="ask-txn" data-txn-id="' + esc(t.bank_txn_id) + '">Ask</button>'
              : '<span class="hint">JE #' + esc(t.posted_entry_id) + "</span>") +
            "</div></td></tr>";
        });
        html += "</tbody></table></td></tr>";
      }
    });

    html += "</tbody></table>";
    return html;
  }

  function renderReviewQueue() {
    const data = STATE.queueData;
    if (!data) return;

    const c = data.counts_by_status || {};
    const ec = data.exception_counts || {};
    $("ready-count-badge").textContent = String(c.ready || 0);
    let countsHtml =
      '<span class="badge-warn">Needs Review: ' + esc(c.needs_review || 0) + "</span>" +
      '<span class="badge-info">Ready: ' + esc(c.ready || 0) + "</span>" +
      '<span class="badge-err">Ask Client: ' + esc(c.ask_client || 0) + "</span>" +
      '<span class="badge-ok">Posted: ' + esc(c.posted || 0) + "</span>" +
      '<span class="badge-muted">Excluded: ' + esc(c.excluded_dup || 0) + "</span>";
    if (ec.guardrail_block) countsHtml += ' <span class="badge-err">Guardrail: ' + esc(ec.guardrail_block) + "</span>";
    if (ec.category_drift) countsHtml += ' <span class="badge-warn">Drift: ' + esc(ec.category_drift) + "</span>";
    if (ec.low_confidence) countsHtml += ' <span class="badge-purple">Low Conf: ' + esc(ec.low_confidence) + "</span>";
    if (ec.uncategorized) countsHtml += ' <span class="badge-muted">Uncategorized: ' + esc(ec.uncategorized) + "</span>";
    if (data.routine_count) countsHtml += ' <span class="badge-ok">Routine: ' + esc(data.routine_count) + "</span>";
    $("queue-status-counts").innerHTML = countsHtml;

    const search = ($("queue-search").value || "").trim().toLowerCase();
    const groups = (data.groups || []).filter((g) => {
      if (!search) return true;
      if ((g.norm_payee || "").toLowerCase().includes(search)) return true;
      return (g.transactions || []).some((t) => (t.raw_description || "").toLowerCase().includes(search));
    });
    STATE.visibleGroups = groups;
    if (STATE.selectedGroupIdx >= groups.length) {
      STATE.selectedGroupIdx = Math.max(0, groups.length - 1);
    }

    const box = $("review-queue-container");
    if (!groups.length) {
      box.innerHTML = '<p class="hint">No transaction groups match the current filter.</p>';
      renderEvidencePane();
      return;
    }

    syncAccountPickerToSelected();

    const exceptionEntries = [];
    const routineEntries = [];
    groups.forEach((g, idx) => {
      if (g.exception_bucket === "routine_rule_match") {
        routineEntries.push({ group: g, idx });
      } else {
        exceptionEntries.push({ group: g, idx });
      }
    });

    let html = "";
    if (exceptionEntries.length) {
      html += '<div class="queue-section-head"><span>Exceptions Requiring Review (' + esc(exceptionEntries.length) + ")</span>" +
        '<span class="hint">Sorted: Guardrail → Category Drift → Low Confidence → Uncategorized</span></div>';
      html += renderGroupTableHtml(exceptionEntries);
    }

    if (routineEntries.length) {
      const showRoutine = !STATE.routineCollapsed || exceptionEntries.length === 0;
      const chev = showRoutine ? "▾" : "▸";
      html += '<div class="routine-section">' +
        '<div class="routine-header">' +
        '<button type="button" class="routine-toggle-btn" data-action="toggle-routine">' + chev + " Routine Rule Matches (" + esc(routineEntries.length) + ")</button>" +
        '<button type="button" class="btn btn-primary btn-xs" data-action="bulk-approve-routine">Bulk-Approve Routine Matches</button>' +
        "</div>";
      if (showRoutine) {
        html += renderGroupTableHtml(routineEntries);
      }
      html += "</div>";
    }

    box.innerHTML = html;
    renderEvidencePane();
  }

  function getSelectedGroup() {
    if (!STATE.visibleGroups.length) return null;
    return STATE.visibleGroups[STATE.selectedGroupIdx] || null;
  }

  function findTxnById(tid) {
    for (const g of STATE.visibleGroups) {
      for (const t of (g.transactions || [])) {
        if (Number(t.bank_txn_id) === Number(tid)) return t;
      }
    }
    return null;
  }

  function syncAccountPickerToSelected() {
    const g = getSelectedGroup();
    if (!g) return;
    const picker = $("active-account-picker");
    if (g.suggested_account_code) {
      picker.value = g.suggested_account_code;
    }
  }

  function currentReviewActor() {
    const el = $("review-actor-name");
    return (el && el.value.trim()) ? el.value.trim() : "cpa";
  }

  async function approveGroup(group) {
    if (!group || group.status === "posted") return;
    setInlineError("queue-action-error", "");
    const acct = $("active-account-picker").value || group.suggested_account_code;
    if (!acct) {
      setInlineError("queue-action-error", "Select a GL account in the account picker (press /) before approving.");
      $("active-account-picker").focus();
      return;
    }
    try {
      await api("/api/smb/review/approve", {
        slug: STATE.activeSlug,
        bank_txn_ids: group.bank_txn_ids,
        target_account_code: acct,
        actor: currentReviewActor(),
      });
      showBanner("Approved " + group.txn_count + " transaction(s) for " + group.norm_payee + " → " + acct, "ok");
      await loadReviewTab();
    } catch (err) {
      setInlineError("queue-action-error", err.message);
    }
  }

  function openRuleModal(group) {
    if (!group || group.status === "posted") return;
    STATE.pendingRuleGroup = group;
    $("rule-pattern").value = group.norm_payee || "";
    $("rule-account").value = $("active-account-picker").value || group.suggested_account_code || "";
    $("rule-scope").value = "client";
    $("rule-auto-approve").checked = false;
    setInlineError("rule-error", "");
    openModal("modal-rule");
  }

  async function markGroupDraw(group) {
    if (!group || group.status === "posted") return;
    setInlineError("queue-action-error", "");
    try {
      await api("/api/smb/review/owner-draw", {
        slug: STATE.activeSlug,
        bank_txn_ids: group.bank_txn_ids,
        actor: currentReviewActor(),
      });
      showBanner("Marked " + group.txn_count + " transaction(s) as Owner Draw / Personal (3200/3100).", "ok");
      await loadReviewTab();
    } catch (err) {
      setInlineError("queue-action-error", err.message);
    }
  }

  async function markTransferForTxns(txns) {
    setInlineError("queue-action-error", "");
    try {
      for (const t of txns) {
        if (t.status === "posted") continue;
        await api("/api/smb/review/transfer", {
          slug: STATE.activeSlug,
          bank_txn_id: t.bank_txn_id,
          paired_bank_txn_id: t.paired_bank_txn_id || null,
          actor: currentReviewActor(),
        });
      }
      showBanner("Marked transfer ready (" + txns.length + " line(s)).", "ok");
      await loadReviewTab();
    } catch (err) {
      setInlineError("queue-action-error", err.message);
    }
  }

  function openSplitModal(txn) {
    if (!txn || txn.status === "posted") return;
    STATE.pendingSplitTxn = txn;
    $("split-txn-summary").textContent =
      "Txn #" + txn.bank_txn_id + " · " + txn.txn_date + " · " + txn.raw_description + " · Target Signed Amount: " + fmtCents(txn.signed_cents);
    setInlineError("split-error", "");

    const container = $("split-rows");
    container.innerHTML = "";
    const existing = (txn.splits && txn.splits.length >= 2) ? txn.splits : [
      { account_code: txn.signed_cents > 0 ? "4010" : "6220", signed_cents: txn.signed_cents, memo: "" },
      { account_code: txn.signed_cents > 0 ? "6272" : "6180", signed_cents: 0, memo: "" },
    ];
    existing.forEach((s) => addSplitRow(s.account_code, (Number(s.signed_cents || 0) / 100).toFixed(2), s.memo || ""));
    updateSplitBalanceIndicator();
    openModal("modal-split");
  }

  function addSplitRow(acctCode = "", dollars = "", memo = "") {
    const row = document.createElement("div");
    row.className = "split-line-row";
    row.innerHTML =
      '<select class="split-acct">' + accountOptionsHtml(acctCode) + "</select>" +
      '<input type="text" class="split-amt" placeholder="Signed $" value="' + esc(dollars) + '" />' +
      '<input type="text" class="split-memo" placeholder="Memo" value="' + esc(memo) + '" />' +
      '<button type="button" class="btn btn-sec btn-xs" data-action="remove-split-row">×</button>';
    $("split-rows").appendChild(row);
  }

  function updateSplitBalanceIndicator() {
    const txn = STATE.pendingSplitTxn;
    if (!txn) return;
    const rows = Array.from(document.querySelectorAll("#split-rows .split-line-row"));
    let sum = 0;
    let valid = true;
    rows.forEach((r) => {
      try {
        const c = parseDollarsToCents(r.querySelector(".split-amt").value);
        if (c != null) sum += c;
      } catch (_e) {
        valid = false;
      }
    });
    const ind = $("split-balance-indicator");
    const diff = txn.signed_cents - sum;
    if (!valid) {
      ind.className = "badge-err";
      ind.textContent = "Invalid dollar input";
    } else if (diff === 0) {
      ind.className = "badge-ok";
      ind.textContent = "Balanced (" + fmtCents(sum) + ")";
    } else {
      ind.className = "badge-warn";
      ind.textContent = "Remaining to allocate: " + fmtCents(diff);
    }
  }

  function openAskModal(txnIds, label) {
    STATE.pendingAskTxnIds = txnIds;
    $("ask-modal-summary").textContent = "Flagging " + txnIds.length + " transaction(s) for " + label;
    $("ask-question-text").value = "";
    setInlineError("ask-error", "");
    openModal("modal-ask-client");
  }

  // ==================== TAB 3: RECONCILE ====================

  async function loadReconcileTab() {
    if (!STATE.activeSlug) return;
    try {
      const data = await api("/api/smb/reconciliations?slug=" + encodeURIComponent(STATE.activeSlug));
      const rows = data.reconciliations || [];
      if (!rows.length) {
        $("recon-history-table").innerHTML = '<p class="hint">No statements reconciled yet.</p>';
      } else {
        let html = "<table><thead><tr><th>Acct</th><th>Period</th><th class=\"num\">Closing</th><th class=\"num\">Variance</th><th>Status</th><th>Preparer / Reviewer</th><th>Head Hash</th></tr></thead><tbody>";
        rows.forEach((r) => {
          const signoffTxt = (r.prepared_by ? "Prep: " + r.prepared_by : "—") + (r.reviewed_by ? " · Rev: " + r.reviewed_by : "");
          html += "<tr><td><code>" + esc(r.account_code) + "</code></td><td>" + esc(r.period_start + " → " + r.period_end) + "</td>" +
            '<td class="num">' + esc(fmtCents(r.closing_cents)) + "</td>" +
            '<td class="num">' + esc(fmtCents(r.variance_cents)) + "</td>" +
            "<td>" + (r.status === "reconciled" ? '<span class="badge-ok">Reconciled</span>' : '<span class="badge-warn">Draft</span>') + "</td>" +
            "<td>" + esc(signoffTxt) + "</td>" +
            "<td><code>" + esc(String(r.head_hash || "").slice(0, 12)) + "</code></td></tr>";
        });
        html += "</tbody></table>";
        $("recon-history-table").innerHTML = html;
      }
    } catch (err) {
      showBanner("Failed to load reconciliations: " + err.message, "err");
    }
  }

  async function runReconcileAction(finalize) {
    if (!STATE.activeSlug) return;
    try {
      const baId = parseInt($("recon-account").value, 10);
      if (!baId) throw new Error("Select a bank/card account.");
      const openCents = parseDollarsToCents($("recon-opening").value);
      const closeCents = parseDollarsToCents($("recon-closing").value);
      if (openCents == null || closeCents == null) throw new Error("Enter opening and closing statement balances.");
      const batchVal = $("recon-batch").value;
      const reconActor = ($("recon-actor-name") ? $("recon-actor-name").value.trim() : "") || "cpa";
      const payload = {
        slug: STATE.activeSlug,
        bank_account_id: baId,
        period_start: $("recon-start").value,
        period_end: $("recon-end").value,
        opening_cents: openCents,
        closing_cents: closeCents,
        batch_id: batchVal ? parseInt(batchVal, 10) : null,
        reconciled_by: reconActor,
        prepared_by: reconActor,
        note: $("recon-note").value.trim(),
      };
      const endpoint = finalize ? "/api/smb/reconcile/finalize" : "/api/smb/reconcile/compute";
      const res = await api(endpoint, payload);
      STATE.lastReconCheck = res;
      const finBtn = $("btn-recon-finalize");
      if (finBtn) {
        finBtn.disabled = !res.can_reconcile;
        finBtn.title = res.can_reconcile
          ? "Finalize and lock this $0.00 reconciliation"
          : (res.blocking_reasons && res.blocking_reasons.length
              ? "Blocked: " + res.blocking_reasons.join("; ")
              : "Run Step 1 (Compute Tie-Out) first and resolve any variance or unposted rows to unlock Finalize");
      }

      let html = '<div class="banner ' + (res.can_reconcile ? "banner-ok" : "banner-warn") + '">' +
        (finalize ? "RECONCILIATION FINALIZED &amp; SIGNED OFF" : (res.can_reconcile ? "READY TO FINALIZE ($0.00 Variance · Audit Trail Verified)" : "BLOCKED — RESOLVE VARIANCE / UNPOSTED ROWS")) +
        "</div>" +
        "<table><tbody>" +
        "<tr><td>GL Opening</td><td class=\"num\">" + esc(fmtCents(res.gl_opening_cents)) + "</td></tr>" +
        "<tr><td>Statement Opening</td><td class=\"num\">" + esc(fmtCents(res.opening_cents)) + "</td></tr>" +
        "<tr><td>GL Closing</td><td class=\"num\">" + esc(fmtCents(res.gl_closing_cents)) + "</td></tr>" +
        "<tr><td>Statement Closing</td><td class=\"num\">" + esc(fmtCents(res.closing_cents)) + "</td></tr>" +
        "<tr><td><strong>Closing Variance</strong></td><td class=\"num\"><strong>" + esc(fmtCents(res.variance_cents)) + "</strong></td></tr>" +
        "<tr><td>Unposted Txns in Period</td><td class=\"num\">" + esc(res.unposted_txn_count) + "</td></tr>" +
        "</tbody></table>";
      if (res.blocking_reasons && res.blocking_reasons.length) {
        html += '<ul class="mt-10">' + res.blocking_reasons.map((r) => "<li>" + esc(r) + "</li>").join("") + "</ul>";
      }
      $("recon-result-box").innerHTML = html;
      if (finalize) {
        showBanner("Statement reconciled and locked with head hash " + String(res.head_hash || "").slice(0, 12), "ok");
        await loadReconcileTab();
      }
    } catch (err) {
      $("recon-result-box").innerHTML = '<div class="banner banner-err">' + esc(err.message) + "</div>";
    }
  }

  // ==================== TAB 4: WORKPAPERS & REPORTS ====================

  async function runActiveReport() {
    if (!STATE.activeSlug) return;
    const slug = encodeURIComponent(STATE.activeSlug);
    const ty = $("report-year").value || "2026";
    const sdate = $("report-start").value || (ty + "-01-01");
    const edate = $("report-end").value || (ty + "-12-31");
    const box = $("report-output-container");
    box.innerHTML = '<p class="hint">Computing exact integer-cent workpaper...</p>';

    try {
      if (STATE.activeReport === "schedule-c") {
        const d = await api("/api/smb/reports/lead-sheet?slug=" + slug + "&tax_year=" + encodeURIComponent(ty));
        if (!d.template || d.template === "schedule-c-cash") {
          renderScheduleC(d);
        } else {
          renderEntityLeadSheet(d);
        }
      } else if (STATE.activeReport === "pnl") {
        const d = await api("/api/smb/reports/pnl?slug=" + slug + "&start_date=" + encodeURIComponent(sdate) + "&end_date=" + encodeURIComponent(edate));
        renderPnL(d);
      } else if (STATE.activeReport === "balance-sheet") {
        const d = await api("/api/smb/reports/balance-sheet?slug=" + slug + "&as_of=" + encodeURIComponent(edate));
        renderBalanceSheet(d);
      } else if (STATE.activeReport === "cash-flow") {
        const d = await api("/api/smb/reports/cash-flow?slug=" + slug + "&start_date=" + encodeURIComponent(sdate) + "&end_date=" + encodeURIComponent(edate));
        renderCashFlowDirect(d);
      } else if (STATE.activeReport === "prior-audit") {
        renderPriorBookAuditPanel(slug, ty, sdate, edate);
      } else {
        const d = await api("/api/smb/reports/trial-balance?slug=" + slug + "&as_of=" + encodeURIComponent(edate));
        renderTrialBalance(d);
      }
    } catch (err) {
      box.innerHTML = '<div class="banner banner-err">' + esc(err.message) + "</div>";
    }
  }

  function renderEntityLeadSheet(d) {
    const bridge = d.book_to_tax_bridge || {};
    const rowsHtml = (d.lines || []).length
      ? d.lines.map((ln) =>
          "<tr><td><strong>Line " + esc(ln.form_line) + "</strong></td>" +
          "<td>" + esc(ln.part) + "</td>" +
          "<td>" + esc(ln.label) + "</td>" +
          '<td class="num">' + esc(ln.book_formatted) + "</td>" +
          '<td class="num">' + esc(ln.disallowed_formatted) + "</td>" +
          '<td class="num"><strong>' + esc(ln.tax_formatted) + "</strong></td>" +
          '<td class="num">' + esc(ln.entry_count) + "</td></tr>"
        ).join("")
      : '<tr><td colspan="7" class="hint">No posted activity for this tax year.</td></tr>';

    let propHtml = "";
    if (d.template === "schedule-e-rental" && (d.properties || []).length) {
      propHtml = '<h3 class="mt-14">Per-Property Schedule E Breakdown</h3>' +
        '<table class="data-table"><thead><tr><th>Property</th><th class="num">Rents (L3)</th><th class="num">Depreciation (L18)</th><th class="num">Total Expenses (L20)</th><th class="num">Net Rental (L21)</th></tr></thead><tbody>' +
        d.properties.map((p) =>
          "<tr><td><strong>" + esc(p.fund_code) + "</strong> — " + esc(p.property_name) + "</td>" +
          '<td class="num">' + esc(p.line_3_rents_received_formatted) + "</td>" +
          '<td class="num">' + esc(p.line_18_depreciation_formatted) + "</td>" +
          '<td class="num">' + esc(p.line_20_total_expenses_formatted) + "</td>" +
          '<td class="num"><strong>' + esc(p.line_21_net_rental_income_formatted) + "</strong></td></tr>"
        ).join("") + "</tbody></table>";
    }

    const eqMemo = d.shareholder_equity_memo || d.partner_capital_memo || d.owner_equity_memo || null;
    const eqHtml = eqMemo
      ? '<div class="banner banner-info mt-14"><strong>Equity / Capital Memo:</strong> ' + esc(eqMemo.note || "") + "</div>"
      : "";
    const advHtml = (d.advisories || []).length
      ? (d.advisories || []).map((a) => '<div class="banner banner-warn mt-10">' + esc(a) + "</div>").join("")
      : "";
    const corpTaxSub = d.template === "c-corp-1120" && d.estimated_corp_tax_21pct_formatted
      ? " · Est. 21% Tax (IRC § 11(b)): <strong>" + esc(d.estimated_corp_tax_21pct_formatted) + "</strong>"
      : "";
    const otherM1Label = d.template === "c-corp-1120" && bridge.federal_income_tax_m1_cents
      ? "Add-Back: Federal Income Tax M-1 Line 2 (" + esc(bridge.federal_income_tax_m1_formatted) + ") & Other M-1"
      : "Add-Back: Other Nondeductible / M-1 Adjustments";

    const badge = bridge.reconciles
      ? '<span class="badge badge-ok">M-1 BRIDGE RECONCILED</span>'
      : '<span class="badge badge-err">M-1 BRIDGE VARIANCE</span>';

    $("report-output-container").innerHTML =
      '<div class="card-head"><div><h2>' + esc(d.form || "Entity Tax Lead Sheet") + " (" + esc(d.tax_year) + ")</h2>" +
      '<p class="hint">' + esc(d.display_name) + " · Template: " + esc(d.template) + " · Net Tax Income: <strong>" + esc(d.tax_net_income_formatted) + "</strong>" + corpTaxSub + "</p></div><div>" + badge + "</div></div>" +
      '<table class="data-table"><thead><tr><th>Line</th><th>Part</th><th>Description</th><th class="num">Book</th><th class="num">Disallowed</th><th class="num">Tax Return</th><th class="num">Entries</th></tr></thead><tbody>' +
      rowsHtml +
      '<tr class="row-total"><td colspan="5">Reconciled Tax Net Income / (Loss)</td><td class="num">' + esc(d.tax_net_income_formatted) + "</td><td></td></tr></tbody></table>" +
      propHtml +
      '<h3 class="mt-14">Book-to-Tax M-1 Bridge</h3>' +
      '<table class="data-table"><tbody>' +
      '<tr><td>Book Net Income</td><td class="num">' + esc(bridge.book_net_income_formatted) + "</td></tr>" +
      '<tr><td>Add-Back: 50% Meals Disallowed (IRC § 274(n))</td><td class="num">' + esc(bridge.meals_50pct_disallowed_formatted) + "</td></tr>" +
      '<tr><td>Add-Back: Nondeductible Penalties (IRC § 162(f))</td><td class="num">' + esc(bridge.nondeductible_penalties_formatted) + "</td></tr>" +
      "<tr><td>" + otherM1Label + '</td><td class="num">' + esc(bridge.other_disallowed_formatted || "$0.00") + "</td></tr>" +
      '<tr><td>Total M-1 Adjustments</td><td class="num">' + esc(bridge.total_addbacks_formatted || "$0.00") + "</td></tr>" +
      '<tr class="row-total"><td>Reconciled Tax Net Income</td><td class="num">' + esc(d.tax_net_income_formatted) + "</td></tr>" +
      "</tbody></table>" + advHtml + eqHtml;
  }

  function renderPriorBookAuditPanel(slug, ty, sdate, edate) {
    const saved = STATE.priorAuditForm || { tbCsv: "", glCsv: "", priorTaxIncome: "", materiality: "500.00" };
    const box = $("report-output-container");
    box.innerHTML =
      '<div class="card-head"><div><h2>Audit Prior Bookkeeper — Trial Balance &amp; GL Forensic Tie-Out</h2>' +
      '<p class="hint">Compare a prior bookkeeper\'s QuickBooks / Xero / Excel Trial Balance CSV (or General Ledger CSV) against this workspace\'s $0.00-reconciled rebuild in exact integer cents.</p></div></div>' +
      '<div class="form-grid mt-10">' +
      '<div class="span-2">' +
      '<label for="pa-tb-file">1. Prior Trial Balance or Account Summary CSV (Account, Debit, Credit — or Account, Amount)</label>' +
      '<input id="pa-tb-file" type="file" accept=".csv,text/csv" />' +
      '<textarea id="pa-tb-csv" rows="5" class="mt-10" placeholder="Account,Debit,Credit&#10;1010 Operating Checking,14250.00,0.00&#10;4010 Gross Receipts,0.00,120000.00&#10;6197 Business Meals,4000.00,0.00">' + esc(saved.tbCsv) + "</textarea>" +
      "</div>" +
      '<div class="span-2">' +
      '<label for="pa-gl-file">2. Optional Prior General Ledger CSV (runs AU-C 240 unbalanced JE, duplicate &amp; Benford testing)</label>' +
      '<input id="pa-gl-file" type="file" accept=".csv,text/csv" />' +
      '<textarea id="pa-gl-csv" rows="3" class="mt-10" placeholder="Optional: Date,Entry ID,Account,Description,Debit,Credit">' + esc(saved.glCsv) + "</textarea>" +
      "</div>" +
      "<div>" +
      '<label for="pa-prior-tax">Prior Filed Return Net Business Income ($, optional)</label>' +
      '<input id="pa-prior-tax" type="text" placeholder="Leave blank to derive from prior books" value="' + esc(saved.priorTaxIncome) + '" />' +
      "</div>" +
      "<div>" +
      '<label for="pa-materiality">Amendment Materiality Floor ($)</label>' +
      '<input id="pa-materiality" type="text" value="' + esc(saved.materiality || "500.00") + '" />' +
      "</div>" +
      '<div class="span-2 btn-row">' +
      '<button type="button" class="btn btn-primary" id="btn-pa-execute">Run Deterministic Prior-Books Audit</button>' +
      '<button type="button" class="btn btn-sec hidden" id="btn-pa-download-md">Download Audit Workpaper (.md)</button>' +
      "</div>" +
      "</div>" +
      '<div id="pa-audit-results" class="mt-14"></div>';

    const bindCsvFile = (inputId, areaId) => {
      const inp = $(inputId);
      const area = $(areaId);
      if (!inp || !area) return;
      inp.addEventListener("change", () => {
        const f = inp.files && inp.files[0];
        if (!f) return;
        const reader = new FileReader();
        reader.onload = () => {
          area.value = String(reader.result || "");
        };
        reader.readAsText(f);
      });
    };
    bindCsvFile("pa-tb-file", "pa-tb-csv");
    bindCsvFile("pa-gl-file", "pa-gl-csv");

    const btnRun = $("btn-pa-execute");
    const btnDl = $("btn-pa-download-md");
    const resDiv = $("pa-audit-results");

    if (btnDl) {
      btnDl.addEventListener("click", async () => {
        const md = STATE.lastPriorAuditMd || "";
        if (!md) return;
        try {
          await saveBlobFile(
            new Blob([md], { type: "text/markdown;charset=utf-8" }),
            slug + "_prior_bookkeeper_audit_ty" + ty + ".md"
          );
        } catch (err) {
          showBanner("Save failed: " + err.message, "err");
        }
      });
    }

    if (btnRun && resDiv) {
      btnRun.addEventListener("click", async () => {
        const tbCsv = ($("pa-tb-csv") ? $("pa-tb-csv").value : "").trim();
        const glCsv = ($("pa-gl-csv") ? $("pa-gl-csv").value : "").trim();
        const priorTax = ($("pa-prior-tax") ? $("pa-prior-tax").value : "").trim();
        const matStr = ($("pa-materiality") ? $("pa-materiality").value : "500.00").trim() || "500.00";
        STATE.priorAuditForm = { tbCsv, glCsv, priorTaxIncome: priorTax, materiality: matStr };

        if (!tbCsv && !glCsv) {
          resDiv.innerHTML = '<div class="banner banner-err">Paste or choose a Prior Trial Balance CSV or General Ledger CSV first.</div>';
          return;
        }
        btnRun.disabled = true;
        resDiv.innerHTML = '<p class="hint">Auditing prior bookkeeper balances in exact integer cents...</p>';
        try {
          const payload = {
            slug: decodeURIComponent(slug),
            tax_year: Number(ty) || 2026,
            start_date: sdate,
            end_date: edate,
            materiality_threshold: matStr,
          };
          if (tbCsv) payload.prior_tb_csv = tbCsv;
          if (glCsv) payload.prior_gl_csv = glCsv;
          if (priorTax) payload.prior_reported_tax_income = priorTax;

          const r = await api("/api/smb/audit-prior-books", payload);
          STATE.lastPriorAuditMd = r.markdown || "";
          if (btnDl && STATE.lastPriorAuditMd) {
            btnDl.classList.remove("hidden");
          }
          renderPriorAuditResult(resDiv, r);
        } catch (err) {
          resDiv.innerHTML = '<div class="banner banner-err">' + esc(err.message) + "</div>";
        } finally {
          btnRun.disabled = false;
        }
      });
    }
  }

  function renderPriorAuditResult(container, r) {
    const s = r.summary || {};
    const a = r.amendment_assessment || {};
    const verdict = a.verdict || "UNKNOWN";
    const badgeCls =
      verdict === "CLEAN_TIE_OUT"
        ? "badge-ok"
        : verdict === "AMENDMENT_REVIEW_RECOMMENDED"
          ? "badge-err"
          : "badge-warn";
    const corpRow = a.estimated_c_corp_21pct_tax_delta_formatted
      ? "<tr><td>Estimated 21% C-Corp Tax Impact (IRC § 11(b))</td><td>—</td><td>—</td><td class=\"num\"><strong>" +
        esc(a.estimated_c_corp_21pct_tax_delta_formatted) +
        "</strong></td></tr>"
      : "";
    const findingsHtml = (r.findings || []).length
      ? "<ul class=\"mt-10\">" +
        r.findings
          .map(
            (f) =>
              "<li><strong>[" + esc((f.severity || "").toUpperCase()) + " · " + esc(f.code) + "]</strong> " + esc(f.summary) + "</li>"
          )
          .join("") +
        "</ul>"
      : '<div class="banner banner-ok mt-10">Zero discrepancies or forensic anomalies detected ($0.00 exact tie-out).</div>';

    const discRows = (r.discrepant_accounts || []).length
      ? r.discrepant_accounts
          .map(
            (x) =>
              "<tr><td><code>" +
              esc(x.account_code) +
              "</code></td><td>" +
              esc(x.account_name) +
              "</td><td>" +
              esc(x.acct_type) +
              '</td><td class="num">' +
              esc(x.prior_formatted) +
              '</td><td class="num">' +
              esc(x.rebuilt_formatted) +
              '</td><td class="num"><strong>' +
              esc(x.variance_formatted) +
              "</strong></td></tr>"
          )
          .join("")
      : '<tr><td colspan="6" class="hint">All matched accounts tied out to $0.00.</td></tr>';

    container.innerHTML =
      '<div class="card-head"><div><h3>Audit Verdict: ' +
      esc(verdict) +
      " (" +
      esc(a.amended_form || "") +
      ')</h3><p class="hint">' +
      esc(a.reason || "") +
      "</p></div><div><span class=\"badge " +
      badgeCls +
      '">' +
      esc(verdict) +
      "</span></div></div>" +
      '<table class="data-table mt-10"><thead><tr><th>Metric</th><th class="num">Prior Bookkeeper</th><th class="num">LocalCPA Rebuild</th><th class="num">Variance (Prior - Rebuilt)</th></tr></thead><tbody>' +
      "<tr><td>Gross Revenue / Receipts</td><td class=\"num\">" + esc(s.prior_revenue_formatted) + '</td><td class="num">' + esc(s.rebuilt_revenue_formatted) + '</td><td class="num"><strong>' + esc(s.revenue_variance_formatted) + "</strong></td></tr>" +
      "<tr><td>Total COGS &amp; Operating Expenses (Book)</td><td class=\"num\">" + esc(s.prior_expenses_book_formatted) + '</td><td class="num">' + esc(s.rebuilt_expenses_book_formatted) + '</td><td class="num"><strong>' + esc(s.expenses_book_variance_formatted) + "</strong></td></tr>" +
      '<tr class="row-total"><td>Book Net Income</td><td class="num">' + esc(s.prior_book_net_income_formatted) + '</td><td class="num">' + esc(s.rebuilt_book_net_income_formatted) + '</td><td class="num">' + esc(s.book_net_income_variance_formatted) + "</td></tr>" +
      '<tr class="row-total"><td>Tax-Return Net Income (' + esc(r.tax_form) + ')</td><td class="num">' + esc(s.prior_tax_income_formatted) + '</td><td class="num">' + esc(s.rebuilt_tax_net_income_formatted) + '</td><td class="num">' + esc(s.tax_income_variance_formatted) + "</td></tr>" +
      "<tr><td>Cash &amp; Credit-Card Recon Discrepancy (Abs)</td><td class=\"num\">—</td><td class=\"num\">$0.00</td><td class=\"num\"><strong>" + esc(s.cash_and_card_abs_variance_formatted) + "</strong></td></tr>" +
      "<tr><td>Prior Trial Balance Imbalance (Dr - Cr)</td><td class=\"num\">" + esc(s.prior_tb_imbalance_formatted) + '</td><td class="num">$0.00</td><td class="num"><strong>' + esc(s.prior_tb_imbalance_formatted) + "</strong></td></tr>" +
      corpRow +
      "</tbody></table>" +
      '<h3 class="mt-14">Diagnostic Findings</h3>' +
      findingsHtml +
      '<h3 class="mt-14">Account-Level Discrepancies</h3>' +
      '<table class="data-table"><thead><tr><th>Code</th><th>Account</th><th>Type</th><th class="num">Prior Books</th><th class="num">LocalCPA Rebuild</th><th class="num">Variance</th></tr></thead><tbody>' +
      discRows +
      "</tbody></table>";
  }

  function renderCashFlowDirect(d) {
    function secTable(title, items, netFmt) {
      const rows = (items || []).length
        ? items.map((r) =>
            "<tr><td>" + esc(r.account_code) + "</td><td>" + esc(r.account_name) + "</td>" +
            '<td class="num">' + esc(r.inflows_formatted) + "</td>" +
            '<td class="num">' + esc(r.outflows_formatted) + "</td>" +
            '<td class="num"><strong>' + esc(r.net_formatted) + "</strong></td></tr>"
          ).join("")
        : '<tr><td colspan="5" class="hint">No cash activity in period.</td></tr>';
      return '<h3 class="mt-14">' + esc(title) + "</h3>" +
        '<table class="data-table"><thead><tr><th>Code</th><th>Account</th><th class="num">Inflows</th><th class="num">Outflows</th><th class="num">Net Cash</th></tr></thead><tbody>' +
        rows +
        '<tr class="row-total"><td colspan="4">Net Cash from ' + esc(title) + '</td><td class="num">' + esc(netFmt) + "</td></tr></tbody></table>";
    }
    const badge = d.reconciles
      ? '<span class="badge badge-ok">TIED ($0.00 variance)</span>'
      : '<span class="badge badge-err">VARIANCE ' + esc(d.variance_formatted) + "</span>";
    $("report-output-container").innerHTML =
      '<div class="card-head"><div><h2>Statement of Cash Flows — Direct Method (' + esc(d.start_date) + " to " + esc(d.end_date) + ")</h2>" +
      '<p class="hint">' + esc(d.standard) + " · Fund: " + esc(d.fund_code) + "</p></div><div>" + badge + "</div></div>" +
      secTable("Operating Activities", d.operating_activities, d.net_cash_operating_formatted) +
      secTable("Investing Activities", d.investing_activities, d.net_cash_investing_formatted) +
      secTable("Financing Activities", d.financing_activities, d.net_cash_financing_formatted) +
      '<h3 class="mt-14">Cash Reconciliation (ASC 230)</h3>' +
      '<table class="data-table"><tbody>' +
      "<tr><td>Opening Cash (&lt; " + esc(d.start_date) + ')</td><td class="num">' + esc(d.opening_cash_formatted) + "</td></tr>" +
      '<tr><td>Net Change in Cash (Operating + Investing + Financing)</td><td class="num">' + esc(d.net_change_in_cash_formatted) + "</td></tr>" +
      '<tr class="row-total"><td>Ending Cash (&le; ' + esc(d.end_date) + ')</td><td class="num">' + esc(d.ending_cash_formatted) + "</td></tr>" +
      "</tbody></table>";
  }

  function renderScheduleC(d) {
    const bridge = d.book_to_tax_bridge || {};
    const eq = d.owner_equity_memo || {};

    function lineRows(lines) {
      return (lines || []).map((ln) =>
        '<tr class="clickable-row" data-drill-tax-line="' + esc(ln.tax_line) + '">' +
        "<td><code>" + esc(ln.form_line) + "</code></td>" +
        "<td>" + esc(ln.label) + "</td>" +
        '<td class="num">' + esc(ln.book_formatted) + "</td>" +
        '<td class="num">' + esc(ln.disallowed_formatted) + "</td>" +
        '<td class="num"><strong>' + esc(ln.tax_formatted) + "</strong></td></tr>"
      ).join("");
    }

    let html =
      '<div class="card-head"><div><h2>' + esc(d.form) + " — " + esc(d.display_name) + " (TY" + esc(d.tax_year) + ")</h2>" +
      '<p class="hint">Click any Schedule C line or Part V account to drill down into linked General Ledger entries and source bank statement rows.</p></div>' +
      '<span class="' + (bridge.reconciles ? "badge-ok" : "badge-err") + '">M-1 Bridge: ' + (bridge.reconciles ? "Reconciled" : "Discrepancy") + "</span></div>" +
      "<h3>Part I — Income</h3>" +
      "<table><thead><tr><th>Line</th><th>Description</th><th class=\"num\">Book</th><th class=\"num\">Adj</th><th class=\"num\">Tax Return</th></tr></thead><tbody>" +
      lineRows(d.part_i_income) +
      "<tr><th>Line 7</th><th>Gross Income</th><th class=\"num\"></th><th class=\"num\"></th><th class=\"num\">" + esc(d.line_7_gross_income_formatted) + "</th></tr>" +
      "</tbody></table>" +
      "<h3>Part III — Cost of Goods Sold</h3>" +
      "<table><thead><tr><th>Line</th><th>Description</th><th class=\"num\">Book</th><th class=\"num\">Adj</th><th class=\"num\">Tax Return</th></tr></thead><tbody>" +
      lineRows(d.part_iii_cogs) +
      "<tr><th>Line 4/42</th><th>Total COGS</th><th class=\"num\"></th><th class=\"num\"></th><th class=\"num\">" + esc(d.line_4_cogs_formatted) + "</th></tr>" +
      "</tbody></table>" +
      "<h3>Part II — Expenses (Lines 8–26)</h3>" +
      "<table><thead><tr><th>Line</th><th>Description</th><th class=\"num\">Book</th><th class=\"num\">Disallowed</th><th class=\"num\">Tax Deductible</th></tr></thead><tbody>" +
      lineRows(d.part_ii_expenses) +
      "</tbody></table>" +
      "<h3>Part V — Other Expenses (Line 27a Itemized)</h3>" +
      "<table><thead><tr><th>GL Code</th><th>Account</th><th class=\"num\">Book</th><th class=\"num\">Disallowed</th><th class=\"num\">Tax Deductible</th></tr></thead><tbody>" +
      ((d.part_v_other_expenses || []).map((a) =>
        '<tr class="clickable-row" data-drill-acct="' + esc(a.account_code) + '"><td><code>' + esc(a.account_code) + "</code></td><td>" + esc(a.account_name) + "</td>" +
        '<td class="num">' + esc(a.book_formatted) + '</td><td class="num">' + esc(a.disallowed_formatted) + '</td><td class="num"><strong>' + esc(a.tax_formatted) + "</strong></td></tr>"
      ).join("") || '<tr><td colspan="5" class="hint">No Part V activity.</td></tr>') +
      "<tr><th colspan=\"4\">Line 28 — Total Expenses</th><th class=\"num\">" + esc(d.line_28_total_expenses_formatted) + "</th></tr>" +
      "<tr><th colspan=\"4\">Line 31 — Net Profit (Tentative)</th><th class=\"num\">" + esc(d.line_31_tentative_profit_formatted) + "</th></tr>" +
      "</tbody></table>" +
      '<div class="grid-2 mt-16">' +
      '<div class="card"><h3>M-1 Book-to-Tax Bridge</h3><table><tbody>' +
      "<tr><td>Book Net Income</td><td class=\"num\">" + esc(bridge.book_net_income_formatted) + "</td></tr>" +
      "<tr><td>+ 50% Meals Disallowed (IRC § 274(n))</td><td class=\"num\">" + esc(bridge.meals_50pct_disallowed_formatted) + "</td></tr>" +
      "<tr><td>+ Nondeductible Penalties (IRC § 162(f))</td><td class=\"num\">" + esc(bridge.nondeductible_penalties_formatted) + "</td></tr>" +
      "<tr><td>+ Other Disallowed / Adjustments</td><td class=\"num\">" + esc(bridge.other_disallowed_formatted) + "</td></tr>" +
      "<tr><th>Schedule C Line 31 Net Profit</th><th class=\"num\">" + esc(bridge.line_31_tentative_profit_formatted) + "</th></tr>" +
      "</tbody></table></div>" +
      '<div class="card"><h3>Owner Equity Memo (Excluded from Schedule C)</h3><p class="hint">' + esc(eq.note) + "</p><table><tbody>" +
      "<tr><td>Owner Contributions (3100)</td><td class=\"num\">" + esc(eq.owner_contributions_formatted) + "</td></tr>" +
      "<tr><td>Owner Draws &amp; Personal (3200)</td><td class=\"num\">" + esc(eq.owner_draws_formatted) + "</td></tr>" +
      "<tr><td>Owner Est. Taxes Paid (3300)</td><td class=\"num\">" + esc(eq.owner_est_taxes_paid_formatted) + "</td></tr>" +
      "</tbody></table></div></div>";

    $("report-output-container").innerHTML = html;
  }

  function renderPnL(d) {
    function secRows(arr) {
      return (arr || []).map((a) =>
        '<tr class="clickable-row" data-drill-acct="' + esc(a.account_code) + '"><td><code>' + esc(a.account_code) + "</code></td><td>" + esc(a.account_name) + "</td>" +
        '<td class="num">' + esc(a.book_formatted) + '</td><td class="num">' + esc(a.disallowed_formatted) + '</td><td class="num">' + esc(a.tax_deductible_formatted) + "</td></tr>"
      ).join("");
    }
    $("report-output-container").innerHTML =
      "<h2>Profit &amp; Loss (Book vs. Tax) · " + esc(d.start_date) + " to " + esc(d.end_date) + "</h2>" +
      "<table><thead><tr><th>Code</th><th>Account</th><th class=\"num\">Book</th><th class=\"num\">Disallowed</th><th class=\"num\">Tax Deductible</th></tr></thead><tbody>" +
      '<tr><th colspan="5">Income</th></tr>' + secRows(d.income) +
      "<tr><th colspan=\"2\">Total Income</th><th class=\"num\">" + esc(d.total_income_formatted) + "</th><th></th><th class=\"num\">" + esc(d.tax_total_income_formatted) + "</th></tr>" +
      '<tr><th colspan="5">COGS</th></tr>' + secRows(d.cogs) +
      '<tr><th colspan="5">Operating Expenses</th></tr>' + secRows(d.operating_expenses) +
      '<tr><th colspan="5">Nondeductible Expenses</th></tr>' + secRows(d.nondeductible_expenses) +
      "<tr><th colspan=\"2\">Net Income / Tax Profit</th><th class=\"num\">" + esc(d.book_net_income_formatted) + "</th><th class=\"num\">" + esc(d.non_deductible_addback_formatted) + "</th><th class=\"num\">" + esc(d.tax_net_profit_formatted) + "</th></tr>" +
      "</tbody></table>";
  }

  function renderBalanceSheet(d) {
    function bsRows(arr) {
      return (arr || []).map((a) =>
        '<tr class="clickable-row" data-drill-acct="' + esc(a.account_code) + '"><td><code>' + esc(a.account_code) + "</code></td><td>" + esc(a.account_name) + '</td><td class="num">' + esc(a.balance_formatted) + "</td></tr>"
      ).join("");
    }
    $("report-output-container").innerHTML =
      '<div class="card-head"><h2>Balance Sheet (Virtual Close) · As of ' + esc(d.as_of) + '</h2><span class="' + (d.balanced ? "badge-ok" : "badge-err") + '">' + (d.balanced ? "BALANCED (A == L + E)" : "OUT OF BALANCE") + "</span></div>" +
      "<table><thead><tr><th>Code</th><th>Account</th><th class=\"num\">Balance</th></tr></thead><tbody>" +
      '<tr><th colspan="3">Assets</th></tr>' + bsRows(d.assets) +
      "<tr><th colspan=\"2\">Total Assets</th><th class=\"num\">" + esc(d.total_assets_formatted) + "</th></tr>" +
      '<tr><th colspan="3">Liabilities</th></tr>' + bsRows(d.liabilities) +
      "<tr><th colspan=\"2\">Total Liabilities</th><th class=\"num\">" + esc(d.total_liabilities_formatted) + "</th></tr>" +
      '<tr><th colspan="3">Equity &amp; Virtual Close</th></tr>' + bsRows(d.posted_equity) +
      "<tr><td>—</td><td>Prior Years Retained Earnings (&lt; " + esc(d.fiscal_year_start) + ')</td><td class="num">' + esc(d.prior_years_retained_earnings_formatted) + "</td></tr>" +
      "<tr><td>—</td><td>Current Year Net Income</td><td class=\"num\">" + esc(d.current_year_net_income_formatted) + "</td></tr>" +
      "<tr><th colspan=\"2\">Total Liabilities &amp; Equity</th><th class=\"num\">" + esc(d.total_liabilities_and_equity_formatted) + "</th></tr>" +
      "</tbody></table>";
  }

  function renderTrialBalance(tb) {
    let html = '<div class="card-head"><h2>Trial Balance</h2><span class="' + (tb.balanced ? "badge-ok" : "badge-err") + '">' + (tb.balanced ? "BALANCED" : "OUT OF BALANCE") + "</span></div>" +
      "<table><thead><tr><th>Code</th><th>Account</th><th class=\"num\">Debit</th><th class=\"num\">Credit</th></tr></thead><tbody>";
    (tb.accounts || []).forEach((a) => {
      html += '<tr class="clickable-row" data-drill-acct="' + esc(a.account_code) + '"><td><code>' + esc(a.account_code) + "</code></td><td>" + esc(a.account_name) + "</td>" +
        '<td class="num">' + (a.debit_balance ? esc("$" + Number(a.debit_balance).toLocaleString("en-US", { minimumFractionDigits: 2 })) : "") + "</td>" +
        '<td class="num">' + (a.credit_balance ? esc("$" + Number(a.credit_balance).toLocaleString("en-US", { minimumFractionDigits: 2 })) : "") + "</td></tr>";
    });
    html += "<tr><th colspan=\"2\">TOTAL</th><th class=\"num\">" + esc("$" + Number(tb.total_debit || 0).toLocaleString("en-US", { minimumFractionDigits: 2 })) +
      "</th><th class=\"num\">" + esc("$" + Number(tb.total_credit || 0).toLocaleString("en-US", { minimumFractionDigits: 2 })) + "</th></tr></tbody></table>";
    $("report-output-container").innerHTML = html;
  }

  async function openGlDrilldown(opts) {
    if (!STATE.activeSlug) return;
    const ty = $("report-year").value || "2026";
    let url = "/api/smb/reports/gl?slug=" + encodeURIComponent(STATE.activeSlug) +
      "&start_date=" + encodeURIComponent(ty + "-01-01") +
      "&end_date=" + encodeURIComponent(ty + "-12-31");
    if (opts.accountCode) url += "&account_code=" + encodeURIComponent(opts.accountCode);
    if (opts.taxLine) url += "&tax_line=" + encodeURIComponent(opts.taxLine);
    $("gl-modal-body").innerHTML = '<p class="hint">Loading General Ledger lines...</p>';
    openModal("modal-gl");
    try {
      const d = await api(url);
      let html = "<p class=\"hint\">Entries: " + esc(d.entry_count) + " · Lines: " + esc(d.line_count) + " · Net: <strong>" + esc(d.net_formatted) + "</strong></p>";
      if (!d.lines.length) {
        html += '<p class="hint">No posted GL lines found for this selection.</p>';
      } else {
        html += "<table><thead><tr><th>JE</th><th>Date</th><th>Account</th><th>Description / Source</th><th>Vendor</th><th class=\"num\">Debit</th><th class=\"num\">Credit</th></tr></thead><tbody>";
        d.lines.forEach((l) => {
          html += "<tr><td>#" + esc(l.entry_id) + "</td><td>" + esc(l.entry_date) + "</td><td><code>" + esc(l.account_code) + "</code></td>" +
            "<td>" + esc(l.description) + (l.raw_description ? '<div class="reason-sub">CSV: ' + esc(l.raw_description) + "</div>" : "") + "</td>" +
            "<td>" + esc(l.vendor_name || "—") + "</td>" +
            '<td class="num">' + (l.debit_cents ? esc(l.debit_formatted) : "") + "</td>" +
            '<td class="num">' + (l.credit_cents ? esc(l.credit_formatted) : "") + "</td></tr>";
        });
        html += "</tbody></table>";
      }
      $("gl-modal-body").innerHTML = html;
    } catch (err) {
      $("gl-modal-body").innerHTML = '<div class="banner banner-err">' + esc(err.message) + "</div>";
    }
  }

  // ==================== TAB 5: 1099s & TAX PLANNER ====================

  async function loadTaxTab() {
    if (!STATE.activeSlug) return;
    await Promise.all([load1099Worksheet(), loadVendors(), load1040Es()]);
  }

  async function load1099Worksheet() {
    if (!STATE.activeSlug) return;
    const ty = $("tax-1099-year").value || "2026";
    try {
      const d = await api("/api/smb/reports/1099-nec?slug=" + encodeURIComponent(STATE.activeSlug) + "&tax_year=" + encodeURIComponent(ty));
      const s = d.summary || {};
      let html = '<div class="banner banner-info">' + esc(d.notice) + " · Threshold: <strong>" + esc(d.threshold_formatted) + "</strong> (" + esc(d.authority) + ")</div>" +
        '<div class="status-bar mb-10">' +
        '<span class="badge-info">Requires 1099-NEC: ' + esc(s.requires_1099_nec_count || 0) + "</span>" +
        '<span class="badge-warn">W-9 Chase: ' + esc(s.w9_chase_count || 0) + "</span>" +
        '<span class="badge-muted">Unmapped Payees: ' + esc(s.unmapped_payees_count || 0) + "</span>" +
        '<span class="badge-ok">Reportable Rail: ' + esc(s.total_reportable_rail_formatted || "$0.00") + "</span>" +
        "</div>";

      if (d.w9_chase_list && d.w9_chase_list.length) {
        html += '<h3>W-9 Chase List</h3><div class="table-scroll-wrap"><table><thead><tr><th>Vendor</th><th>Priority</th><th>W-9</th><th class="num">Reportable</th></tr></thead><tbody>' +
          d.w9_chase_list.map((w) =>
            "<tr><td><strong>" + esc(w.vendor_name) + '</strong><div class="reason-sub">' + esc(w.reason) + "</div></td>" +
            '<td><span class="' + (w.priority === "HIGH" ? "badge-err" : "badge-warn") + '">' + esc(w.priority) + "</span></td>" +
            "<td>" + esc(w.w9_status) + '</td><td class="num">' + esc(w.reportable_rail_formatted) + "</td></tr>"
          ).join("") + "</tbody></table></div>";
      }

      if (d.vendors && d.vendors.length) {
        html += '<h3>Vendor 1099 Summary</h3><div class="table-scroll-wrap"><table><thead><tr><th>Vendor</th><th>Class</th><th>W-9</th><th class="num">Reportable</th><th class="num">Card/TPSO Excl</th><th>1099-NEC?</th></tr></thead><tbody>' +
          d.vendors.map((v) =>
            "<tr><td>" + esc(v.vendor_name) + "</td><td><code>" + esc(v.tax_classification) + "</code></td><td>" + esc(v.w9_status) + "</td>" +
            '<td class="num">' + esc(v.reportable_rail_formatted) + '</td><td class="num">' + esc(v.excluded_card_or_tpso_formatted) + "</td>" +
            "<td>" + (v.requires_1099_nec ? '<span class="badge-warn">YES</span>' : '<span class="badge-muted">No</span>') + "</td></tr>"
          ).join("") + "</tbody></table></div>";
      } else {
        html += '<p class="hint">No posted 1099-tracked vendor payments in TY' + esc(ty) + ".</p>";
      }

      if (d.unmapped_payees && d.unmapped_payees.length) {
        html += '<h3>Unmapped 1099-Tracked Payees</h3><div class="table-scroll-wrap"><table><thead><tr><th>Payee</th><th class="num">Reportable</th><th>Note</th></tr></thead><tbody>' +
          d.unmapped_payees.map((u) => "<tr><td>" + esc(u.payee) + '</td><td class="num">' + esc(u.reportable_rail_formatted) + "</td><td>" + esc(u.note) + "</td></tr>").join("") +
          "</tbody></table></div>";
      }
      $("tax-1099-output").innerHTML = html;
    } catch (err) {
      $("tax-1099-output").innerHTML = '<div class="banner banner-err">' + esc(err.message) + "</div>";
    }
  }

  async function loadVendors() {
    if (!STATE.activeSlug) return;
    try {
      const d = await api("/api/smb/vendors?slug=" + encodeURIComponent(STATE.activeSlug));
      const rows = d.vendors || [];
      if (!rows.length) {
        $("vendors-list").innerHTML = '<p class="hint">No vendors saved yet.</p>';
        return;
      }
      let html = "<table><thead><tr><th>Vendor</th><th>Class</th><th>W-9</th><th>TIN-4</th></tr></thead><tbody>";
      rows.forEach((v) => {
        html += "<tr><td><strong>" + esc(v.name) + "</strong></td><td><code>" + esc(v.tax_classification) + "</code></td><td>" + esc(v.w9_status) + "</td><td>" + esc(v.tin_last4 || "—") + "</td></tr>";
      });
      html += "</tbody></table>";
      $("vendors-list").innerHTML = html;
    } catch (err) {
      $("vendors-list").innerHTML = '<div class="banner banner-err">' + esc(err.message) + "</div>";
    }
  }

  async function load1040Es() {
    if (!STATE.activeSlug) return;
    const ty = $("tax-1099-year").value || "2026";
    const ann = ($("tp-ann").value || "1").trim();
    try {
      const d = await api("/api/smb/reports/1040-es?slug=" + encodeURIComponent(STATE.activeSlug) + "&tax_year=" + encodeURIComponent(ty) + "&annualization_factor=" + encodeURIComponent(ann));
      let html = "<table><tbody>" +
        "<tr><td>Projected Schedule C Profit</td><td class=\"num\">" + esc(d.projected_schedule_c_profit_formatted) + "</td></tr>" +
        "<tr><td>Self-Employment Tax (Schedule SE)</td><td class=\"num\">" + esc(d.se_tax_formatted) + "</td></tr>" +
        "<tr><td>QBI Deduction (§ 199A)</td><td class=\"num\">" + esc(d.qbi_deduction_formatted) + "</td></tr>" +
        "<tr><td>Ordinary Income Tax (1040)</td><td class=\"num\">" + esc(d.ordinary_income_tax_formatted) + "</td></tr>" +
        "<tr><th>Projected Total Federal Tax</th><th class=\"num\">" + esc(d.projected_total_federal_tax_formatted) + "</th></tr>" +
        "<tr><td>90% Current-Year Target</td><td class=\"num\">" + esc(d.current_year_90pct_target_formatted) + "</td></tr>" +
        "<tr><td>Prior-Year Safe Harbor (" + esc(d.prior_year_safe_harbor_pct) + ")</td><td class=\"num\">" + esc(d.prior_year_safe_harbor_formatted) + "</td></tr>" +
        "<tr><th>Required Annual Payment (" + esc(d.binding_safe_harbor) + ")</th><th class=\"num\">" + esc(d.required_annual_payment_formatted) + "</th></tr>" +
        "<tr><th>Quarterly Installment (÷ 4)</th><th class=\"num\">" + esc(d.quarterly_installment_formatted) + "</th></tr>" +
        "<tr><td>Remaining Due (after payments made)</td><td class=\"num\">" + esc(d.remaining_due_formatted) + "</td></tr>" +
        "</tbody></table>" +
        '<p class="hint mt-10">' + esc((d.scope_limitations || []).join(" ")) + "</p>";
      $("tax-1040es-output").innerHTML = html;
    } catch (err) {
      $("tax-1040es-output").innerHTML = '<div class="banner banner-err">' + esc(err.message) + "</div>";
    }
  }

  async function buildPacket() {
    if (!STATE.activeSlug) return;
    const ty = parseInt($("packet-year").value || "2026", 10);
    $("packet-status-box").innerHTML = '<p class="hint">Building deterministic CPA workpaper packet...</p>';
    try {
      const res = await api("/api/smb/packet", { slug: STATE.activeSlug, tax_year: ty });
      const b = res.blockers || {};
      $("btn-download-packet").classList.remove("hidden");
      $("packet-status-box").innerHTML =
        '<div class="banner banner-ok">Built ' + esc(res.file_count) + " files (" + esc(formatByteSize(res.byte_size)) + ") · Verification ID: <code>" + esc(String(res.packet_sha256).slice(0, 16)) + "</code></div>" +
        '<div class="status-bar">' +
        '<span class="badge-ok">Audit Trail: ' + (res.chain_valid ? "Verified" : "Invalid") + "</span>" +
        '<span class="badge-muted">Needs Review: ' + esc(b.needs_review_count || 0) + "</span>" +
        '<span class="badge-muted">Unreconciled: ' + esc(b.unreconciled_batches_count || 0) + "</span>" +
        '<span class="badge-muted">Missing W-9: ' + esc(b.missing_w9_1099_count || 0) + "</span>" +
        "</div>";
    } catch (err) {
      $("packet-status-box").innerHTML = '<div class="banner banner-err">' + esc(err.message) + "</div>";
    }
  }

  async function downloadPacket() {
    if (!STATE.activeSlug) return;
    const ty = $("packet-year").value || "2026";
    try {
      const resp = await fetch(
        "/api/smb/packet/download?slug=" + encodeURIComponent(STATE.activeSlug) + "&tax_year=" + encodeURIComponent(ty),
        { headers: { "X-LocalCPA-Token": SESSION_TOKEN } }
      );
      if (!resp.ok) {
        const errObj = await resp.json().catch(() => ({ error: "HTTP " + resp.status }));
        throw new Error(errObj.error || "Download failed");
      }
      const blob = await resp.blob();
      const saveRes = await saveBlobFile(blob, STATE.activeSlug + "_ty" + ty + "_cpa_packet.zip");
      const agBox = $("ag-packet-result");
      if (agBox && saveRes && saveRes.saved) {
        agBox.className = "mt-10 banner banner-ok";
        agBox.textContent = "Saved " + (saveRes.filename || "packet.zip") + (saveRes.path ? " to " + saveRes.path : "") + ".";
      }
    } catch (err) {
      showBanner("Packet download failed: " + err.message, "err");
      const agBox = $("ag-packet-result");
      if (agBox) {
        agBox.className = "mt-10 banner banner-err";
        agBox.textContent = "Packet download failed: " + err.message;
      }
    }
  }

  async function downloadWorkpapersXlsx(explicitTaxYear) {
    if (!STATE.activeSlug) return;
    const ty = String(
      explicitTaxYear ||
      ($("packet-year") && $("packet-year").value) ||
      ($("report-year") && $("report-year").value) ||
      "2026"
    );
    try {
      const resp = await fetch(
        "/api/smb/reports/workpapers.xlsx?slug=" + encodeURIComponent(STATE.activeSlug) + "&tax_year=" + encodeURIComponent(ty),
        { headers: { "X-LocalCPA-Token": SESSION_TOKEN } }
      );
      if (!resp.ok) {
        const errObj = await resp.json().catch(() => ({ error: "HTTP " + resp.status }));
        throw new Error(errObj.error || "Excel export failed");
      }
      const blob = await resp.blob();
      const saveRes = await saveBlobFile(blob, STATE.activeSlug + "_ty" + ty + "_workpapers.xlsx");
      const agBox = $("ag-packet-result");
      if (agBox && saveRes && saveRes.saved) {
        agBox.className = "mt-10 banner banner-ok";
        agBox.textContent = "Saved " + (saveRes.filename || "workpapers.xlsx") + (saveRes.path ? " to " + saveRes.path : "") + ".";
      }
    } catch (err) {
      showBanner("Excel workpaper download failed: " + err.message, "err");
      const agBox = $("ag-packet-result");
      if (agBox) {
        agBox.className = "mt-10 banner banner-err";
        agBox.textContent = "Excel workpaper download failed: " + err.message;
      }
    }
  }

  async function loadSampleClient() {
    const demoSlug = "apex-plumbing-demo";
    const btns = Array.from(document.querySelectorAll('[data-action="seed-demo"]'));
    btns.forEach((b) => { b.disabled = true; });
    showBanner("Loading 12-month sample client (Apex Plumbing & Drain LLC)...", "info");
    try {
      const existing = STATE.workspaces.find((w) => w.slug === demoSlug);
      if (existing) {
        await selectWorkspace(demoSlug);
        showBanner("Opened sample client 'Apex Plumbing & Drain LLC' (" + demoSlug + ").", "ok");
        return;
      }
      const res = await api("/api/smb/seed-demo", { slug: demoSlug, overwrite: false });
      await loadFirmOverview();
      await selectWorkspace(res.slug);
      const nr = (res.counts_by_status && res.counts_by_status.needs_review) || 0;
      const ask = (res.counts_by_status && res.counts_by_status.ask_client) || 0;
      showBanner(
        "Loaded the fake sample client '" + res.display_name + "': " +
        res.batches_imported + " statements tied out to $0.00, and " + nr + " items are waiting for your decision" +
        (ask > 0 ? " (" + ask + " flagged to ask the client)." : "."),
        "ok"
      );
    } catch (err) {
      if (String(err.message || "").toLowerCase().includes("already exists")) {
        await loadFirmOverview();
        await selectWorkspace(demoSlug);
        showBanner("Opened existing sample client 'Apex Plumbing & Drain LLC' (" + demoSlug + ").", "ok");
      } else {
        showBanner("Failed to load sample client: " + err.message, "err");
      }
    } finally {
      btns.forEach((b) => { b.disabled = false; });
    }
  }

  // ==================== TAB 6: ASK (READ-ONLY) ====================

  function friendlyModelLabel(rawModel) {
    const s = String(rawModel || "").trim();
    if (!s) return "LocalCPA Assistant";
    const low = s.toLowerCase();
    if (low.includes("localcpa") || low.startsWith("tier0") || low.startsWith("tier1") || low.startsWith("tier2") || low.startsWith("tier3") || low.includes("muse")) {
      if (low.includes("workstation") || low.includes("30b") || low.includes("35b") || low.includes("tier3") || low.includes("muse")) {
        return "LocalCPA Workstation";
      }
      if (low.includes("pro") || low.includes("18b") || low.includes("14b") || low.includes("tier2")) {
        return "LocalCPA Pro";
      }
      if (low.includes("compact") || low.includes("4b") || low.includes("tier0_5")) {
        return "LocalCPA Compact";
      }
      return "LocalCPA Assistant";
    }
    // Strip Hugging Face prefix, quantization suffixes, and .gguf extensions for third-party models
    let clean = s.replace(/^hf\.co\/[^/]+\//i, "").replace(/\.gguf$/i, "");
    clean = clean.split(":")[0].replace(/-(ud|q4|q5|q6|q8|iq4|mxfp4|gptq|seqgptq|intragptq|gguf).*$/i, "");
    if (clean.length > 26) clean = clean.slice(0, 24) + "…";
    return clean || "Offline Assistant";
  }

  function pickPreferredModel(models) {
    if (!models || !models.length) return "";
    const localCpaMatch = models.find((m) => {
      const low = String(m || "").toLowerCase();
      return low === "localcpa" || low === "localcpa-pro" || low.includes("localcpa");
    });
    if (localCpaMatch) return localCpaMatch;
    const preferredOrder = ["qwen3:8b", "qwen3:4b", "qwen3:14b", "qwen3", "llama3.1:8b", "llama3:8b"];
    for (const pref of preferredOrder) {
      const exact = models.find((m) => String(m).toLowerCase() === pref);
      if (exact) return exact;
    }
    const qwenMatch = models.find((m) => String(m).toLowerCase().startsWith("qwen3"));
    if (qwenMatch) return qwenMatch;
    return String(models[0]);
  }

  function renderOnboardingBar(mode) {
    const bar = $("llm-onboarding-bar");
    const txt = $("llm-onboarding-text");
    if (!bar || !txt) return;
    if (STATE.onboardingDismissed || mode === "ready") {
      bar.classList.add("hidden");
      return;
    }
    if (mode === "ollama_no_models") {
      txt.innerHTML =
        "<strong>A local AI server was detected, but no accounting model is installed yet.</strong> " +
        "Open <strong>Setup &amp; Connections</strong> for optional 1-click offline AI setup. " +
        "<em>Exact Math Mode (CSV tie-outs, guardrails, Schedule C, 1099-NEC, 1040-ES) works 100% right now without AI.</em>";
    } else {
      txt.innerHTML =
        "<strong>Optional offline AI is not turned on yet.</strong> " +
        "Open <strong>Setup &amp; Connections</strong> for optional offline AI setup. " +
        "<em>Exact Math Mode works immediately without AI.</em>";
    }
    bar.classList.remove("hidden");
  }

  const LLM_HEARTBEAT_INTERVAL_MS = 25000;
  const LLM_FOCUS_COOLDOWN_MS = 5000;
  let _llmProbeInFlight = null;
  let _lastLlmProbeAt = 0;
  let _llmHeartbeatTimer = null;

  function _setLlmFieldIfNotUserEdited(id, nextVal) {
    const el = $(id);
    if (!el || !nextVal) return;
    if (document.activeElement === el) return;
    if (el.dataset.userEdited === "1" && el.value.trim()) return;
    el.value = nextVal;
  }

  function renderSetupActiveConnectionCard() {
    const activeCard = $("setup-active-connection-card");
    const setupCard = $("setup-offline-ai-card");
    const toggleBtn = $("btn-setup-toggle-installer");
    if (!activeCard) return;

    const endpoints = Array.isArray(STATE.llmEndpoints) ? STATE.llmEndpoints : [];
    const activeEp = endpoints.find((e) => e.models && e.models.length) || null;
    const rawModel = ($("llm-model") && $("llm-model").value ? $("llm-model").value : "").trim()
      || (activeEp && activeEp.models && activeEp.models[0]) || "";
    const rawUrl = ($("llm-url") && $("llm-url").value ? $("llm-url").value : "").trim()
      || (activeEp && activeEp.base_url) || "";
    const isConnected = Boolean(STATE.llmReady && rawModel);

    if (!isConnected) {
      activeCard.classList.add("hidden");
      if (setupCard) setupCard.classList.remove("hidden");
      return;
    }

    const niceLabel = friendlyModelLabel(rawModel);
    if ($("setup-active-model-title")) $("setup-active-model-title").textContent = niceLabel;
    if ($("setup-active-model-id")) $("setup-active-model-id").textContent = rawModel;
    if ($("setup-active-endpoint")) {
      const epName = activeEp && activeEp.name ? activeEp.name + " · " : "";
      $("setup-active-endpoint").textContent = epName + (rawUrl || "http://127.0.0.1:18090/v1");
    }
    if ($("setup-active-features")) {
      const feats = ["Payee Suggestions", "Read-Only Ask", "Vision PDF/Receipt OCR"];
      if (STATE.voiceReady) feats.push("Offline Voice Notes");
      $("setup-active-features").textContent = feats.join(" · ");
    }
    const allEl = $("setup-active-all-endpoints");
    if (allEl) {
      const readyServers = endpoints.filter((e) => e.status === "online");
      if (readyServers.length > 1) {
        allEl.textContent = "Detected local servers: " + readyServers.map((e) =>
          e.name + " (" + ((e.models && e.models.length) ? e.models.length + " model" + (e.models.length === 1 ? "" : "s") : "0 models") + ")"
        ).join(" · ");
        allEl.classList.remove("hidden");
      } else {
        allEl.classList.add("hidden");
      }
    }

    activeCard.classList.remove("hidden");
    if (setupCard && !STATE.setupShowInstaller) {
      setupCard.classList.add("hidden");
    } else if (setupCard) {
      setupCard.classList.remove("hidden");
    }
    if (toggleBtn) {
      toggleBtn.textContent = STATE.setupShowInstaller ? "Hide Model Installer" : "Change / Install Model";
    }
  }

  function syncAiStatusIndicator() {
    const pill = $("pill-ai-status");
    const topbar = document.querySelector(".topbar");
    const isReady = Boolean(STATE.llmReady);
    const hasVoice = Boolean(STATE.voiceReady);
    const lifecycle = String(STATE.localAiLifecycle || "");
    const isAutoStarting = Boolean(
      typeof _lastLocalAiSnapshot !== "undefined" &&
      _lastLocalAiSnapshot &&
      _lastLocalAiSnapshot.auto_start_ready &&
      typeof _autoStartTriggered !== "undefined" &&
      _autoStartTriggered &&
      !isReady &&
      lifecycle !== "error" &&
      lifecycle !== "stopped"
    );
    const isStartingOrDownloading =
      lifecycle === "starting" || lifecycle === "downloading" || isAutoStarting;

    let mode = "off";
    let label = "Local AI: Off";
    let title = "Local AI is off — Exact Math Mode works 100% without AI. Click to turn on Private Offline AI or Voice Notes.";
    let pillClass = "pill pill-ai-status pill-ai-off pill-btn";

    if (isReady) {
      mode = "online";
      label = "Local AI: Online";
      pillClass = "pill pill-ok pill-btn pill-live pill-ai-status pill-ai-online";
      const nice = STATE.llmActiveModelLabel || "Local AI";
      const raw = STATE.llmActiveModel ? " (" + STATE.llmActiveModel + ")" : "";
      const voiceSuffix = hasVoice ? " · Offline Voice Notes also online." : "";
      title = nice + raw + " — Local AI online on this computer (zero uploads)." + voiceSuffix + " Click to manage Offline AI & Voice Notes.";
    } else if (isStartingOrDownloading) {
      mode = "connecting";
      if (lifecycle === "downloading") {
        const pct = Math.max(0, Math.min(100, Math.round(Number(STATE.localAiPercent || 0))));
        label = pct > 0 ? "Local AI: Installing " + pct + "%" : "Local AI: Installing…";
        title = "Downloading Private Offline AI (" + pct + "%) on this computer. Click to view progress.";
      } else {
        label = "Local AI: Starting…";
        title = "Starting Private Offline AI on this computer — live in a few seconds. Click to view status.";
      }
      pillClass = "pill pill-warn pill-btn pill-ai-status pill-ai-connecting";
    } else if (!STATE.llmCheckedOnce) {
      mode = "connecting";
      label = "Local AI: Checking…";
      title = "Checking for a local AI engine on this computer... Click to configure Offline AI & Voice Notes.";
      pillClass = "pill pill-warn pill-btn pill-ai-status pill-ai-connecting";
    } else if (hasVoice) {
      mode = "voice";
      label = "Local Voice: Online";
      pillClass = "pill pill-ok pill-btn pill-live pill-ai-status pill-ai-voice";
      title = "Offline Voice Notes online on this computer (chat LLM is off). Click to manage Offline AI & Voice Notes.";
    } else {
      mode = "off";
      label = "Local AI: Off";
      pillClass = "pill pill-ai-status pill-ai-off pill-btn";
      if (STATE.llmServerNoModels) {
        title = "Local AI server detected (" + (STATE.llmServerNames || "localhost") + ") with 0 models loaded. Click to finish 1-click Offline AI setup.";
      } else if (lifecycle === "error" && STATE.localAiErrorMsg) {
        title = "Local AI could not start (" + STATE.localAiErrorMsg + "). Click to retry or check Setup & Connections.";
      }
    }

    if (pill) {
      pill.className = pillClass;
      pill.textContent = label;
      pill.title = title;
      pill.setAttribute("data-ai-state", mode);
      pill.setAttribute("aria-label", label + " — open Offline AI settings");
    }
    if (topbar) {
      topbar.setAttribute("data-ai-state", mode);
    }
    renderSetupActiveConnectionCard();
  }

  function startLlmHeartbeat() {
    if (_llmHeartbeatTimer) return;
    _llmHeartbeatTimer = setInterval(() => {
      if (document.visibilityState !== "visible") return;
      if (Date.now() - _lastLlmProbeAt < LLM_HEARTBEAT_INTERVAL_MS - 2000) return;
      detectLlms({ background: true });
    }, LLM_HEARTBEAT_INTERVAL_MS);

    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible" && Date.now() - _lastLlmProbeAt >= LLM_FOCUS_COOLDOWN_MS) {
        detectLlms({ background: true });
      }
    });

    window.addEventListener("focus", () => {
      if (document.visibilityState === "visible" && Date.now() - _lastLlmProbeAt >= LLM_FOCUS_COOLDOWN_MS) {
        detectLlms({ background: true });
      }
    });
  }

  function applyLocalAiAvailability(ready) {
    const isReady = Boolean(ready);
    const hasVoice = Boolean(STATE.voiceReady);
    STATE.llmReady = isReady;
    const hint = $("ag-ask-offline-hint");
    if (hint) hint.classList.toggle("hidden", isReady);
    const agCallout = $("agent-ai-callout");
    if (agCallout) {
      agCallout.classList.add("hidden");
    }
    const emptyBadge = $("empty-ai-badge");
    const emptyBtn = $("empty-btn-open-ai");
    if (emptyBadge) {
      emptyBadge.className = "paper-pill " + ((isReady || hasVoice) ? "ok" : "info");
      emptyBadge.textContent = (isReady || hasVoice) ? "Ready" : "Optional";
    }
    if (emptyBtn) {
      const lbl = emptyBtn.querySelector(".empty-ai-btn-label");
      const nextText = (isReady || hasVoice) ? "Manage Offline AI" : "Private Offline AI";
      if (lbl) {
        lbl.textContent = nextText;
      } else {
        emptyBtn.textContent = nextText;
      }
    }
    syncAiStatusIndicator();
    const askInp = $("ag-ask-input");
    if (askInp) {
      askInp.disabled = !(isReady || hasVoice);
      askInp.placeholder = (!isReady && hasVoice)
        ? "Speak or upload a voice memo above to transcribe an editable draft..."
        : "Ask about profit, 1099s, or flagged transactions...";
    }
    ["ag-ask-send", "ag-btn-ai-classify", "ag-btn-brief-generate"].forEach((id) => {
      const el = $(id);
      if (el) el.disabled = !isReady;
    });
    if (STATE.queueData && typeof _syncDecisionHeaderCTAs === "function") {
      _syncDecisionHeaderCTAs();
    }
    const aiClassifyEl = $("ag-btn-ai-classify");
    if (aiClassifyEl) {
      aiClassifyEl.title = isReady
        ? "Suggest categories for unreviewed payees using Private Offline AI"
        : "Turn on Private Offline AI in Setup & Connections to use AI category suggestions";
    }
    document.querySelectorAll(".ag-chip").forEach((chip) => {
      chip.disabled = !isReady;
    });
    if (typeof renderClientWriteupBrief === "function") {
      renderClientWriteupBrief();
    }
  }

  async function detectLlms(opts) {
    const background = Boolean(opts && opts.background);
    if (_llmProbeInFlight) {
      if (background) return _llmProbeInFlight;
      try {
        await _llmProbeInFlight;
      } catch (_e) {
        /* ignore */
      }
    }
    const run = (async () => {
      _lastLlmProbeAt = Date.now();
      try {
        const res = await api("/api/llms");
        const endpoints = res.endpoints || [];
        STATE.llmEndpoints = endpoints;
        STATE.llmCheckedOnce = true;
        const el = $("llm-detected");

        // Collect all unique installed models across endpoints
        const allModels = [];
        const seen = new Set();
        endpoints.forEach((ep) => {
          (ep.models || []).forEach((m) => {
            const clean = String(m || "").trim();
            if (clean && !seen.has(clean)) {
              seen.add(clean);
              allModels.push(clean);
            }
          });
        });
        STATE.detectedModels = allModels;

        const datalist = $("detected-llm-models");
        if (datalist) {
          datalist.innerHTML = allModels.map((m) => '<option value="' + esc(m) + '"></option>').join("");
        }

        if (endpoints.length) {
          const epWithModels = endpoints.find((e) => e.models && e.models.length) || endpoints[0];
          const isLanEp = Boolean(epWithModels && (epWithModels.is_lan || epWithModels.allow_private_lan));
          _setLlmFieldIfNotUserEdited("llm-url", epWithModels.base_url);
          _setLlmFieldIfNotUserEdited("classify-llm-url", epWithModels.base_url);
          if ($("classify-allow-lan")) $("classify-allow-lan").checked = isLanEp;

          const bestModel = pickPreferredModel(epWithModels.models || allModels);
          if (bestModel) {
            _setLlmFieldIfNotUserEdited("llm-model", bestModel);
            _setLlmFieldIfNotUserEdited("classify-llm-model", bestModel);
            const niceLabel = friendlyModelLabel(bestModel);
            STATE.llmActiveModel = bestModel;
            STATE.llmActiveModelLabel = niceLabel;
            STATE.llmServerNoModels = false;
            STATE.llmServerNames = "";
            if (el) {
              el.innerHTML =
                '<span class="badge-ok">OFFLINE AI READY · ' + esc(niceLabel) + "</span> " +
                '<span class="hint">' + (isLanEp ? "Running privately on your Office LAN GPU server (zero cloud uploads)." : "Running privately on this computer (zero uploads).") + "</span>";
            }
            renderOnboardingBar("ready");
            applyLocalAiAvailability(true);
          } else {
            const names = endpoints.map((e) => e.name).join(", ");
            STATE.llmActiveModel = "";
            STATE.llmActiveModelLabel = "";
            STATE.llmServerNoModels = true;
            STATE.llmServerNames = names;
            if (el) {
              el.innerHTML =
                '<span class="badge-info">SERVER DETECTED (0 MODELS): ' + esc(names) + "</span> " +
                '<span class="hint">Click Setup &amp; Connections above to finish 1-click Offline AI setup.</span>';
            }
            renderOnboardingBar("ollama_no_models");
            applyLocalAiAvailability(false);
          }
        } else {
          STATE.llmActiveModel = "";
          STATE.llmActiveModelLabel = "";
          STATE.llmServerNoModels = false;
          STATE.llmServerNames = "";
          if (el) {
            el.textContent = "No local AI detected on this computer yet (Exact Math Mode works 100% without AI).";
          }
          renderOnboardingBar("offline");
          applyLocalAiAvailability(false);
        }
      } catch (_err) {
        STATE.llmCheckedOnce = true;
        STATE.llmActiveModel = "";
        STATE.llmActiveModelLabel = "";
        STATE.llmServerNoModels = false;
        applyLocalAiAvailability(false);
      }
    })();
    _llmProbeInFlight = run;
    try {
      return await run;
    } finally {
      if (_llmProbeInFlight === run) {
        _llmProbeInFlight = null;
      }
    }
  }

  // ==================== TAB 7: INSTITUTIONAL / ADVANCED ====================

  async function initCalcTab() {
    try {
      const data = await api("/api/calc/list");
      const sel = $("calc-op");
      sel.innerHTML = "";
      (data.tools || []).forEach((t) => {
        STATE.calcMeta[t.name] = t;
        const o = document.createElement("option");
        o.value = t.name;
        o.textContent = t.name;
        sel.appendChild(o);
      });
      sel.dispatchEvent(new Event("change"));
    } catch (err) {
      showBanner("Failed to load calculators: " + err.message, "err");
    }
  }

  async function ledgerInit(template) {
    try {
      const res = await api("/api/ledger/init", { template });
      $("ledger-status").innerHTML = '<span class="badge-ok">INITIALIZED: ' + esc(res.template) + " (" + esc(res.funds) + " funds, " + esc(res.accounts) + " accounts)</span>";
      await refreshAdvLedger();
    } catch (err) {
      $("ledger-status").innerHTML = '<span class="badge-err">' + esc(err.message) + "</span>";
    }
  }

  async function refreshAdvLedger() {
    try {
      const data = await api("/api/ledger/summary");
      if (data && data.initialized === false) {
        $("ledger-status").innerHTML =
          '<div class="banner banner-info">No manual / GASB ledger initialized yet. Choose a template above (GASB Municipal, Commercial GAAP, or Schedule C Cash) to create one.</div>';
        $("tb-container").innerHTML = "";
        return;
      }
      const c = data.chain;
      const tb = data.trial_balance;
      $("ledger-status").innerHTML =
        (c.valid
          ? '<span class="badge-ok">AUDIT TRAIL VERIFIED (' + esc(c.entries_verified) + " entries · " + esc(String(c.head_hash).slice(0, 14)) + ")</span>"
          : '<span class="badge-err">AUDIT TRAIL ERROR: ' + esc(c.error) + "</span>") +
        " " +
        (tb.balanced ? '<span class="badge-ok">TRIAL BALANCE TIED</span>' : '<span class="badge-err">OUT OF BALANCE</span>');

      let html = "<table><thead><tr><th>Code</th><th>Account</th><th class=\"num\">Debit</th><th class=\"num\">Credit</th></tr></thead><tbody>";
      (tb.accounts || []).forEach((a) => {
        html += "<tr><td>" + esc(a.account_code) + "</td><td>" + esc(a.account_name) + "</td>" +
          '<td class="num">' + (a.debit_balance ? "$" + Number(a.debit_balance).toLocaleString("en-US", { minimumFractionDigits: 2 }) : "") + "</td>" +
          '<td class="num">' + (a.credit_balance ? "$" + Number(a.credit_balance).toLocaleString("en-US", { minimumFractionDigits: 2 }) : "") + "</td></tr>";
      });
      html += "<tr><th colspan=\"2\">TOTAL</th><th class=\"num\">$" + Number(tb.total_debit || 0).toLocaleString("en-US", { minimumFractionDigits: 2 }) +
        "</th><th class=\"num\">$" + Number(tb.total_credit || 0).toLocaleString("en-US", { minimumFractionDigits: 2 }) + "</th></tr></tbody></table>";
      $("tb-container").innerHTML = html;
    } catch (err) {
      $("ledger-status").innerHTML = '<span class="badge-err">' + esc(err.message) + "</span>";
    }
  }

  async function exportAdvLedger(format) {
    try {
      const res = await api("/api/ledger/export?format=" + encodeURIComponent(format));
      const pre = $("ledger-export-out");
      pre.classList.remove("hidden");
      pre.textContent = res.content;
    } catch (err) {
      $("ledger-status").innerHTML = '<span class="badge-err">Export failed: ' + esc(err.message) + "</span>";
    }
  }

  async function loadRagStats() {
    try {
      const st = await api("/api/rag/stats");
      $("rag-stats").textContent = st.exists
        ? "Index ready: " + st.documents + " documents, " + st.chunks + " chunks (" + st.db + ")"
        : "No index built yet. Run: localcpa rag fetch-public --html-only";
    } catch (err) {
      $("rag-stats").textContent = "RAG stats error: " + err.message;
    }
  }

  // ==================== EVENT WIRING ====================

  function appendPdfVisionParams(params) {
    const llmUrl = ($("llm-url") && $("llm-url").value ? $("llm-url").value : "").trim();
    const llmModel = ($("llm-model") && $("llm-model").value ? $("llm-model").value : "").trim();
    if (llmUrl && llmModel) {
      params.set("vision_fallback", "1");
      params.set("vision_url", llmUrl);
      params.set("vision_model", llmModel);
    }
  }

  function classifyImportError(msg) {
    const low = String(msg || "").toLowerCase();
    if (
      low.includes("not a bank or credit-card") ||
      low.includes("not a transaction history export") ||
      low.includes("supporting workpaper")
    ) {
      return { kind: "doc", badge: "SUPPORTING DOC", cls: "batch-badge-muted" };
    }
    if (low.includes("is a credit card statement") || low.includes("identity mismatch")) {
      return { kind: "mismatch", badge: "WRONG ACCOUNT", cls: "batch-badge-warn" };
    }
    return { kind: "err", badge: "FAILED", cls: "batch-badge-err" };
  }

  let _chuteAudioCtx = null;

  function playChuteSound(kind) {
    if (STATE.preferences && STATE.preferences.upload_sound === false) return;
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      if (!_chuteAudioCtx) _chuteAudioCtx = new AC();
      if (_chuteAudioCtx.state === "suspended") {
        _chuteAudioCtx.resume().catch(() => {});
      }
      const now = _chuteAudioCtx.currentTime;
      function tone(freq, offset, dur, peak, type) {
        const osc = _chuteAudioCtx.createOscillator();
        const g = _chuteAudioCtx.createGain();
        osc.type = type || "sine";
        osc.frequency.setValueAtTime(freq, now + offset);
        g.gain.setValueAtTime(0.0001, now + offset);
        g.gain.exponentialRampToValueAtTime(peak, now + offset + 0.01);
        g.gain.exponentialRampToValueAtTime(0.0001, now + offset + dur);
        osc.connect(g);
        g.connect(_chuteAudioCtx.destination);
        osc.start(now + offset);
        osc.stop(now + offset + dur + 0.02);
      }
      if (kind === "ok") {
        tone(1046.5, 0, 0.15, 0.065, "sine");
        tone(1567.98, 0.02, 0.13, 0.028, "triangle");
      } else if (kind === "done") {
        tone(523.25, 0.0, 0.2, 0.06, "sine");
        tone(659.25, 0.075, 0.22, 0.06, "sine");
        tone(783.99, 0.15, 0.32, 0.075, "sine");
      } else if (kind === "skip") {
        tone(440.0, 0, 0.065, 0.022, "sine");
      } else if (kind === "err") {
        tone(311.13, 0, 0.13, 0.048, "triangle");
        tone(261.63, 0.08, 0.17, 0.044, "triangle");
      }
    } catch (_e) {
      // Ignore audio restrictions in headless/muted environments
    }
  }

  function batchStatusIconHtml(status) {
    if (status === "ok" || status === "filed") {
      return '<span class="batch-status-icon batch-icon-ok" aria-label="Loaded"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3.2 8.4l3.1 3.1 6.5-6.6"/></svg></span>';
    }
    if (status === "variance" || status === "mismatch") {
      return '<span class="batch-status-icon batch-icon-warn" aria-label="Needs review"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 4.2v4.5M8 11.6v.4"/></svg></span>';
    }
    if (status === "doc") {
      return '<span class="batch-status-icon batch-icon-skip" aria-label="Skipped"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4.5 8h7"/></svg></span>';
    }
    if (status === "err") {
      return '<span class="batch-status-icon batch-icon-err" aria-label="Failed"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4.5 4.5l7 7M11.5 4.5l-7 7"/></svg></span>';
    }
    if (status === "loading") {
      return '<span class="batch-status-icon batch-icon-loading" aria-label="Loading"></span>';
    }
    return '<span class="batch-status-icon batch-icon-pending" aria-label="Queued"></span>';
  }

  function renderBatchRowHtml(it) {
    const routedTag = it.routedLabel
      ? '<span class="batch-routed-tag">→ ' + esc(it.routedLabel) + "</span>"
      : "";
    const rowExtra = it.status === "loading"
      ? " batch-import-row-loading"
      : (it.status === "pending" ? " batch-import-row-pending" : "");
    return (
      '<div class="batch-import-row' + rowExtra + '">' +
        '<div class="batch-import-row-head">' +
          batchStatusIconHtml(it.status) +
          '<span class="batch-badge ' + esc(it.badgeCls) + '">' + esc(it.badge) + "</span>" +
          '<span class="batch-import-file">' + esc(it.filename) + "</span>" +
          routedTag +
        "</div>" +
        (it.detail ? '<div class="batch-import-detail">' + esc(it.detail) + "</div>" : "") +
      "</div>"
    );
  }

  function renderLiveBatchProgress(el, items, doneCount, opts) {
    const total = items.length;
    const loadedNow = items.filter((it) => it.status === "ok" || it.status === "variance").length;
    const filedNow = items.filter((it) => it.status === "filed").length;
    const skippedNow = items.filter((it) => it.status === "doc").length;
    const failedNow = items.filter((it) => it.status === "err" || it.status === "mismatch").length;
    el.className = (opts && opts.baseClass ? opts.baseClass + " " : "banner mt-10 ") + "banner-info";
    const summary =
      "Processing " + Math.min(doneCount + 1, total) + " of " + total + " files…" +
      " (" + loadedNow + " loaded" +
      (filedNow ? ", " + filedNow + " filed in Documents" : "") +
      (skippedNow ? ", " + skippedNow + " skipped" : "") +
      (failedNow ? ", " + failedNow + " failed" : "") + ")";
    el.innerHTML =
      '<div class="batch-import-head">' +
        '<div class="batch-import-summary">' + esc(summary) + "</div>" +
      "</div>" +
      '<progress class="batch-progress" value="' + esc(doneCount) + '" max="' + esc(total) + '"></progress>' +
      '<div class="batch-groups"><div class="batch-import-list">' +
        items.map(renderBatchRowHtml).join("") +
      "</div></div>";
    el.classList.remove("hidden");
  }

  function renderBatchImportSummary(el, items, opts) {
    const totalFiles = items.length;
    const imported = items.filter((it) => it.status === "ok" || it.status === "variance");
    const tied = items.filter((it) => it.status === "ok" && it.tied);
    const variances = items.filter((it) => it.status === "variance");
    const filedDocs = items.filter((it) => it.status === "filed");
    const supporting = items.filter((it) => it.status === "doc");
    const failed = items.filter((it) => it.status === "err" || it.status === "mismatch");
    const totalTxns = imported.reduce((acc, it) => acc + Number(it.rows || 0), 0);
    const totalDups = imported.reduce((acc, it) => acc + Number(it.dups || 0), 0);
    const totalPaired = imported.reduce((acc, it) => acc + Number(it.paired || 0), 0);

    let bannerKind = "banner-ok";
    if (failed.length && !imported.length && !filedDocs.length && !supporting.length) {
      bannerKind = "banner-err";
    } else if (failed.length || variances.length) {
      bannerKind = "banner-warn";
    } else if (!imported.length && !filedDocs.length && supporting.length) {
      bannerKind = "banner-info";
    }
    el.className = (opts && opts.baseClass ? opts.baseClass + " " : "banner mt-10 ") + bannerKind;

    const summaryParts = [];
    if (imported.length || !filedDocs.length) {
      summaryParts.push(
        imported.length + " Loaded (" + totalTxns + " txns" + (tied.length ? ", " + tied.length + " tied $0.00" : "") + ")"
      );
    }
    if (filedDocs.length) summaryParts.push(filedDocs.length + " Filed in Documents");
    if (totalDups) summaryParts.push(totalDups + " dups skipped");
    if (variances.length) summaryParts.push(variances.length + " with variance");
    if (supporting.length) summaryParts.push(supporting.length + " Skipped (not statements)");
    if (failed.length) summaryParts.push(failed.length + " Failed");
    if (totalPaired) summaryParts.push(totalPaired + " paired transfers");

    const groupsHtml = [];
    if (imported.length) {
      groupsHtml.push(
        '<div class="batch-group">' +
          '<div class="batch-group-title batch-group-title-ok">Loaded (' + imported.length + " of " + totalFiles + ")</div>" +
          '<div class="batch-import-list">' + imported.map(renderBatchRowHtml).join("") + "</div>" +
        "</div>"
      );
    }
    if (filedDocs.length) {
      groupsHtml.push(
        '<div class="batch-group">' +
          '<div class="batch-group-title batch-group-title-info">Filed in Documents (' + filedDocs.length + ")</div>" +
          '<div class="batch-import-list">' + filedDocs.map(renderBatchRowHtml).join("") + "</div>" +
        "</div>"
      );
    }
    if (supporting.length) {
      groupsHtml.push(
        '<div class="batch-group">' +
          '<div class="batch-group-title">Skipped — Not a Bank Statement (' + supporting.length + ")</div>" +
          '<div class="batch-import-list">' + supporting.map(renderBatchRowHtml).join("") + "</div>" +
        "</div>"
      );
    }
    if (failed.length) {
      groupsHtml.push(
        '<div class="batch-group">' +
          '<div class="batch-group-title batch-group-title-err">Could Not Load (' + failed.length + ")</div>" +
          '<div class="batch-import-list">' + failed.map(renderBatchRowHtml).join("") + "</div>" +
        "</div>"
      );
    }

    let nextStepHtml = "";
    if (totalTxns > 0) {
      let nextStepText = "";
      if (opts && opts.autoClassifyRunning) {
        nextStepText = "Local AI is sorting your payees now\u2026";
      } else if (STATE.llmReady) {
        nextStepText = "Next: click Suggest with Local AI below to sort your payees.";
      } else {
        nextStepText = "Next: review and approve the payee cards below, or turn on Private Offline AI in Setup & Connections.";
      }
      nextStepHtml = '<div class="batch-next-step">' + esc(nextStepText) + "</div>";
    }

    el.innerHTML =
      '<div class="batch-import-head">' +
        '<div class="batch-import-summary">' + esc(summaryParts.join(" · ")) + "</div>" +
        '<button type="button" class="btn-pop-sec batch-clear-btn" data-clear-import-result="1">Clear</button>' +
      "</div>" +
      nextStepHtml +
      '<div class="batch-groups">' + groupsHtml.join("") + "</div>";
    el.classList.remove("hidden");
  }

  // ==================== DOCUMENTS VAULT ====================

  function updateDocumentCountBadges(totalCount) {
    const num = Number(totalCount || 0);
    const agEl = $("ag-docs-count");
    if (agEl) agEl.textContent = String(num);
    const clEl = $("classic-docs-count");
    if (clEl) clEl.textContent = String(num);
  }

  async function downloadWorkspaceDocument(docId, filename) {
    if (!STATE.activeSlug || !docId) return;
    const url =
      "/api/smb/documents/file?slug=" +
      encodeURIComponent(STATE.activeSlug) +
      "&document_id=" +
      encodeURIComponent(docId);
    const resp = await fetch(url, {
      headers: { "X-LocalCPA-Token": SESSION_TOKEN },
    });
    if (!resp.ok) {
      throw new Error("Could not download document (" + resp.status + ")");
    }
    const blob = await resp.blob();
    await saveBlobFile(blob, filename || ("document_" + docId));
  }

  function docTieOutBadgeHtml(doc) {
    const st = String(doc.tie_out_status || "supporting");
    if (st === "tied") {
      return '<span class="batch-badge batch-badge-ok">' + esc(doc.tie_out_label || "$0.00 Tie-Out") + "</span>";
    }
    if (st === "variance") {
      return '<span class="batch-badge batch-badge-warn">' + esc(doc.tie_out_label || "Variance") + "</span>";
    }
    if (st === "preview") {
      return '<span class="batch-badge batch-badge-muted">' + esc(doc.tie_out_label || "Preview") + "</span>";
    }
    return '<span class="batch-badge batch-badge-info">' + esc(doc.tie_out_label || "Supporting Doc") + "</span>";
  }

  function renderDocumentsVaultBodyHtml(data) {
    const docs = (data && data.documents) || [];
    const avail = (data && data.available_tags) || [];
    const total = Number((data && data.total_count) || 0);
    const activeTag = String(STATE.docsTag || "");

    const pillHtml = [
      '<button type="button" class="doc-filter-pill' + (activeTag === "" ? " active" : "") + '" data-doc-filter-tag="">' +
        'All <span class="doc-filter-pill-count">(' + esc(total) + ")</span>" +
      "</button>",
    ];
    avail.forEach((t) => {
      const isAct = activeTag === t.tag;
      pillHtml.push(
        '<button type="button" class="doc-filter-pill' + (isAct ? " active" : "") + '" data-doc-filter-tag="' + esc(t.tag) + '">' +
          esc(t.label || t.tag) + ' <span class="doc-filter-pill-count">(' + esc(t.count) + ")</span>" +
        "</button>"
      );
    });

    let listHtml = "";
    if (!docs.length) {
      if (total === 0) {
        listHtml =
          '<div class="banner banner-info">No uploaded documents yet. Drop bank statements, credit card PDFs, CSVs, insurance policies, mortgage statements, or tax forms into Add Files Here — everything is indexed locally with 0600 permissions.</div>';
      } else {
        listHtml = '<div class="banner banner-info">No documents match your current search or tag filter.</div>';
      }
    } else {
      listHtml = docs.map((d) => {
        const upDate = String(d.uploaded_at || "").slice(0, 10);
        const sizeLabel = formatByteSize(d.byte_size || 0);
        const shaShort = String(d.sha256_prefix || String(d.sha256 || "").slice(0, 12));
        const acctLabel = d.linked_account && d.linked_account.label
          ? '<span class="doc-vault-acct">' + esc(d.linked_account.label) + "</span>"
          : "";
        const rowCntLabel = d.row_count != null
          ? "<span>" + esc(d.row_count) + (Number(d.row_count) === 1 ? " row" : " rows") + "</span>"
          : "";
        const tagsHtml = (d.tags || []).map((tg) => (
          '<span class="doc-tag-chip">' +
            "<span>" + esc(tg) + "</span>" +
            '<button type="button" class="doc-tag-remove" data-doc-remove-tag="' + esc(tg) + '" data-doc-id="' + esc(d.id) + '" aria-label="Remove tag ' + esc(tg) + '" title="Remove tag">×</button>' +
          "</span>"
        )).join("");

        return (
          '<div class="doc-vault-row" data-doc-row-id="' + esc(d.id) + '">' +
            '<div class="doc-vault-row-top">' +
              '<div class="doc-vault-title-wrap">' +
                '<div class="doc-vault-title">' + esc(d.display_title || d.filename) + "</div>" +
                '<div class="doc-vault-sub">' +
                  '<span class="doc-vault-rawfile">' + esc(d.filename) + "</span>" +
                  "<span>· " + esc(sizeLabel) + "</span>" +
                  (rowCntLabel ? "<span>·</span>" + rowCntLabel : "") +
                  (upDate ? "<span>· " + esc(upDate) + "</span>" : "") +
                  (shaShort ? "<span>· sha256:" + esc(shaShort) + "</span>" : "") +
                "</div>" +
              "</div>" +
              '<div class="doc-vault-badges">' +
                docTieOutBadgeHtml(d) +
                acctLabel +
                '<button type="button" class="btn-pop-sec doc-vault-dl-btn" data-doc-download="1" data-doc-id="' + esc(d.id) + '" data-doc-filename="' + esc(d.filename) + '">Download</button>' +
              "</div>" +
            "</div>" +
            '<div class="doc-vault-tags-row">' +
              tagsHtml +
              '<form class="doc-tag-form" data-doc-tag-form="' + esc(d.id) + '">' +
                '<input type="text" class="doc-tag-input" placeholder="+ tag" aria-label="Add tag" maxlength="40" />' +
                '<button type="submit" class="doc-tag-add-btn">Add</button>' +
              "</form>" +
            "</div>" +
          "</div>"
        );
      }).join("");
    }

    return (
      '<div class="doc-vault-pills" role="tablist" aria-label="Filter documents by tag">' + pillHtml.join("") + "</div>" +
      '<div class="doc-vault-list">' + listHtml + "</div>"
    );
  }

  function renderDocumentsVaultInto(containerEl, data) {
    if (!containerEl) return;
    const existingShell = containerEl.querySelector(".doc-vault-shell");
    if (!existingShell) {
      containerEl.innerHTML =
        '<div class="doc-vault-shell">' +
          '<div class="doc-vault-search-row">' +
            '<input type="search" class="doc-vault-search" data-doc-search="1" placeholder="Search files or tags..." aria-label="Search uploaded documents or tags" value="' + esc(STATE.docsQuery || "") + '" />' +
            '<button type="button" class="btn-pop-sec hidden" data-doc-clear-filters="1">Clear</button>' +
          "</div>" +
          '<div class="banner banner-err hidden" data-doc-error="1"></div>' +
          '<div class="doc-vault-body"></div>' +
        "</div>";
    }
    const searchInput = containerEl.querySelector('input[data-doc-search="1"]');
    if (searchInput && document.activeElement !== searchInput) {
      searchInput.value = STATE.docsQuery || "";
    }
    const clearBtn = containerEl.querySelector('button[data-doc-clear-filters="1"]');
    if (clearBtn) {
      clearBtn.classList.toggle("hidden", !(STATE.docsQuery || STATE.docsTag));
    }
    const bodyEl = containerEl.querySelector(".doc-vault-body");
    if (bodyEl) {
      bodyEl.innerHTML = renderDocumentsVaultBodyHtml(data);
    }
  }

  let _docSearchTimer = null;

  async function refreshDocumentsVault() {
    if (!STATE.activeSlug) return null;
    const qs = new URLSearchParams({ slug: STATE.activeSlug });
    if (STATE.docsQuery) qs.set("q", STATE.docsQuery);
    if (STATE.docsTag) qs.set("tag", STATE.docsTag);
    const data = await api("/api/smb/documents?" + qs.toString());
    STATE.docsData = data;
    updateDocumentCountBadges(data.total_count);
    const clBox = $("classic-documents-vault");
    if (clBox) {
      renderDocumentsVaultInto(clBox, data);
    }
    if (AGENT_REPORT === "documents") {
      const agCanvas = $("ag-report-canvas");
      if (agCanvas) {
        renderDocumentsVaultInto(agCanvas, data);
      }
    }
    return data;
  }

  function bindDocumentsVaultContainer(containerEl) {
    if (!containerEl || containerEl.dataset.docVaultBound === "1") return;
    containerEl.dataset.docVaultBound = "1";

    containerEl.addEventListener("input", (e) => {
      const searchInput = e.target.closest('input[data-doc-search="1"]');
      if (!searchInput) return;
      STATE.docsQuery = searchInput.value.trim();
      if (_docSearchTimer) clearTimeout(_docSearchTimer);
      _docSearchTimer = setTimeout(() => {
        refreshDocumentsVault().catch(() => {});
      }, 160);
    });

    containerEl.addEventListener("click", async (e) => {
      const errEl = containerEl.querySelector('[data-doc-error="1"]');
      const showDocErr = (msg) => {
        if (!errEl) return;
        if (msg) {
          errEl.textContent = msg;
          errEl.classList.remove("hidden");
        } else {
          errEl.textContent = "";
          errEl.classList.add("hidden");
        }
      };

      const clearBtn = e.target.closest('button[data-doc-clear-filters="1"]');
      if (clearBtn) {
        STATE.docsQuery = "";
        STATE.docsTag = "";
        const searchInput = containerEl.querySelector('input[data-doc-search="1"]');
        if (searchInput) searchInput.value = "";
        showDocErr("");
        await refreshDocumentsVault();
        return;
      }

      const pillBtn = e.target.closest("button[data-doc-filter-tag]");
      if (pillBtn) {
        STATE.docsTag = pillBtn.dataset.docFilterTag || "";
        showDocErr("");
        await refreshDocumentsVault();
        return;
      }

      const rmBtn = e.target.closest("button[data-doc-remove-tag]");
      if (rmBtn) {
        const docId = Number(rmBtn.dataset.docId);
        const tagToRemove = rmBtn.dataset.docRemoveTag || "";
        if (!docId || !tagToRemove || !STATE.activeSlug) return;
        showDocErr("");
        try {
          await api("/api/smb/documents/tags", {
            slug: STATE.activeSlug,
            document_id: docId,
            remove: [tagToRemove],
          });
          await refreshDocumentsVault();
        } catch (err) {
          showDocErr(err.message);
        }
        return;
      }

      const dlBtn = e.target.closest('button[data-doc-download="1"]');
      if (dlBtn) {
        if (dlBtn.disabled) return;
        const docId = Number(dlBtn.dataset.docId);
        const fname = dlBtn.dataset.docFilename || "";
        const origLabel = dlBtn.textContent;
        dlBtn.disabled = true;
        dlBtn.textContent = "Downloading\u2026";
        showDocErr("");
        try {
          await downloadWorkspaceDocument(docId, fname);
        } catch (err) {
          showDocErr(err.message);
        } finally {
          dlBtn.disabled = false;
          dlBtn.textContent = origLabel;
        }
      }
    });

    containerEl.addEventListener("submit", async (e) => {
      const tagForm = e.target.closest("form[data-doc-tag-form]");
      if (!tagForm) return;
      e.preventDefault();
      const errEl = containerEl.querySelector('[data-doc-error="1"]');
      const docId = Number(tagForm.dataset.docTagForm);
      const inp = tagForm.querySelector(".doc-tag-input");
      const rawVal = inp ? inp.value.trim() : "";
      if (!docId || !rawVal || !STATE.activeSlug) return;
      if (errEl) {
        errEl.textContent = "";
        errEl.classList.add("hidden");
      }
      try {
        await api("/api/smb/documents/tags", {
          slug: STATE.activeSlug,
          document_id: docId,
          add: [rawVal],
        });
        if (inp) inp.value = "";
        await refreshDocumentsVault();
      } catch (err) {
        if (errEl) {
          errEl.textContent = err.message;
          errEl.classList.remove("hidden");
        }
      }
    });
  }

  function bindEvents() {
    // Primary nav tabs
    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        hideBanner();
        switchTab(btn.dataset.tab);
      });
    });

    // Client switcher
    $("client-switcher").addEventListener("change", (e) => {
      selectWorkspace(e.target.value);
    });

    // Firm overview click row
    $("firm-clients-table").addEventListener("click", (e) => {
      const tr = e.target.closest("tr[data-select-slug]");
      if (tr) {
        selectWorkspace(tr.dataset.selectSlug);
      }
    });

    $("btn-refresh-firm").addEventListener("click", loadFirmOverview);

    // 1-Click Sample Client Demo loader (delegated across Firm Overview + empty states)
    document.addEventListener("click", (e) => {
      const demoBtn = e.target.closest('button[data-action="seed-demo"]');
      if (demoBtn) {
        loadSampleClient();
      }
    });

    // Dismissible Local AI onboarding helper bar
    $("btn-dismiss-onboarding").addEventListener("click", () => {
      STATE.onboardingDismissed = true;
      $("llm-onboarding-bar").classList.add("hidden");
    });

    // Prompt starter chips & Cmd/Ctrl+Enter on Tab 6 (Ask)
    $("tab-ask").addEventListener("click", async (e) => {
      const chip = e.target.closest("button.chip-btn[data-prompt]");
      if (!chip) return;
      const promptText = chip.dataset.prompt || "";
      const input = $("chat-input");
      input.value = promptText;
      if (!STATE.activeSlug) {
        await loadSampleClient();
      }
      const autoSend = $("chat-auto-send-chip") ? $("chat-auto-send-chip").checked : false;
      const sendBtn = $("chat-send");
      if (autoSend && sendBtn && !sendBtn.disabled) {
        sendBtn.click();
      } else {
        input.focus();
      }
    });
    $("chat-input").addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
        e.preventDefault();
        const sendBtn = $("chat-send");
        if (sendBtn && !sendBtn.disabled) sendBtn.click();
      }
    });

    function slugifyWorkspaceName(name, yearVal) {
      let base = String(name || "")
        .toLowerCase()
        .replace(/['’]/g, "")
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/^-+|-+$/g, "");
      if (!base) return "";
      const yr = String(yearVal || "").trim();
      if (/^\d{4}$/.test(yr) && !base.endsWith("-" + yr) && base !== yr) {
        base = base.slice(0, 42).replace(/-+$/g, "") + "-" + yr;
      } else {
        base = base.slice(0, 48).replace(/-+$/g, "");
      }
      return base;
    }

    function openNewClientModal() {
      setInlineError("nc-error", "");
      if (!($("nc-slug") && $("nc-slug").value.trim())) {
        STATE.ncSlugTouched = false;
      }
      openModal("modal-new-client");
      const nameInp = $("nc-name");
      if (nameInp) nameInp.focus();
    }

    const ncNameEl = $("nc-name");
    const ncYearEl = $("nc-year");
    const ncSlugEl = $("nc-slug");
    if (ncSlugEl) {
      ncSlugEl.addEventListener("input", () => {
        STATE.ncSlugTouched = ncSlugEl.value.trim().length > 0;
      });
    }
    function syncAutoClientSlug() {
      if (!ncSlugEl || STATE.ncSlugTouched) return;
      ncSlugEl.value = slugifyWorkspaceName(ncNameEl ? ncNameEl.value : "", ncYearEl ? ncYearEl.value : "");
    }
    if (ncNameEl) ncNameEl.addEventListener("input", syncAutoClientSlug);
    if (ncYearEl) ncYearEl.addEventListener("input", syncAutoClientSlug);

    // New client modal triggers
    ["btn-open-new-client", "btn-firm-new-client", "btn-review-new-client"].forEach((id) => {
      $(id).addEventListener("click", openNewClientModal);
    });

    // Close modals (button & dark backdrop click)
    document.querySelectorAll("[data-close-modal]").forEach((btn) => {
      btn.addEventListener("click", () => closeModal(btn.dataset.closeModal));
    });
    document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
      backdrop.addEventListener("click", (e) => {
        if (e.target === backdrop) {
          backdrop.classList.add("hidden");
          if (!anyModalOpen()) restoreModalFocus();
        }
      });
    });

    // Create new client workspace
    $("form-new-client").addEventListener("submit", async (e) => {
      e.preventDefault();
      setInlineError("nc-error", "");
      try {
        const displayName = $("nc-name").value.trim();
        const taxYear = parseInt($("nc-year").value, 10);
        let slugVal = $("nc-slug").value.trim();
        if (!slugVal) {
          slugVal = slugifyWorkspaceName(displayName, taxYear);
          $("nc-slug").value = slugVal;
        }
        const res = await api("/api/smb/workspaces", {
          slug: slugVal,
          display_name: displayName,
          template: $("nc-template") ? $("nc-template").value : "schedule-c-cash",
          tax_year: taxYear,
          filing_status: $("nc-status").value,
          industry: $("nc-industry").value.trim(),
          account_mix: $("nc-account-mix") ? $("nc-account-mix").value : "business_only",
          business_summary: $("nc-business-summary") ? $("nc-business-summary").value.trim() : "",
          ein_last4: $("nc-ein").value.trim(),
          seed_default_bank: true,
        });
        closeModal("modal-new-client");
        $("form-new-client").reset();
        $("nc-year").value = "2026";
        STATE.ncSlugTouched = false;
        await loadFirmOverview();
        await selectWorkspace(res.slug);
        showBanner("Created workspace '" + res.display_name + "'. Drop a bank CSV or PDF below to get started.", "ok");
      } catch (err) {
        setInlineError("nc-error", err.message);
      }
    });

    // Period lock form
    $("form-period-lock").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!STATE.activeSlug) return;
      try {
        const res = await api("/api/smb/period-lock", {
          slug: STATE.activeSlug,
          event_type: $("lock-type").value,
          lock_through_date: $("lock-through").value,
          reason: $("lock-reason").value.trim(),
        });
        showBanner("Recorded " + res.event_type + " through " + res.lock_through_date + ".", "ok");
        await selectWorkspace(STATE.activeSlug);
        await loadFirmOverview();
      } catch (err) {
        showBanner("Period lock failed: " + err.message, "err");
      }
    });

    // Add bank account form toggle & submit
    $("btn-toggle-add-acct").addEventListener("click", () => {
      $("form-add-bank-account").classList.toggle("hidden");
    });
    $("btn-cancel-add-acct").addEventListener("click", () => {
      $("form-add-bank-account").classList.add("hidden");
    });
    $("form-add-bank-account").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!STATE.activeSlug) return;
      try {
        const openingCents = parseDollarsToCents($("ba-opening").value || "0") || 0;
        await api("/api/smb/bank-accounts", {
          slug: STATE.activeSlug,
          account_code: $("ba-code").value.trim(),
          account_name: $("ba-name").value.trim() || null,
          institution: $("ba-inst").value.trim(),
          last4: $("ba-last4").value.trim(),
          kind: $("ba-kind").value,
          sign_convention: $("ba-sign").value,
          opening_balance_cents: openingCents,
          opening_date: $("ba-opening-date").value || null,
        });
        $("form-add-bank-account").classList.add("hidden");
        showBanner("Added bank/card account " + $("ba-code").value.trim() + ".", "ok");
        await selectWorkspace(STATE.activeSlug);
      } catch (err) {
        showBanner("Add account failed: " + err.message, "err");
      }
    });

    // CSV / PDF Dropzone & Multi-File Upload
    const dz = $("csv-dropzone");
    const fileInput = $("csv-file-input");
    function setCsvSelectedFiles(fileList) {
      const arr = Array.from(fileList || []).sort((a, b) =>
        (a.name || "").localeCompare(b.name || "", undefined, { numeric: true, sensitivity: "base" })
      );
      STATE.selectedCsvFiles = arr;
      STATE.selectedCsvFile = arr[0] || null;
      if (!arr.length) {
        $("csv-file-label").textContent = "Drop one or more statement CSVs or digital PDFs here or click to browse (max 25 MB each)";
      } else if (arr.length === 1) {
        $("csv-file-label").textContent = "Selected: " + arr[0].name + " (" + arr[0].size + " bytes)";
      } else {
        const preview = arr.slice(0, 3).map((f) => f.name).join(", ") + (arr.length > 3 ? " +" + (arr.length - 3) + " more" : "");
        $("csv-file-label").textContent = "Selected " + arr.length + " files: " + preview;
      }
    }
    dz.addEventListener("click", () => fileInput.click());
    dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("drag-over"); });
    dz.addEventListener("dragleave", () => dz.classList.remove("drag-over"));
    dz.addEventListener("drop", (e) => {
      e.preventDefault();
      dz.classList.remove("drag-over");
      if (e.dataTransfer.files && e.dataTransfer.files.length) {
        setCsvSelectedFiles(e.dataTransfer.files);
      }
    });
    fileInput.addEventListener("change", () => {
      if (fileInput.files && fileInput.files.length) {
        setCsvSelectedFiles(fileInput.files);
      }
    });

    $("form-import-csv").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!STATE.activeSlug) return;
      const banner = $("import-tieout-banner");
      banner.classList.add("hidden");
      try {
        const files = (STATE.selectedCsvFiles && STATE.selectedCsvFiles.length)
          ? STATE.selectedCsvFiles
          : (STATE.selectedCsvFile ? [STATE.selectedCsvFile] : []);
        if (!files.length) throw new Error("Choose or drop one or more CSV or digital PDF files first.");
        const baId = $("csv-bank-account").value;
        if (!baId) throw new Error("Select a bank/card account first.");
        const oRaw = $("csv-opening").value.trim();
        const cRaw = $("csv-closing").value.trim();
        const oCents = oRaw ? parseDollarsToCents(oRaw) : null;
        const cCents = cRaw ? parseDollarsToCents(cRaw) : null;
        if ((oCents == null) !== (cCents == null)) {
          throw new Error("Enter both Opening and Closing statement balances to verify the $0.00 tie-out, or leave both blank for a quick activity preview.");
        }
        if (files.length > 1 && (oCents != null || cCents != null)) {
          throw new Error("Leave Opening and Closing balances blank when importing multiple files at once (PDFs auto-detect their own balances).");
        }

        const batchItems = [];
        let lastRes = null;

        for (let idx = 0; idx < files.length; idx++) {
          const f = files[idx];
          const fileName = f.name || "statement.csv";
          const isPdf = fileName.toLowerCase().endsWith(".pdf") || f.type === "application/pdf";
          if (files.length > 1) {
            banner.className = "banner banner-info mt-10";
            banner.textContent = "Importing " + (idx + 1) + " of " + files.length + ": " + fileName + "...";
            banner.classList.remove("hidden");
          }
          const params = new URLSearchParams({
            slug: STATE.activeSlug,
            bank_account_id: baId,
            filename: fileName,
          });
          if (files.length === 1 && oCents != null) params.set("opening_cents", String(oCents));
          if (files.length === 1 && cCents != null) params.set("closing_cents", String(cCents));
          if (files.length === 1 && $("csv-start").value) params.set("period_start", $("csv-start").value);
          if (files.length === 1 && $("csv-end").value) params.set("period_end", $("csv-end").value);
          if (!isPdf && $("csv-preset") && $("csv-preset").value) {
            params.set("csv_preset", $("csv-preset").value);
          }
          if (isPdf) {
            appendPdfVisionParams(params);
          }
          params.set("save_supporting", "1");

          try {
            const endpoint = isPdf ? "/api/smb/import-pdf?" : "/api/smb/import-csv?";
            const resp = await fetch(endpoint + params.toString(), {
              method: "POST",
              headers: {
                "X-LocalCPA-Token": SESSION_TOKEN,
                "Content-Type": isPdf ? "application/pdf" : "text/csv",
              },
              body: f,
            });
            const res = await resp.json();
            if (!resp.ok) throw new Error(res.error || "HTTP " + resp.status);
            lastRes = res;
            if (res.filed_as_supporting) {
              const tagsSummary = (res.tags || []).length ? " · Tags: " + res.tags.join(", ") : "";
              batchItems.push({
                filename: fileName,
                status: "filed",
                tied: false,
                rows: 0,
                dups: 0,
                paired: 0,
                badge: "FILED",
                badgeCls: "batch-badge-info",
                detail: (res.message || "Filed in Documents") + tagsSummary,
              });
            } else {
              const hasBal = res.opening_balance_cents != null && res.closing_balance_cents != null;
              const tied = Boolean(res.reconciled_tie_out);
              const rowsCnt = Number(res.rows_inserted || 0);
              const dupsCnt = Number(res.cross_batch_duplicates_skipped || 0);
              const pairedCnt = res.transfer_pairing ? Number(res.transfer_pairing.paired_count || 0) : 0;
              const modeTag = res.extraction_mode === "vision_ocr" ? " · Local Vision AI" : "";
              batchItems.push({
                filename: fileName,
                status: (!tied && hasBal) ? "variance" : "ok",
                tied,
                rows: rowsCnt,
                dups: dupsCnt,
                paired: pairedCnt,
                badge: tied ? "TIED $0.00" : (hasBal ? ("VARIANCE " + fmtCents(res.variance_cents)) : "IMPORTED"),
                badgeCls: tied ? "batch-badge-ok" : (hasBal ? "batch-badge-warn" : "batch-badge-ok"),
                detail: rowsCnt + " txns" + (dupsCnt ? " (" + dupsCnt + " dups)" : "") + modeTag,
              });
            }
          } catch (fileErr) {
            if (files.length === 1) throw fileErr;
            const cls = classifyImportError(fileErr.message);
            batchItems.push({
              filename: fileName,
              status: cls.kind,
              tied: false,
              rows: 0,
              dups: 0,
              paired: 0,
              badge: cls.badge,
              badgeCls: cls.cls,
              detail: fileErr.message,
            });
          }
        }

        if (files.length === 1 && lastRes) {
          const res = lastRes;
          if (res.filed_as_supporting) {
            const tagsSummary = (res.tags || []).length ? " · Tags: " + res.tags.join(", ") : "";
            banner.className = "banner banner-ok mt-10";
            banner.textContent = (res.message || "Filed in Documents") + tagsSummary;
            banner.classList.remove("hidden");
          } else {
            const tied = Boolean(res.reconciled_tie_out);
            const hasBalances = res.opening_balance_cents != null && res.closing_balance_cents != null;
            const tieLabel = tied
              ? "$0.00 TIED"
              : (hasBalances ? "Variance " + fmtCents(res.variance_cents) : "Balances not entered yet (activity preview)");
            const pairedCnt = res.transfer_pairing ? Number(res.transfer_pairing.paired_count || 0) : 0;
            const skippedUnsettled = Number(res.skipped_non_posted_rows || 0);
            const fmtTag = res.detected_format ? " · Format: " + res.detected_format : "";
            banner.className = "banner " + ((tied || !hasBalances) ? "banner-ok" : "banner-warn") + " mt-10";
            banner.textContent =
              "Imported " + res.rows_inserted + " rows (skipped " + res.cross_batch_duplicates_skipped + " cross-batch dups" +
              (skippedUnsettled ? ", " + skippedUnsettled + " pending/failed/summary" : "") +
              ", " + res.within_batch_repeats + " repeat charges)" + fmtTag + " · Tie-Out: " +
              tieLabel +
              " · Continuity: " + formatContinuityStatus(res.continuity_status) +
              (pairedCnt ? " · Paired Transfers: " + pairedCnt : "");
            banner.classList.remove("hidden");
          }
        } else {
          renderBatchImportSummary(banner, batchItems, { baseClass: "banner mt-10" });
        }

        fileInput.value = "";
        setCsvSelectedFiles([]);
        await selectWorkspace(STATE.activeSlug);
        await loadReviewTab();
      } catch (err) {
        banner.className = "banner banner-err mt-10";
        banner.textContent = "Import failed: " + err.message;
        banner.classList.remove("hidden");
      }
    });

    // Receipt Drop & Exact-Cent Matching (v0.4.0) — multi-file support
    const rcptDrop = $("receipt-dropzone");
    const rcptInput = $("receipt-file-input");
    const rcptLabel = $("receipt-file-label");
    function setReceiptSelectedFiles(fileList) {
      const arr = Array.from(fileList || []).sort((a, b) =>
        (a.name || "").localeCompare(b.name || "", undefined, { numeric: true, sensitivity: "base" })
      );
      STATE.selectedReceiptFiles = arr;
      STATE.selectedReceiptFile = arr[0] || null;
      if (!rcptLabel) return;
      if (!arr.length) {
        rcptLabel.textContent = "Drop one or more receipts (PDF / PNG / JPG) here or click to browse (max 25 MB each)";
      } else if (arr.length === 1) {
        rcptLabel.textContent = "Selected: " + arr[0].name;
      } else {
        const preview = arr.slice(0, 3).map((f) => f.name).join(", ") + (arr.length > 3 ? " +" + (arr.length - 3) + " more" : "");
        rcptLabel.textContent = "Selected " + arr.length + " receipts: " + preview;
      }
    }
    if (rcptDrop && rcptInput) {
      rcptDrop.addEventListener("click", () => rcptInput.click());
      rcptDrop.addEventListener("dragover", (e) => { e.preventDefault(); rcptDrop.classList.add("drag-over"); });
      rcptDrop.addEventListener("dragleave", () => rcptDrop.classList.remove("drag-over"));
      rcptDrop.addEventListener("drop", (e) => {
        e.preventDefault();
        rcptDrop.classList.remove("drag-over");
        if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
          setReceiptSelectedFiles(e.dataTransfer.files);
        }
      });
      rcptInput.addEventListener("change", () => {
        if (rcptInput.files && rcptInput.files.length) {
          setReceiptSelectedFiles(rcptInput.files);
        }
      });
    }

    async function loadReceiptsAndMatches() {
      if (!STATE.activeSlug) return;
      const box = $("receipt-matches-container");
      if (!box) return;
      try {
        const matchRes = await api("/api/smb/receipts/match?slug=" + encodeURIComponent(STATE.activeSlug) + "&window_days=7");
        const listRes = await api("/api/smb/receipts?slug=" + encodeURIComponent(STATE.activeSlug));
        const receipts = listRes.receipts || [];
        const matchesById = {};
        (matchRes.matches || []).forEach((m) => { matchesById[m.receipt_id] = m.candidates || []; });
        if (!receipts.length) {
          box.innerHTML = '<p class="hint">No receipts uploaded yet for this workspace.</p>';
          return;
        }
        let html = '<table class="data-table"><thead><tr><th>Receipt</th><th>Amount</th><th>Date</th><th>Status / Exact-Cent Matches (±7d)</th></tr></thead><tbody>';
        receipts.forEach((r) => {
          const amtTxt = r.amount_cents != null ? fmtCents(r.amount_cents) : "—";
          let statusHtml = "";
          if (r.bank_txn_id != null || r.entry_id != null) {
            statusHtml = '<span class="badge badge-ok">Attached</span>' +
              (r.bank_txn_id != null ? " Txn #" + esc(r.bank_txn_id) : "") +
              (r.entry_id != null ? " · JE #" + esc(r.entry_id) : "");
          } else {
            const cands = matchesById[r.receipt_id] || [];
            if (!cands.length) {
              statusHtml = '<span class="hint">Unmatched (no exact-cent ±7d candidate)</span>';
            } else {
              statusHtml = cands.slice(0, 3).map((c) =>
                '<div class="mt-4">' +
                  '<button type="button" class="btn btn-sec btn-xs" data-action="attach-receipt" data-receipt-id="' + esc(r.receipt_id) + '" data-txn-id="' + esc(c.bank_txn_id) + '">Attach</button> ' +
                  '<span>' + esc(c.txn_date) + ' · ' + esc(c.raw_description) + ' (' + fmtCents(c.signed_cents) + (c.days_apart != null ? ', ±' + c.days_apart + 'd' : '') + ')</span>' +
                '</div>'
              ).join("");
            }
          }
          const isImage = r.mime_type === "image/png" || r.mime_type === "image/jpeg";
          const ocrBtn = isImage
            ? ' <button type="button" class="btn btn-sec btn-xs" data-action="ocr-receipt" data-receipt-id="' + esc(r.receipt_id) + '">Read Receipt (Offline)</button>'
            : "";
          html += '<tr><td>' + esc(r.filename) + ocrBtn + '</td><td class="num">' + amtTxt + '</td><td>' + esc(r.receipt_date || "—") + '</td><td>' + statusHtml + '</td></tr>';
        });
        html += "</tbody></table>";
        box.innerHTML = html;
      } catch (err) {
        box.innerHTML = '<p class="hint">Could not load receipts: ' + esc(err.message) + "</p>";
      }
    }

    if ($("btn-refresh-receipts")) {
      $("btn-refresh-receipts").addEventListener("click", loadReceiptsAndMatches);
    }

    if ($("receipt-matches-container")) {
      $("receipt-matches-container").addEventListener("click", async (e) => {
        const ocrBtn = e.target.closest('button[data-action="ocr-receipt"]');
        if (ocrBtn && STATE.activeSlug) {
          const banner = $("receipt-status-banner");
          if (banner) {
            banner.className = "banner banner-info mt-10";
            banner.textContent = "Reading receipt #" + ocrBtn.dataset.receiptId + " privately on this computer...";
            banner.classList.remove("hidden");
          }
          try {
            const res = await api("/api/smb/receipts/ocr", {
              slug: STATE.activeSlug,
              receipt_id: parseInt(ocrBtn.dataset.receiptId, 10),
            });
            const ext = res.extracted || {};
            if (banner) {
              banner.className = "banner banner-ok mt-10";
              banner.textContent = "OCR (" + res.model + ") extracted: " + (ext.vendor_name || "Unknown vendor") + " · $" + (ext.total_amount || "—") + " · " + (ext.receipt_date || "no date") + ". Review matches below.";
              banner.classList.remove("hidden");
            }
            await loadReceiptsAndMatches();
          } catch (err) {
            if (banner) {
              banner.className = "banner banner-err mt-10";
              banner.textContent = "Local Vision OCR unavailable: " + err.message;
              banner.classList.remove("hidden");
            }
          }
          return;
        }
        const btn = e.target.closest('button[data-action="attach-receipt"]');
        if (!btn || !STATE.activeSlug) return;
        const banner = $("receipt-status-banner");
        try {
          await api("/api/smb/receipts/attach", {
            slug: STATE.activeSlug,
            receipt_id: parseInt(btn.dataset.receiptId, 10),
            bank_txn_id: parseInt(btn.dataset.txnId, 10),
          });
          if (banner) {
            banner.className = "banner banner-ok mt-10";
            banner.textContent = "Receipt #" + btn.dataset.receiptId + " attached to bank_txn #" + btn.dataset.txnId + ".";
            banner.classList.remove("hidden");
          }
          await loadReceiptsAndMatches();
        } catch (err) {
          if (banner) {
            banner.className = "banner banner-err mt-10";
            banner.textContent = "Attach failed: " + err.message;
            banner.classList.remove("hidden");
          }
        }
      });
    }

    if ($("form-upload-receipt")) {
      $("form-upload-receipt").addEventListener("submit", async (e) => {
        e.preventDefault();
        if (!STATE.activeSlug) return;
        const banner = $("receipt-status-banner");
        if (banner) banner.classList.add("hidden");
        try {
          const files = (STATE.selectedReceiptFiles && STATE.selectedReceiptFiles.length)
            ? STATE.selectedReceiptFiles
            : (STATE.selectedReceiptFile ? [STATE.selectedReceiptFile] : []);
          if (!files.length) throw new Error("Choose or drop one or more receipt files (PDF/PNG/JPG) first.");

          const amtCents = files.length === 1 ? parseDollarsToCents($("receipt-amount").value) : null;
          const rDate = files.length === 1 ? $("receipt-date").value : "";
          const rVendor = files.length === 1 ? $("receipt-vendor").value.trim() : "";
          const rTxnId = files.length === 1 ? $("receipt-txn-id").value.trim() : "";

          let uploaded = 0;
          let lastRes = null;
          let lastName = "";
          const failures = [];

          for (let idx = 0; idx < files.length; idx++) {
            const rf = files[idx];
            const fname = rf.name || "receipt.pdf";
            if (banner && files.length > 1) {
              banner.className = "banner banner-info mt-10";
              banner.textContent = "Uploading receipt " + (idx + 1) + " of " + files.length + ": " + fname + "...";
              banner.classList.remove("hidden");
            }
            const params = new URLSearchParams({ slug: STATE.activeSlug, filename: fname });
            if (amtCents != null) params.set("amount_cents", String(amtCents));
            if (rDate) params.set("receipt_date", rDate);
            if (rVendor) params.set("vendor_hint", rVendor);
            if (rTxnId) params.set("bank_txn_id", rTxnId);

            try {
              const ctype = rf.type || "application/octet-stream";
              const resp = await fetch("/api/smb/receipts/upload?" + params.toString(), {
                method: "POST",
                headers: {
                  "X-LocalCPA-Token": SESSION_TOKEN,
                  "Content-Type": ctype,
                },
                body: rf,
              });
              const res = await resp.json();
              if (!resp.ok) throw new Error(res.error || "HTTP " + resp.status);
              uploaded++;
              lastRes = res;
              lastName = fname;
            } catch (fileErr) {
              if (files.length === 1) throw fileErr;
              failures.push(fname + ": " + fileErr.message);
            }
          }
          if (banner) {
            if (files.length === 1 && lastRes) {
              banner.className = "banner banner-ok mt-10";
              banner.textContent = "Uploaded receipt #" + lastRes.receipt_id + " (" + lastName + ")." +
                (lastRes.bank_txn_id != null ? " Attached to Txn #" + lastRes.bank_txn_id + "." : " Showing exact-cent ±7d match suggestions below.");
            } else {
              banner.className = "banner " + (failures.length ? (uploaded ? "banner-warn" : "banner-err") : "banner-ok") + " mt-10";
              banner.textContent = "Uploaded " + uploaded + "/" + files.length + " receipts." +
                (failures.length ? " Failed (" + failures.length + "): " + failures.join(" | ") : " Showing exact-cent ±7d match suggestions below.");
            }
            banner.classList.remove("hidden");
          }
          if (rcptInput) rcptInput.value = "";
          setReceiptSelectedFiles([]);
          await loadReceiptsAndMatches();
          await refreshDocumentsVault();
        } catch (err) {
          if (banner) {
            banner.className = "banner banner-err mt-10";
            banner.textContent = "Receipt upload failed: " + err.message;
            banner.classList.remove("hidden");
          }
        }
      });
    }

    // Review queue filters & actions
    $("queue-status-filter").addEventListener("change", loadReviewTab);
    $("queue-acct-filter").addEventListener("change", loadReviewTab);
    $("queue-search").addEventListener("input", renderReviewQueue);

    $("review-queue-container").addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-action]");
      if (btn) {
        const act = btn.dataset.action;
        if (act === "toggle-routine") {
          STATE.routineCollapsed = !STATE.routineCollapsed;
          renderReviewQueue();
          return;
        }
        if (act === "bulk-approve-routine") {
          const bulkBtn = $("btn-bulk-accept");
          if (bulkBtn) bulkBtn.click();
          return;
        }
        if (btn.dataset.groupIdx != null) {
          const idx = parseInt(btn.dataset.groupIdx, 10);
          STATE.selectedGroupIdx = idx;
          const grp = STATE.visibleGroups[idx];
          if (act === "toggle-expand") {
            const k = grp.norm_payee + "|" + grp.status;
            if (STATE.expandedGroups.has(k)) STATE.expandedGroups.delete(k);
            else STATE.expandedGroups.add(k);
            renderReviewQueue();
          } else if (act === "approve-group") {
            approveGroup(grp);
          } else if (act === "rule-group") {
            openRuleModal(grp);
          } else if (act === "draw-group") {
            markGroupDraw(grp);
          } else if (act === "xfer-group") {
            markTransferForTxns(grp.transactions || []);
          } else if (act === "split-group") {
            if (grp.transactions && grp.transactions[0]) openSplitModal(grp.transactions[0]);
          } else if (act === "ask-group") {
            openAskModal(grp.bank_txn_ids, grp.norm_payee);
          }
          return;
        }
        if (btn.dataset.txnId != null) {
          const txn = findTxnById(btn.dataset.txnId);
          if (!txn) return;
          if (act === "split-txn") openSplitModal(txn);
          if (act === "xfer-txn") markTransferForTxns([txn]);
          if (act === "ask-txn") openAskModal([txn.bank_txn_id], "#" + txn.bank_txn_id);
          return;
        }
      }
      const row = e.target.closest("tr.group-row");
      if (row) {
        STATE.selectedGroupIdx = parseInt(row.dataset.groupIdx, 10);
        renderReviewQueue();
      }
    });

    const evPane = $("review-evidence-pane");
    if (evPane) {
      evPane.addEventListener("click", (e) => {
        const btn = e.target.closest("button[data-action='open-receipt-file']");
        if (!btn) return;
        openReceiptFile(btn.dataset.receiptId, btn.dataset.receiptFilename);
      });
    }

    $("btn-pair-transfers").addEventListener("click", async () => {
      if (!STATE.activeSlug) return;
      try {
        const res = await api("/api/smb/pair-transfers", { slug: STATE.activeSlug });
        showBanner("Transfer pairing complete: " + res.paired_count + " pair(s) matched.", "ok");
        await loadReviewTab();
      } catch (err) {
        setInlineError("queue-action-error", err.message);
      }
    });

    $("btn-bulk-accept").addEventListener("click", async () => {
      if (!STATE.activeSlug) return;
      setInlineError("queue-action-error", "");
      try {
        const baVal = $("queue-acct-filter").value;
        const res = await api("/api/smb/review/bulk-approve-safe", {
          slug: STATE.activeSlug,
          bank_account_id: baVal ? parseInt(baVal, 10) : null,
        });
        showBanner(
          "Bulk-approved " + res.approved_groups + " safe Rule/History group(s) (" + res.approved_txn_count + " txns). Skipped " + res.skipped_groups + " group(s) requiring human confirmation.",
          "ok"
        );
        await loadReviewTab();
      } catch (err) {
        setInlineError("queue-action-error", err.message);
      }
    });

    $("btn-run-classifier").addEventListener("click", async () => {
      if (!STATE.activeSlug) return;
      const btn = $("btn-run-classifier");
      const origLabel = btn.textContent;
      const modelName = $("classify-llm-model").value.trim() || "local model";
      const reqSlug = STATE.activeSlug;

      if (STATE.activeClassifyController) {
        try { STATE.activeClassifyController.abort(); } catch (_e) {}
      }
      const controller = new AbortController();
      STATE.activeClassifyController = controller;

      setInlineError("queue-action-error", "");
      btn.disabled = true;
      const t0 = Date.now();
      let totalGroups = 0;
      let doneGroups = 0;
      let curIndex = 0;
      let curPayee = "";

      const updateClassifyTick = () => {
        if (STATE.activeSlug !== reqSlug) return;
        const sec = Math.floor((Date.now() - t0) / 1000);
        btn.textContent = totalGroups > 0
          ? "Classifying (" + doneGroups + "/" + totalGroups + ")..."
          : "Classifying (" + sec + "s)...";
        showBanner(
          totalGroups > 0 && curPayee
            ? "Checking payee " + Math.min(curIndex, totalGroups) + " of " + totalGroups + ": " + curPayee + " (" + sec + "s)..."
            : "Classifying uncovered payee groups on this computer with " + friendlyModelLabel(modelName) + " (" + sec + "s)...",
          "info"
        );
      };
      updateClassifyTick();
      const timerId = setInterval(updateClassifyTick, 500);

      try {
        const res = await streamSmbClassify(
          {
            slug: reqSlug,
            base_url: $("classify-llm-url").value.trim(),
            model: modelName,
            allow_private_lan: $("classify-allow-lan").checked,
          },
          (ev) => {
            if (STATE.activeSlug !== reqSlug) return;
            if (ev.type === "start") {
              totalGroups = Number(ev.total_groups || 0);
            } else if (ev.type === "group_start") {
              totalGroups = Number(ev.total_groups || totalGroups);
              curIndex = Number(ev.index || curIndex);
              curPayee = String(ev.payee || "");
            } else if (ev.type === "group_done") {
              totalGroups = Number(ev.total_groups || totalGroups);
              doneGroups = Number(ev.index || doneGroups);
            }
            updateClassifyTick();
          },
          controller.signal
        );
        if (STATE.activeSlug !== reqSlug) return;
        const totalSec = ((Date.now() - t0) / 1000).toFixed(1);
        if ((res.groups_processed || 0) === 0) {
          showBanner("All payees already have category suggestions.", "info");
        } else {
          showBanner(
            "Local AI classified " + (res.groups_processed || 0) + " group(s) (" +
            (res.rows_updated || 0) + " rows, cache hits: " + (res.cache_hits || 0) +
            ") in " + totalSec + "s. Review each badge before approving.",
            "ok"
          );
        }
        await loadReviewTab();
      } catch (err) {
        if ((err && err.name === "AbortError") || STATE.activeSlug !== reqSlug) return;
        setInlineError("queue-action-error", "Local AI classifier failed: " + err.message);
      } finally {
        clearInterval(timerId);
        if (STATE.activeClassifyController === controller) STATE.activeClassifyController = null;
        btn.disabled = false;
        btn.textContent = origLabel;
      }
    });

    $("btn-post-ready").addEventListener("click", async () => {
      if (!STATE.activeSlug) return;
      setInlineError("queue-action-error", "");
      try {
        const res = await api("/api/smb/post-ready", { slug: STATE.activeSlug });
        showBanner("Posted " + res.posted_entries + " verified journal entries covering " + res.posted_txns + " bank line(s).", "ok");
        await selectWorkspace(STATE.activeSlug);
        await loadReviewTab();
      } catch (err) {
        setInlineError("queue-action-error", "Post failed: " + err.message);
      }
    });

    // Save Rule modal submit
    $("form-rule").addEventListener("submit", async (e) => {
      e.preventDefault();
      const grp = STATE.pendingRuleGroup;
      if (!grp) return;
      setInlineError("rule-error", "");
      try {
        await api("/api/smb/review/approve", {
          slug: STATE.activeSlug,
          bank_txn_ids: grp.bank_txn_ids,
          target_account_code: $("rule-account").value,
          create_rule: true,
          rule_scope: $("rule-scope").value,
          auto_approve_rule: $("rule-auto-approve").checked,
          rule_pattern: $("rule-pattern").value.trim(),
        });
        closeModal("modal-rule");
        showBanner("Approved " + grp.norm_payee + " and saved " + $("rule-scope").value + " rule.", "ok");
        await loadReviewTab();
      } catch (err) {
        setInlineError("rule-error", err.message);
      }
    });

    // Split modal events
    $("btn-add-split-row").addEventListener("click", () => {
      addSplitRow();
      updateSplitBalanceIndicator();
    });
    $("split-rows").addEventListener("input", updateSplitBalanceIndicator);
    $("split-rows").addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-action='remove-split-row']");
      if (btn) {
        btn.closest(".split-line-row").remove();
        updateSplitBalanceIndicator();
      }
    });
    $("btn-save-split").addEventListener("click", async () => {
      const txn = STATE.pendingSplitTxn;
      if (!txn) return;
      setInlineError("split-error", "");
      try {
        const rows = Array.from(document.querySelectorAll("#split-rows .split-line-row"));
        const splits = rows.map((r) => ({
          account_code: r.querySelector(".split-acct").value,
          signed_cents: parseDollarsToCents(r.querySelector(".split-amt").value),
          memo: r.querySelector(".split-memo").value.trim(),
        }));
        await api("/api/smb/review/split", {
          slug: STATE.activeSlug,
          bank_txn_id: txn.bank_txn_id,
          splits,
        });
        closeModal("modal-split");
        showBanner("Saved split for bank txn #" + txn.bank_txn_id + ".", "ok");
        await loadReviewTab();
      } catch (err) {
        setInlineError("split-error", err.message);
      }
    });

    // Ask Client quick-question chips (populate editable box; never auto-submit)
    document.querySelectorAll(".ask-quick-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        const box = $("ask-question-text");
        if (!box) return;
        box.value = chip.dataset.q || "";
        box.focus();
      });
    });

    // Ask Client modal submit
    $("form-ask-client").addEventListener("submit", async (e) => {
      e.preventDefault();
      setInlineError("ask-error", "");
      try {
        const count = STATE.pendingAskTxnIds.length;
        await api("/api/smb/review/ask-client", {
          slug: STATE.activeSlug,
          bank_txn_ids: STATE.pendingAskTxnIds,
          question: $("ask-question-text").value.trim(),
        });
        closeModal("modal-ask-client");
        showBanner("Flagged " + count + " transaction(s) for Ask Client.", "ok");
        const agBanner = $("ag-decision-banner");
        if (agBanner) {
          agBanner.className = "banner banner-ok mb-10";
          agBanner.textContent = "Flagged " + count + " transaction(s) for Ask Client.";
        }
        await selectWorkspace(STATE.activeSlug);
      } catch (err) {
        setInlineError("ask-error", err.message);
      }
    });

    // Keyboard shortcuts (Escape closes topmost modal anywhere; Review Queue shortcuts on Review tab)
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && anyModalOpen()) {
        e.preventDefault();
        closeTopmostModal();
        return;
      }
      if (STATE.activeTab !== "review" || !STATE.activeSlug || anyModalOpen()) return;
      const tag = (document.activeElement && document.activeElement.tagName || "").toUpperCase();
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
        if (e.key === "Escape") document.activeElement.blur();
        return;
      }
      const grp = getSelectedGroup();
      if (e.key === "/") {
        e.preventDefault();
        $("active-account-picker").focus();
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        if (STATE.selectedGroupIdx < STATE.visibleGroups.length - 1) {
          STATE.selectedGroupIdx += 1;
          renderReviewQueue();
        }
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        if (STATE.selectedGroupIdx > 0) {
          STATE.selectedGroupIdx -= 1;
          renderReviewQueue();
        }
      } else if (e.key === "Enter" && grp) {
        e.preventDefault();
        approveGroup(grp);
      } else if (e.key === "r" && grp) {
        e.preventDefault();
        openRuleModal(grp);
      } else if (e.key === "d" && grp) {
        e.preventDefault();
        markGroupDraw(grp);
      } else if (e.key === "x" && grp) {
        e.preventDefault();
        markTransferForTxns(grp.transactions || []);
      } else if (e.key === "s" && grp && grp.transactions && grp.transactions[0]) {
        e.preventDefault();
        openSplitModal(grp.transactions[0]);
      } else if (e.key === "q" && grp) {
        e.preventDefault();
        openAskModal(grp.bank_txn_ids, grp.norm_payee);
      }
    });

    // Reconcile tab
    $("recon-batch").addEventListener("change", (e) => {
      const opt = e.target.selectedOptions[0];
      if (!opt || !opt.value) return;
      if (opt.dataset.ba) $("recon-account").value = opt.dataset.ba;
      if (opt.dataset.start) $("recon-start").value = opt.dataset.start;
      if (opt.dataset.end) $("recon-end").value = opt.dataset.end;
      if (opt.dataset.open !== "") $("recon-opening").value = (Number(opt.dataset.open) / 100).toFixed(2);
      if (opt.dataset.close !== "") $("recon-closing").value = (Number(opt.dataset.close) / 100).toFixed(2);
    });
    $("btn-recon-compute").addEventListener("click", () => runReconcileAction(false));
    $("btn-recon-finalize").addEventListener("click", () => runReconcileAction(true));
    if ($("btn-recon-draft")) {
      $("btn-recon-draft").addEventListener("click", async () => {
        if (!STATE.activeSlug) return;
        try {
          const baId = parseInt($("recon-account").value, 10);
          const openCents = parseDollarsToCents($("recon-opening").value);
          const closeCents = parseDollarsToCents($("recon-closing").value);
          const actor = ($("recon-actor-name") ? $("recon-actor-name").value.trim() : "") || "cpa";
          await api("/api/smb/reconcile/draft", {
            slug: STATE.activeSlug,
            bank_account_id: baId,
            period_start: $("recon-start").value,
            period_end: $("recon-end").value,
            opening_cents: openCents,
            closing_cents: closeCents,
            prepared_by: actor,
            note: $("recon-note").value.trim(),
          });
          showBanner("Draft reconciliation saved by preparer '" + actor + "'.", "ok");
          await loadReconcileTab();
        } catch (err) {
          showBanner("Draft reconciliation failed: " + err.message, "err");
        }
      });
    }
    if ($("btn-recon-signoff")) {
      $("btn-recon-signoff").addEventListener("click", async () => {
        if (!STATE.activeSlug) return;
        try {
          const baId = parseInt($("recon-account").value, 10);
          const reviewer = ($("recon-actor-name") ? $("recon-actor-name").value.trim() : "");
          if (!reviewer) throw new Error("Enter a Reviewer name distinct from the preparer.");
          await api("/api/smb/reconcile/signoff", {
            slug: STATE.activeSlug,
            bank_account_id: baId,
            period_start: $("recon-start").value,
            period_end: $("recon-end").value,
            reviewer,
            note: $("recon-note").value.trim(),
          });
          showBanner("Reviewer '" + reviewer + "' signed off draft reconciliation.", "ok");
          await loadReconcileTab();
        } catch (err) {
          showBanner("Reconciliation sign-off failed: " + err.message, "err");
        }
      });
    }
    if ($("btn-toggle-signoff-policy")) {
      $("btn-toggle-signoff-policy").addEventListener("click", async () => {
        if (!STATE.activeSlug) return;
        try {
          const cur = await api("/api/smb/policy?slug=" + encodeURIComponent(STATE.activeSlug));
          const nextVal = !cur.require_two_step_signoff;
          const updated = await api("/api/smb/policy", {
            slug: STATE.activeSlug,
            require_two_step_signoff: nextVal,
            actor: ($("review-actor-name") ? $("review-actor-name").value.trim() : "") || "cpa",
          });
          const badge = $("signoff-policy-badge");
          if (badge) {
            badge.textContent = updated.require_two_step_signoff
              ? "Two-Step Sign-Off Required"
              : "Solo CPA Mode (Disabled)";
            badge.className = updated.require_two_step_signoff ? "badge-warn" : "badge-sec";
          }
          showBanner(
            updated.require_two_step_signoff
              ? "Enabled Two-Step Sign-Off (Preparer → Reviewer)."
              : "Disabled Two-Step Sign-Off (Solo CPA Mode).",
            "ok"
          );
        } catch (err) {
          showBanner("Policy update failed: " + err.message, "err");
        }
      });
    }
    if ($("btn-review-signoff-ready")) {
      $("btn-review-signoff-ready").addEventListener("click", async () => {
        if (!STATE.activeSlug) return;
        try {
          const reviewer = ($("review-actor-name") ? $("review-actor-name").value.trim() : "");
          if (!reviewer) throw new Error("Enter a Reviewer name in the Actor / Reviewer field first.");
          const q = await api("/api/smb/review-queue?slug=" + encodeURIComponent(STATE.activeSlug) + "&status=ready");
          const ids = [];
          (q.groups || []).forEach((g) => (g.bank_txn_ids || []).forEach((id) => ids.push(id)));
          if (!ids.length) throw new Error("No 'ready' transactions awaiting reviewer sign-off.");
          const res = await api("/api/smb/review/signoff", {
            slug: STATE.activeSlug,
            bank_txn_ids: ids,
            reviewer,
          });
          showBanner("Reviewer '" + reviewer + "' signed off " + res.signed_off_count + " ready transaction(s).", "ok");
          await loadReviewTab();
        } catch (err) {
          showBanner("Reviewer sign-off failed: " + err.message, "err");
        }
      });
    }
    $("btn-recon-refresh").addEventListener("click", loadReconcileTab);

    // Reports subtabs & GL drill-down
    $("report-subtabs").addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-report]");
      if (!btn) return;
      STATE.activeReport = btn.dataset.report;
      document.querySelectorAll("#report-subtabs .subtab").forEach((b) => b.classList.toggle("active", b === btn));
      runActiveReport();
    });
    $("btn-run-report").addEventListener("click", runActiveReport);
    $("report-output-container").addEventListener("click", (e) => {
      const tr = e.target.closest("tr[data-drill-tax-line], tr[data-drill-acct]");
      if (!tr) return;
      openGlDrilldown({
        taxLine: tr.dataset.drillTaxLine || null,
        accountCode: tr.dataset.drillAcct || null,
      });
    });

    // Tax & 1099s tab
    $("tax-1099-year").addEventListener("change", () => { load1099Worksheet(); load1040Es(); });
    $("btn-refresh-1099").addEventListener("click", load1099Worksheet);
    $("btn-refresh-1040es").addEventListener("click", load1040Es);
    $("form-vendor").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!STATE.activeSlug) return;
      try {
        await api("/api/smb/vendors", {
          slug: STATE.activeSlug,
          name: $("v-name").value.trim(),
          tax_classification: $("v-class").value,
          w9_status: $("v-w9").value,
          tin_last4: $("v-tin").value.trim(),
          aliases: $("v-aliases").value.trim(),
          is_legal_or_medical: $("v-legal").checked,
        });
        $("form-vendor").reset();
        showBanner("Saved vendor record.", "ok");
        await loadTaxTab();
      } catch (err) {
        showBanner("Vendor save failed: " + err.message, "err");
      }
    });
    $("form-tax-profile").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!STATE.activeSlug) return;
      try {
        const ty = parseInt($("tax-1099-year").value || "2026", 10);
        await api("/api/smb/tax-profile", {
          slug: STATE.activeSlug,
          tax_year: ty,
          filing_status: $("tp-status").value,
          prior_year_tax_cents: parseDollarsToCents($("tp-prior-tax").value || "0") || 0,
          prior_year_agi_cents: parseDollarsToCents($("tp-prior-agi").value || "0") || 0,
          w2_wages_cents: parseDollarsToCents($("tp-w2").value || "0") || 0,
          is_sstb: $("tp-sstb").checked,
        });
        showBanner("Updated tax profile for TY" + ty + ".", "ok");
        await load1040Es();
      } catch (err) {
        showBanner("Tax profile update failed: " + err.message, "err");
      }
    });
    $("btn-build-packet").addEventListener("click", buildPacket);
    $("btn-download-packet").addEventListener("click", downloadPacket);
    const btnDlXlsx = $("btn-download-xlsx");
    if (btnDlXlsx) {
      btnDlXlsx.addEventListener("click", () => downloadWorkpapersXlsx($("packet-year") && $("packet-year").value));
    }
    const btnRepDlXlsx = $("btn-report-download-xlsx");
    if (btnRepDlXlsx) {
      btnRepDlXlsx.addEventListener("click", () => downloadWorkpapersXlsx($("report-year") && $("report-year").value));
    }
    $("btn-export-ask-md").addEventListener("click", async () => {
      if (!STATE.activeSlug) return;
      const d = await api("/api/smb/ask-client/export?slug=" + encodeURIComponent(STATE.activeSlug) + "&format=markdown");
      const pre = $("ask-export-out");
      pre.classList.remove("hidden");
      pre.textContent = d.content;
    });
    $("btn-export-ask-csv").addEventListener("click", async () => {
      if (!STATE.activeSlug) return;
      const d = await api("/api/smb/ask-client/export?slug=" + encodeURIComponent(STATE.activeSlug) + "&format=csv");
      const pre = $("ask-export-out");
      pre.classList.remove("hidden");
      pre.textContent = d.content;
    });
    const btnDlAskCsv = $("btn-download-ask-csv");
    if (btnDlAskCsv) {
      btnDlAskCsv.addEventListener("click", async () => {
        if (!STATE.activeSlug) return;
        try {
          const d = await api("/api/smb/ask-client/export?slug=" + encodeURIComponent(STATE.activeSlug) + "&format=csv");
          const blob = new Blob([String(d.content || "")], { type: "text/csv;charset=utf-8" });
          await saveBlobFile(blob, STATE.activeSlug + "_ask_client.csv");
        } catch (err) {
          showBanner("Ask-client CSV download failed: " + err.message, "err");
        }
      });
    }

    // Ask (Read-Only) chat
    $("chat-clear").addEventListener("click", () => {
      STATE.chatHistory = [];
      $("chat-out").innerHTML = "";
    });
    $("chat-send").addEventListener("click", async () => {
      const msg = $("chat-input").value.trim();
      if (!msg) return;
      const sendBtn = $("chat-send");
      const origBtnLabel = sendBtn.textContent;
      const modelName = $("llm-model").value.trim() || "qwen3:8b";
      const out = $("chat-out");

      sendBtn.disabled = true;
      sendBtn.textContent = "Working...";

      out.innerHTML =
        '<div class="agent-progress" id="chat-progress-card">' +
          '<div class="agent-progress-head">' +
            '<div class="agent-progress-left">' +
              '<span class="spinner-ring" id="chat-spinner"></span>' +
              '<span id="chat-status-label">Connecting to local model (' + esc(modelName) + ")...</span>" +
            "</div>" +
            '<span class="agent-timer" id="chat-timer">0.0s</span>' +
          "</div>" +
          '<ul class="agent-steps" id="chat-step-list"></ul>' +
        "</div>" +
        '<div id="chat-live-reply"></div>';

      const statusEl = $("chat-status-label");
      const timerEl = $("chat-timer");
      const stepsEl = $("chat-step-list");
      const liveReplyEl = $("chat-live-reply");
      const progressCard = $("chat-progress-card");

      const t0 = Date.now();
      const timerId = setInterval(() => {
        if (timerEl) {
          timerEl.textContent = ((Date.now() - t0) / 1000).toFixed(1) + "s";
        }
      }, 100);

      function addStep(text, isDone) {
        if (!stepsEl) return null;
        const li = document.createElement("li");
        const icon = document.createElement("span");
        icon.className = isDone ? "step-ok" : "step-run";
        icon.textContent = isDone ? "✓" : "●";
        const span = document.createElement("span");
        span.textContent = text;
        li.appendChild(icon);
        li.appendChild(span);
        stepsEl.appendChild(li);
        return { li, icon, span };
      }

      const reqBody = {
        base_url: $("llm-url").value.trim(),
        model: modelName,
        message: msg,
        history: STATE.chatHistory,
        allow_ledger_writes: $("chat-allow-writes").checked,
        allow_private_lan: $("chat-allow-lan").checked,
        no_think: $("chat-no-think") ? $("chat-no-think").checked : true,
        slug: STATE.activeSlug || null,
      };

      let pendingToolStep = null;
      let turnRaw = "";
      let activeScope = STATE.activeSlug ? "SMB" : "INSTITUTIONAL";
      let finalResult = null;

      function renderFinalResult(res) {
        STATE.chatHistory.push({ role: "user", content: msg }, { role: "assistant", content: res.reply });
        const totalSec = ((Date.now() - t0) / 1000).toFixed(1);
        if (progressCard) progressCard.classList.add("done");
        const spin = $("chat-spinner");
        if (spin) {
          spin.className = "step-ok";
          spin.textContent = "✓";
        }
        if (statusEl) {
          const toolCount = (res.tool_trace || []).length;
          statusEl.textContent =
            "Completed locally in " + totalSec + "s" +
            (toolCount ? " · " + toolCount + " deterministic tool call(s) verified" : "");
        }
        if (timerEl) timerEl.textContent = totalSec + "s";

        let html = '<div class="hit"><div class="hit-meta">Assistant Reply' +
          (res.tool_scope ? " · " + esc(res.tool_scope.toUpperCase()) + " Mode" : "") +
          "</div>" + renderMarkdownSafe(res.reply) + "</div>";
        if (res.tool_trace && res.tool_trace.length) {
          const toolNames = res.tool_trace.map((t) => t.tool).join(", ");
          html += '<details class="reasoning-box"><summary>Verified Tool Calls (' +
            esc(res.tool_trace.length) + ": " + esc(toolNames) + ')</summary><pre class="code-out">' +
            esc(JSON.stringify(res.tool_trace, null, 2)) + "</pre></details>";
        }
        if (res.reasoning_trace && res.reasoning_trace.length) {
          html += '<details class="reasoning-box"><summary>Model Reasoning Trace (' + esc(res.reasoning_trace.length) + ')</summary><pre class="code-out">' +
            esc(res.reasoning_trace.join("\n---\n")) + "</pre></details>";
        }
        if (liveReplyEl) liveReplyEl.innerHTML = html;
      }

      try {
        const resp = await fetch("/api/chat/stream", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-LocalCPA-Token": SESSION_TOKEN,
          },
          body: JSON.stringify(reqBody),
        });
        if (!resp.ok || !resp.body) {
          const errObj = await resp.json().catch(() => ({}));
          throw new Error(errObj.error || ("HTTP " + resp.status));
        }

        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buf = "";

        const handleEvent = (ev) => {
          if (!ev || !ev.event) return;
          if (ev.event === "start") {
            activeScope = String(ev.tool_scope || "smb").toUpperCase();
            addStep(
              "Connected to " + ev.model + " · " + ev.tool_count + " " +
              (ev.tool_scope === "smb" ? "read-only SMB" : "CPA") + " tools ready",
              true
            );
            if (statusEl) statusEl.textContent = "Routing question with " + ev.model + "...";
          } else if (ev.event === "llm_turn") {
            turnRaw = "";
            if (ev.turn > 1 && statusEl) {
              statusEl.textContent = "Drafting CPA summary with " + ev.model + "...";
            }
          } else if (ev.event === "thinking") {
            if (statusEl) {
              statusEl.textContent = "Model reasoning locally... (" + Number(ev.chars || 0).toLocaleString("en-US") + " chars)";
            }
          } else if (ev.event === "tool_start") {
            const argStr = ev.args && Object.keys(ev.args).length ? JSON.stringify(ev.args) : "{}";
            if (statusEl) statusEl.textContent = "Running deterministic tool " + ev.tool + "...";
            pendingToolStep = addStep("Running " + ev.tool + "(" + argStr + ")...", false);
          } else if (ev.event === "tool_done") {
            if (pendingToolStep) {
              pendingToolStep.icon.className = "step-ok";
              pendingToolStep.icon.textContent = "✓";
              pendingToolStep.span.textContent =
                "Verified " + ev.tool + " in " + ev.elapsed_ms + "ms";
              pendingToolStep = null;
            } else {
              addStep("Verified " + ev.tool + " in " + ev.elapsed_ms + "ms", true);
            }
            if (statusEl) statusEl.textContent = "Drafting CPA summary from verified tool output...";
          } else if (ev.event === "delta") {
            turnRaw += String(ev.text || "");
            let visible = turnRaw;
            const closeIdx = turnRaw.toLowerCase().indexOf("</think>");
            if (closeIdx !== -1) {
              visible = turnRaw.slice(closeIdx + 8).trimStart();
            } else if (turnRaw.trimStart().toLowerCase().startsWith("<think>")) {
              if (statusEl) {
                statusEl.textContent = "Model reasoning locally... (" + turnRaw.length.toLocaleString("en-US") + " chars)";
              }
              return;
            }
            if (visible && liveReplyEl) {
              if (statusEl) statusEl.textContent = "Streaming CPA reply...";
              liveReplyEl.innerHTML =
                '<div class="hit"><div class="hit-meta">Assistant Reply · ' +
                esc(activeScope) + " Mode · Streaming...</div>" +
                renderMarkdownSafe(visible) + "</div>";
            }
          } else if (ev.event === "done" && ev.result) {
            finalResult = ev.result;
            renderFinalResult(ev.result);
          } else if (ev.event === "error") {
            throw new Error(ev.error || "Local LLM stream failed");
          }
        };

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += decoder.decode(value, { stream: true });
          let nl = buf.indexOf("\n");
          while (nl !== -1) {
            const line = buf.slice(0, nl).trim();
            buf = buf.slice(nl + 1);
            if (line) {
              handleEvent(JSON.parse(line));
            }
            nl = buf.indexOf("\n");
          }
        }
        if (buf.trim()) {
          handleEvent(JSON.parse(buf.trim()));
        }
        if (!finalResult) {
          throw new Error("Stream ended before final reply arrived.");
        }
      } catch (err) {
        if (progressCard) progressCard.remove();
        out.innerHTML = '<span class="badge-err">' + esc(err.message) + "</span>";
      } finally {
        clearInterval(timerId);
        sendBtn.disabled = false;
        sendBtn.textContent = origBtnLabel;
      }
    });

    // Institutional / Advanced subtabs
    $("adv-subtabs").addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-adv]");
      if (!btn) return;
      STATE.activeAdv = btn.dataset.adv;
      document.querySelectorAll("#adv-subtabs .subtab").forEach((b) => b.classList.toggle("active", b === btn));
      document.querySelectorAll(".adv-panel").forEach((p) => p.classList.toggle("active", p.id === "adv-" + STATE.activeAdv));
      if (STATE.activeAdv === "ledger") refreshAdvLedger();
      if (STATE.activeAdv === "rag") loadRagStats();
    });

    // Calculators
    $("calc-op").addEventListener("change", () => {
      const t = STATE.calcMeta[$("calc-op").value];
      if (!t) return;
      $("calc-desc").textContent = t.description;
      $("calc-json").value = JSON.stringify(t.example || {}, null, 2);
    });
    $("calc-run").addEventListener("click", async () => {
      const op = $("calc-op").value;
      const st = $("calc-status");
      const out = $("calc-out");
      try {
        const params = JSON.parse($("calc-json").value);
        const res = await api("/api/calc/run", { op, params });
        if (res.je_check) {
          st.innerHTML = res.je_check.balanced
            ? '<span class="badge-ok">JE BALANCED (Dr == Cr)</span>'
            : '<span class="badge-err">JE OUT OF BALANCE</span>';
        } else if (res.balanced !== undefined) {
          st.innerHTML = res.balanced
            ? '<span class="badge-ok">BALANCED</span>'
            : '<span class="badge-err">UNBALANCED</span>';
        } else {
          st.innerHTML = '<span class="badge-ok">EXACT DECIMAL RESULT</span>';
        }
        out.textContent = JSON.stringify(res, null, 2);
      } catch (err) {
        st.innerHTML = '<span class="badge-err">ERROR</span>';
        out.textContent = err.message;
      }
    });

    // Manual / GASB Ledger
    $("btn-ledger-init-gasb").addEventListener("click", () => ledgerInit("gasb-municipal"));
    $("btn-ledger-init-comm").addEventListener("click", () => ledgerInit("commercial"));
    $("btn-ledger-init-schedc").addEventListener("click", () => ledgerInit("schedule-c-cash"));
    $("btn-ledger-refresh").addEventListener("click", refreshAdvLedger);
    $("ledger-post-btn").addEventListener("click", async () => {
      try {
        const body = JSON.parse($("post-json").value);
        await api("/api/ledger/post", body);
        await refreshAdvLedger();
      } catch (err) {
        $("ledger-status").innerHTML = '<span class="badge-err">Post rejected: ' + esc(err.message) + "</span>";
      }
    });
    $("btn-export-beancount").addEventListener("click", () => exportAdvLedger("beancount"));
    $("btn-export-csv").addEventListener("click", () => exportAdvLedger("csv"));
    $("btn-export-md").addEventListener("click", () => exportAdvLedger("markdown"));

    // Hybrid RAG Search
    $("rag-btn").addEventListener("click", async () => {
      const query = $("rag-q").value.trim();
      const domain = $("rag-dom").value;
      if (!query) return;
      try {
        const res = await api("/api/rag/search", { query, domain, top_k: 6 });
        const box = $("rag-results");
        if (!res.hits || !res.hits.length) {
          box.innerHTML = '<p class="hint">No matching passages found.</p>';
          return;
        }
        box.innerHTML = res.hits.map((h) =>
          '<div class="hit"><div class="hit-meta">' + esc(h.title) + " (p." + esc(h.page) + ") · " + esc(h.domain) +
          (h.citations ? " · cites: " + esc(h.citations) : "") + "</div><div>" + esc(h.content.slice(0, 900)) + "</div></div>"
        ).join("");
      } catch (err) {
        $("rag-results").innerHTML = '<span class="badge-err">' + esc(err.message) + "</span>";
      }
    });

    bindAgentEvents();
  }

  /* ==========================================================================
     v0.6 Agent-First 2-Pane Controller (Warm Paper & Bold Ink)
     ========================================================================== */
  let AGENT_REPORT = "schedule-c";
  let AGENT_VIEW_MODE = "agent";

  function setViewMode(mode) {
    AGENT_VIEW_MODE = mode === "classic" ? "classic" : "agent";
    const isAgent = AGENT_VIEW_MODE === "agent";
    $("agent-shell").classList.toggle("hidden", !isAgent);
    $("classic-nav").classList.toggle("hidden", isAgent);
    $("classic-main").classList.toggle("hidden", isAgent);
    $("btn-toggle-view-mode").textContent = isAgent ? "Advanced & Audit Tools" : "← Back to Workspace";
    if (!isAgent) {
      const activeClassicBtn = document.querySelector("#classic-nav .nav-btn.active:not(.hidden)");
      if (!activeClassicBtn) {
        switchTab("reconcile");
      }
    }
    if (isAgent && STATE.activeSlug) {
      refreshAgentWorkspace();
    }
  }

  function plainGuardrailTitle(g) {
    if (g.has_prior_month_drift) {
      return "Coding Drift — Previously Posted to " + (g.prior_posted_account_code || "Another Account");
    }
    const flags = g.guardrail_flags || [];
    const joined = flags.join(" ").toLowerCase();
    if (joined.includes("de_minimis")) return "Over $2,500 — Review Expense vs. Fixed Asset";
    if (joined.includes("1099_k") || joined.includes("net_processor")) return "Card Processor Payout — Check Merchant Fees";
    if (joined.includes("transfer") || joined.includes("card_payment")) return "Matched Account Transfer / Card Payment";
    if (joined.includes("owner_draw") || joined.includes("commingled")) return "Looks Like Personal Spend (Owner Draw)";
    if (joined.includes("split")) return "Mixed Payee — Review or Split Before Posting";
    return "Needs a Quick Category Check";
  }

  async function refreshAgentReport() {
    if (!STATE.activeSlug) return;
    const canvas = $("ag-report-canvas");
    if (!canvas) return;
    const w = (STATE.workspaceDetail && STATE.workspaceDetail.workspace) || {};
    const headingEl = $("ag-report-heading");
    const yearEl = $("ag-report-year");
    const isDocsTab = AGENT_REPORT === "documents";
    if (yearEl) yearEl.classList.toggle("hidden", isDocsTab);
    if (headingEl) {
      headingEl.textContent =
        (w.display_name || STATE.activeSlug) + (isDocsTab ? " — Documents Vault" : " — Live Reports");
    }

    if (isDocsTab) {
      try {
        bindDocumentsVaultContainer(canvas);
        const docsData = await refreshDocumentsVault();
        if (docsData) {
          renderDocumentsVaultInto(canvas, docsData);
        }
      } catch (err) {
        canvas.innerHTML = '<div class="banner banner-err">' + esc(err.message) + "</div>";
      }
      return;
    }

    const ty = $("ag-report-year").value || "2026";
    $("report-year").value = ty;
    $("report-start").value = ty + "-01-01";
    $("report-end").value = ty + "-12-31";
    $("tax-1099-year").value = ty === "2025" ? "2025" : "2026";

    canvas.innerHTML = '<p class="hint">Updating exact integer-cent report...</p>';
    try {
      if (AGENT_REPORT === "1099") {
        await load1099Worksheet();
        canvas.innerHTML = $("tax-1099-output").innerHTML;
      } else {
        STATE.activeReport = AGENT_REPORT;
        await runActiveReport();
        canvas.innerHTML = $("report-output-container").innerHTML;
      }
    } catch (err) {
      canvas.innerHTML = '<div class="banner banner-err">' + esc(err.message) + "</div>";
    }
  }

  function _classifyAgentGroupBucket(g) {
    const flagsJoined = (g.guardrail_flags || []).join(" ").toLowerCase();
    const isAlert = Boolean(
      g.paired_count > 0 ||
      g.has_de_minimis_flag ||
      flagsJoined.includes("transfer") ||
      flagsJoined.includes("card_payment") ||
      flagsJoined.includes("de_minimis") ||
      flagsJoined.includes("owner_draw") ||
      flagsJoined.includes("commingled")
    );
    const hasSuggestion = Boolean(g.suggested_account_code);
    const isUncovered = Boolean(
      !isAlert && (
        g.suggestion_source === "none" ||
        !g.suggestion_source ||
        (g.suggestion_source === "llm" && String(g.reason || "").startsWith("Model returned unparseable output"))
      )
    );
    return { isAlert, hasSuggestion, isUncovered };
  }

  function _syncDecisionHeaderCTAs(readyOverride, uncoveredOverride) {
    const counts = (STATE.queueData && STATE.queueData.counts_by_status) || {};
    const ready = readyOverride != null ? Number(readyOverride) : Number(counts.ready || 0);
    let uncovered = uncoveredOverride;
    if (uncovered == null) {
      const groups = (STATE.queueData && STATE.queueData.groups) || [];
      uncovered = groups.filter((g) => _classifyAgentGroupBucket(g).isUncovered).length;
    }
    const selCount = STATE.agentSelectedIdx ? STATE.agentSelectedIdx.size : 0;
    const aiCanLead = Boolean(uncovered > 0 && STATE.llmReady && !STATE.activeClassifyController);

    const btnApprove = $("ag-btn-approve-selected");
    const postReadyBtn = $("ag-btn-post-ready");
    const aiClsBtn = $("ag-btn-ai-classify");

    // True stage-based single primary CTA:
    // 1) Batch selected > 0 -> Approve Selected
    // 2) Ready to post > 0  -> Post Ready
    // 3) Uncovered payees & Local AI online -> Suggest with Local AI
    // 4) Otherwise -> quiet header buttons (first decision card leads)
    let headerPrimary = "none";
    if (selCount > 0) {
      headerPrimary = "batch";
    } else if (ready > 0) {
      headerPrimary = "post";
    } else if (aiCanLead) {
      headerPrimary = "ai";
    }

    if (btnApprove) {
      btnApprove.className = headerPrimary === "batch" ? "btn-pop" : "btn-pop-sec";
    }
    if (postReadyBtn) {
      postReadyBtn.className = headerPrimary === "post" ? "btn-pop" : "btn-pop-sec";
    }
    if (aiClsBtn) {
      aiClsBtn.className = headerPrimary === "ai" ? "btn-pop" : "btn-pop-sec";
    }
    return headerPrimary;
  }

  function _updateBatchBarUI(shownItems) {
    const bar = $("ag-batch-bar");
    const info = $("ag-batch-info");
    const btnApprove = $("ag-btn-approve-selected");
    const btnHigh = $("ag-btn-select-high-conf");
    if (!bar) return;

    const approvable = shownItems.filter((x) => {
      const g = x.g;
      const flagsJoined = (g.guardrail_flags || []).join(" ").toLowerCase();
      return Boolean(
        g.suggested_account_code ||
        g.paired_count > 0 ||
        flagsJoined.includes("transfer") ||
        flagsJoined.includes("card_payment") ||
        flagsJoined.includes("owner_draw") ||
        flagsJoined.includes("commingled")
      );
    });
    if (!approvable.length) {
      bar.classList.add("hidden");
      _syncDecisionHeaderCTAs();
      return;
    }
    bar.classList.remove("hidden");
    const highConf = approvable.filter((x) => x.g.confidence != null && Number(x.g.confidence) >= 0.9);
    if (btnHigh) {
      btnHigh.textContent = "Select \u226590% AI (" + highConf.length + ")";
      btnHigh.disabled = highConf.length === 0;
    }
    const selCount = STATE.agentSelectedIdx ? STATE.agentSelectedIdx.size : 0;
    if (info) {
      info.textContent = selCount > 0
        ? selCount + " payee group" + (selCount === 1 ? "" : "s") + " selected for batch approval"
        : "Check payees below or click Select \u226590% AI to approve in 1 click";
    }
    if (btnApprove) {
      btnApprove.textContent = "Approve Selected (" + selCount + ")";
      btnApprove.disabled = selCount === 0;
    }
    _syncDecisionHeaderCTAs();
  }

  function renderAiAssumptionPreview(el, clientName, accountMix, industry, summary) {
    if (!el) return;
    const nameStr = String(clientName || "").trim() || "this client";
    const indStr = String(industry || "").trim();
    const sumStr = String(summary || "").trim();
    const mix = String(accountMix || "business_only").trim();
    const mixDesc = mix === "commingled"
      ? "Commingled Personal + Business (everyday dining, groceries, and personal bills default to Owner Draw)"
      : mix === "personal"
        ? "Personal / Household Review (everyday living costs default to Owner Draw)"
        : "Clean Business-Only Account (ordinary vendors assumed business expenses)";

    if (!indStr && !sumStr) {
      el.className = "ai-assumption-preview";
      el.innerHTML =
        "<strong>What Local AI currently assumes:</strong> It only sees the name <strong>" + esc(nameStr) +
        "</strong> and assumes <strong>" + esc(mixDesc) +
        "</strong>. Without a quick note, it may take the name literally (e.g., treating &ldquo;dogfood&rdquo; like a pet-food store!).";
    } else {
      const detail = [indStr ? ("Industry: " + indStr) : "", sumStr ? ("Note saved (" + sumStr.length + " chars)") : ""]
        .filter(Boolean).join(" \u00b7 ");
      el.className = "ai-assumption-preview assumption-ok";
      el.innerHTML =
        "<strong>Local AI understands:</strong> <strong>" + esc(mixDesc) + "</strong>" +
        (detail ? (" \u2014 " + esc(detail)) : "") + ". Zero bytes ever leave this computer.";
    }
  }

  function _syncDecisionsExpandedUI() {
    const shell = $("agent-shell");
    const expLbl = $("ag-expand-label");
    const expBtn = $("ag-btn-expand-decisions");
    const cmpBtn = $("ag-btn-compact-toggle");
    if (shell) shell.classList.toggle("decisions-expanded", Boolean(STATE.agentDecisionsExpanded));
    if (expLbl) {
      expLbl.textContent = STATE.agentDecisionsExpanded ? "Exit Full Screen" : "Full Screen";
    } else if (expBtn) {
      expBtn.textContent = STATE.agentDecisionsExpanded ? "Exit Full Screen" : "Full Screen";
    }
    if (cmpBtn) cmpBtn.textContent = STATE.agentDecisionCompact ? "Cards" : "Compact";
  }

  function renderAgentDecisions(qData) {
    const list = $("ag-decision-list");
    const filterBar = $("ag-decision-filters");
    const sugPill = $("ag-suggested-pill");
    const aiClsBtn = $("ag-btn-ai-classify");
    const ctxBtn = $("ag-btn-client-context");
    if (!list) return;
    _syncDecisionsExpandedUI();

    const ctxObj = (STATE.workspaceDetail && STATE.workspaceDetail.client_context) || {};
    const wsObj = (STATE.workspaceDetail && STATE.workspaceDetail.workspace) || {};
    if (ctxBtn) {
      const mixLabels = { business_only: "Business", commingled: "Commingled", personal: "Personal" };
      const mixTag = mixLabels[ctxObj.account_mix] || "Business";
      ctxBtn.textContent = "Context: " + mixTag;
    }
    const nudgeBox = $("ag-context-nudge");
    const nudgeText = $("ag-context-nudge-text");
    if (nudgeBox && nudgeText) {
      const setupHeroCard = $("agent-client-setup-card");
      const setupHeroVisible = Boolean(setupHeroCard && !setupHeroCard.classList.contains("hidden"));
      const hasCtx = Boolean((ctxObj.business_summary || "").trim() || (ctxObj.industry || wsObj.industry || "").trim());
      if (!hasCtx && STATE.activeSlug && !setupHeroVisible) {
        const cname = wsObj.display_name || STATE.activeSlug;
        nudgeText.innerHTML =
          "Local AI currently only sees the name <strong>" + esc(cname) +
          "</strong> and assumes a business-only account &mdash; tell it what it should know (don&apos;t be shy, it&apos;s 100% offline).";
        nudgeBox.classList.remove("hidden");
      } else {
        nudgeBox.classList.add("hidden");
      }
    }

    const counts = (qData && qData.counts_by_status) || {};
    const needs = counts.needs_review || 0;
    const ready = counts.ready || 0;
    const groups = (qData && qData.groups) || [];
    const groupCount = groups.length;

    $("ag-needs-pill").textContent = groupCount > 0
      ? groupCount + " payee" + (groupCount === 1 ? "" : "s") + " \u00b7 " + needs + " txn" + (needs === 1 ? "" : "s")
      : "0 payees";
    $("ag-needs-pill").className = "paper-pill " + (needs === 0 ? "ok" : "warn");
    $("ag-ready-count").textContent = String(ready);
    const postReadyBtn = $("ag-btn-post-ready");
    if (postReadyBtn) {
      postReadyBtn.disabled = ready === 0;
      const selCountNow = STATE.agentSelectedIdx ? STATE.agentSelectedIdx.size : 0;
      postReadyBtn.className = (ready > 0 && selCountNow === 0) ? "btn-pop" : "btn-pop-sec";
      postReadyBtn.title = ready === 0
        ? "Approve at least one decision card below before posting to the ledger"
        : "Post " + ready + " approved transaction(s) to the verified ledger";
    }
    $("ag-step-2-sub").textContent = needs === 0
      ? "All reviewed"
      : groupCount + " payees (" + needs + " txns)";
    $("ag-step-2").className = "agent-step agent-step-clickable " + (needs === 0 ? "done" : "active");

    if (!groups.length) {
      if (filterBar) {
        filterBar.innerHTML = "";
        filterBar.classList.add("hidden");
      }
      if ($("ag-batch-bar")) $("ag-batch-bar").classList.add("hidden");
      if (sugPill) sugPill.classList.add("hidden");
      if (aiClsBtn && !STATE.activeClassifyController) {
        aiClsBtn.textContent = "Suggest with Local AI";
      }
      STATE.agentSelectedIdx = new Set();
      list.innerHTML = '<div class="banner banner-ok">All caught up! No transactions waiting for review.</div>';
      return;
    }

    const indexed = groups.map((g, origIdx) => ({ g, origIdx, meta: _classifyAgentGroupBucket(g) }));
    const validIdxSet = new Set(indexed.map((x) => x.origIdx));
    if (!(STATE.agentSelectedIdx instanceof Set)) STATE.agentSelectedIdx = new Set();
    Array.from(STATE.agentSelectedIdx).forEach((i) => {
      if (!validIdxSet.has(i)) STATE.agentSelectedIdx.delete(i);
    });

    const suggestedItems = indexed.filter((x) => x.meta.hasSuggestion && !x.meta.isAlert);
    const alertItems = indexed.filter((x) => x.meta.isAlert);
    const unsureItems = indexed.filter((x) => !x.meta.hasSuggestion && !x.meta.isAlert);
    const uncoveredCount = indexed.filter((x) => x.meta.isUncovered).length;

    if (sugPill) {
      if (suggestedItems.length > 0) {
        sugPill.textContent = suggestedItems.length + " ready";
        sugPill.classList.remove("hidden");
      } else {
        sugPill.classList.add("hidden");
      }
    }
    if (aiClsBtn && !STATE.activeClassifyController) {
      aiClsBtn.textContent = uncoveredCount > 0
        ? "Suggest with Local AI (" + uncoveredCount + ")"
        : "Suggest with Local AI";
    }

    const validFilters = { all: indexed, suggested: suggestedItems, alerts: alertItems, unsure: unsureItems };
    if (!validFilters[STATE.agentDecisionFilter] || (STATE.agentDecisionFilter !== "all" && validFilters[STATE.agentDecisionFilter].length === 0)) {
      STATE.agentDecisionFilter = "all";
    }
    const activeFilter = STATE.agentDecisionFilter;

    if (filterBar) {
      const filterDefs = [
        { id: "all", label: "All", count: indexed.length },
        { id: "suggested", label: "Ready to Approve", count: suggestedItems.length },
        { id: "alerts", label: "Transfers & Alerts", count: alertItems.length },
        { id: "unsure", label: "Needs Your Call", count: unsureItems.length },
      ];
      filterBar.innerHTML = filterDefs.map((f) => (
        '<button type="button" class="decision-filter-btn' + (activeFilter === f.id ? " active" : "") + '" data-ag-filter="' + f.id + '">' +
          esc(f.label) + " (" + f.count + ")" +
        "</button>"
      )).join("");
      filterBar.classList.remove("hidden");
    }

    const filtered = validFilters[activeFilter] || indexed;
    const defaultLim = STATE.agentDecisionsExpanded ? 50 : 12;
    const limit = Math.max(defaultLim, Number(STATE.agentDecisionLimit || defaultLim));
    const shown = filtered.slice(0, limit);
    STATE._lastShownDecisions = shown;
    _updateBatchBarUI(shown);

    const acctNameMap = {};
    ((STATE.workspaceDetail && STATE.workspaceDetail.accounts) || []).forEach((a) => {
      acctNameMap[a.code] = a.name;
    });

    const isCompact = Boolean(STATE.agentDecisionCompact);
    const headerPrimaryMode = _syncDecisionHeaderCTAs(ready, uncoveredCount);
    const hasActiveHeaderPrimary = headerPrimaryMode !== "none";
    const cardsHtml = shown.map(({ g, origIdx }, cardPos) => {
      const idx = origIdx;
      const txns = g.transactions || [];
      const amtStr = fmtCents(g.net_cents);
      const title = plainGuardrailTitle(g);
      const flagsJoined = (g.guardrail_flags || []).join(" ").toLowerCase();
      let suggested = g.suggested_account_code || "";
      const cardBtnCls = (!hasActiveHeaderPrimary && cardPos === 0 && !isCompact) ? "btn-pop" : "btn-pop-emerald";
      let primaryBtn = '<button type="button" class="' + cardBtnCls + '" data-ag-act="approve">Approve</button>';

      if (g.paired_count > 0 || flagsJoined.includes("transfer") || flagsJoined.includes("card_payment")) {
        primaryBtn = '<button type="button" class="' + cardBtnCls + '" data-ag-act="transfer">' + (isCompact ? "Transfer" : "Mark Transfer") + "</button>";
      } else if (flagsJoined.includes("owner_draw") || flagsJoined.includes("commingled")) {
        primaryBtn = '<button type="button" class="' + cardBtnCls + '" data-ag-act="draw">' + (isCompact ? "Owner Draw" : "Mark Owner Draw") + "</button>";
      } else if (suggested) {
        const shortName = acctNameMap[suggested] ? (" \u00b7 " + acctNameMap[suggested]) : "";
        primaryBtn = '<button type="button" class="' + cardBtnCls + '" data-ag-act="approve">' + (isCompact ? "Approve" : ("Approve " + esc(suggested + shortName))) + "</button>";
      } else if (g.has_de_minimis_flag || flagsJoined.includes("de_minimis")) {
        primaryBtn = '<button type="button" class="' + cardBtnCls + '" data-ag-act="approve">Approve</button>';
      }

      const selfBankCodes = new Set(txns.map((t) => t.bank_account_code).filter(Boolean));
      const checkedAttr = STATE.agentSelectedIdx.has(idx) ? " checked" : "";
      const confText = g.suggestion_source === "llm" && g.confidence != null
        ? ("AI " + Math.round(Number(g.confidence) * 100) + "% conf")
        : "";

      if (isCompact) {
        const compactMeta = [
          txns.length + " txn" + (txns.length === 1 ? "" : "s"),
          confText,
        ].filter(Boolean).join(" \u00b7 ");
        return (
          '<div class="decision-card decision-compact-row" data-ag-idx="' + idx + '">' +
            '<input type="checkbox" class="decision-check" data-ag-check="' + idx + '" aria-label="Select ' + esc(g.norm_payee || "payee") + '"' + checkedAttr + " />" +
            '<div class="decision-compact-main">' +
              '<div class="decision-compact-payee">' + esc(g.norm_payee || "(Unnamed Payee)") + "</div>" +
              '<div class="decision-compact-meta">' + esc(compactMeta || title) + "</div>" +
            "</div>" +
            '<div class="decision-compact-amt">' + esc(amtStr) + "</div>" +
            '<select class="ag-acct-select" aria-label="Category">' + accountOptionsHtml(suggested, selfBankCodes) + "</select>" +
            '<div class="decision-compact-acts">' +
              primaryBtn +
              (flagsJoined.includes("owner_draw") ? "" : '<button type="button" class="btn-pop-sec" data-ag-act="draw">Draw</button>') +
              (flagsJoined.includes("transfer") || flagsJoined.includes("card_payment") ? "" : '<button type="button" class="btn-pop-sec" data-ag-act="transfer">Xfer</button>') +
            "</div>" +
          "</div>"
        );
      }

      const note = g.reason || g.guardrail_reason || (txns.length + " transaction" + (txns.length === 1 ? "" : "s") + " grouped under this payee.");
      const dates = txns.map((t) => t.txn_date).filter(Boolean).sort();
      const dateSpan = dates.length === 0
        ? ""
        : dates[0] === dates[dates.length - 1]
          ? dates[0]
          : dates[0] + " to " + dates[dates.length - 1];
      const acctTags = Array.from(new Set(txns.map((t) => {
        const k = t.bank_kind === "credit_card" ? "Card" : "Bank";
        return t.bank_account_code ? (k + " " + t.bank_account_code) : k;
      })));
      const citations = (g.evidence && Array.isArray(g.evidence.source_citations)) ? g.evidence.source_citations : [];
      const receiptCount = (g.evidence && Array.isArray(g.evidence.receipts)) ? g.evidence.receipts.length : 0;
      const metaParts = [
        txns.length + " txn" + (txns.length === 1 ? "" : "s"),
        dateSpan,
        acctTags.join(", "),
        confText,
        receiptCount > 0 ? (receiptCount + " receipt" + (receiptCount === 1 ? "" : "s")) : "",
      ].filter(Boolean);

      const txnRowsHtml = txns.map((t) => {
        const ev = t.evidence || {};
        const src = ev.source_citation || ev.source_file || "";
        const rcList = (ev.receipts || []).map((rc) => rc.filename || ("Receipt #" + rc.receipt_id)).join(", ");
        const bankLbl = (t.bank_kind === "credit_card" ? "Card" : "Bank") + (t.bank_account_code ? (" \u00b7 " + t.bank_account_code) : "");
        const srcCell = [src, rcList ? ("Receipt: " + rcList) : ""].filter(Boolean).join(" \u00b7 ") || "\u2014";
        return (
          "<tr>" +
            "<td class=\"mono\">" + esc(t.txn_date || "") + "</td>" +
            "<td>" + esc(bankLbl) + "</td>" +
            "<td>" + esc(t.raw_description || "") + "</td>" +
            "<td class=\"num mono\">" + esc(fmtCents(t.signed_cents)) + "</td>" +
            "<td class=\"hint\">" + esc(srcCell) + "</td>" +
          "</tr>"
        );
      }).join("");

      const detailsHtml = txns.length > 0
        ? (
          '<details class="decision-details">' +
            '<summary>View ' + txns.length + " transaction" + (txns.length === 1 ? "" : "s") +
            (citations.length ? (" &amp; source (" + esc(citations[0]) + (citations.length > 1 ? " +" + (citations.length - 1) : "") + ")") : " &amp; raw bank memo") +
            "</summary>" +
            '<div class="decision-details-body">' +
              '<table class="detail-table decision-txn-table">' +
                "<thead><tr><th>Date</th><th>Account</th><th>Raw Bank Memo</th><th class=\"num\">Amount</th><th>Source / Receipt</th></tr></thead>" +
                "<tbody>" + txnRowsHtml + "</tbody>" +
              "</table>" +
            "</div>" +
          "</details>"
        )
        : "";

      return (
        '<div class="decision-card" data-ag-idx="' + idx + '">' +
          '<div class="decision-top">' +
            '<label class="decision-check-wrap">' +
              '<input type="checkbox" class="decision-check" data-ag-check="' + idx + '" aria-label="Select ' + esc(g.norm_payee || "payee") + '"' + checkedAttr + " />" +
              '<span class="decision-payee">' + esc(g.norm_payee || "(Unnamed Payee)") + "</span>" +
              '<span class="decision-txn-count">' + txns.length + " txn" + (txns.length === 1 ? "" : "s") + "</span>" +
            "</label>" +
            '<span class="decision-amt">' + esc(amtStr) + "</span>" +
          "</div>" +
          '<div class="decision-meta-row">' +
            '<span class="paper-pill ' + (suggested ? "ok" : "warn") + '">' + esc(title) + "</span>" +
            '<span class="decision-meta-text">' + esc(metaParts.slice(1).join(" \u00b7 ")) + "</span>" +
          "</div>" +
          '<div class="decision-reason">' + esc(note) + "</div>" +
          detailsHtml +
          '<div class="decision-controls">' +
            '<select class="ag-acct-select" aria-label="Category">' + accountOptionsHtml(suggested, selfBankCodes) + "</select>" +
            primaryBtn +
            (flagsJoined.includes("owner_draw") ? "" : '<button type="button" class="btn-pop-sec" data-ag-act="draw">Owner Draw</button>') +
            (flagsJoined.includes("transfer") || flagsJoined.includes("card_payment") ? "" : '<button type="button" class="btn-pop-sec" data-ag-act="transfer">Transfer</button>') +
            '<button type="button" class="btn-pop-sec" data-ag-act="ask">Ask Client</button>' +
          "</div>" +
        "</div>"
      );
    }).join("");

    const remaining = filtered.length - shown.length;
    let footerBar = "";
    if (remaining > 0) {
      const nextStep = Math.min(25, remaining);
      footerBar =
        '<div class="decision-more-bar">' +
          '<span class="decision-more-text">Showing <strong>' + shown.length + "</strong> of <strong>" + filtered.length + "</strong> payee groups.</span>" +
          '<div class="decision-more-actions">' +
            '<button type="button" class="btn-pop-sec" data-ag-more="25">Show ' + nextStep + " More</button>" +
            '<button type="button" class="btn-pop-sec" data-ag-more="all">Show All (' + filtered.length + ")</button>" +
            '<button type="button" class="btn-pop-sec" data-ag-more="classic">Open Full Table</button>' +
          "</div>" +
        "</div>";
    } else if (filtered.length > 12) {
      footerBar =
        '<div class="decision-more-bar">' +
          '<span class="decision-more-text">Showing all <strong>' + filtered.length + "</strong> payee groups.</span>" +
          '<div class="decision-more-actions">' +
            '<button type="button" class="btn-pop-sec" data-ag-more="collapse">Show Fewer</button>' +
            '<button type="button" class="btn-pop-sec" data-ag-more="classic">Open Full Table</button>' +
          "</div>" +
        "</div>";
    }
    list.innerHTML = cardsHtml + footerBar;
  }

  function renderBriefMarkdownSafe(rawText) {
    const lines = String(rawText || "").replace(/\r\n/g, "\n").split("\n");
    const out = [];
    let inList = false;
    function inlineBold(str) {
      return esc(str).replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    }
    lines.forEach((rawLine) => {
      const line = rawLine.trim();
      if (!line) {
        if (inList) { out.push("</ul>"); inList = false; }
        return;
      }
      const headingMatch = line.match(/^(?:#{1,3}\s+|\*\*)([^*]+?)(?:\*\*:?|:)?$/);
      if (headingMatch && !line.startsWith("-") && !line.startsWith("* ")) {
        if (inList) { out.push("</ul>"); inList = false; }
        out.push("<h4>" + esc(headingMatch[1].replace(/:$/, "").trim()) + "</h4>");
        return;
      }
      if (line.startsWith("- ") || line.startsWith("* ") || line.startsWith("\u2022 ")) {
        if (!inList) { out.push("<ul>"); inList = true; }
        out.push("<li>" + inlineBold(line.slice(2).trim()) + "</li>");
        return;
      }
      if (inList) { out.push("</ul>"); inList = false; }
      out.push("<p>" + inlineBold(line) + "</p>");
    });
    if (inList) out.push("</ul>");
    return out.join("");
  }

  function renderClientWriteupBrief() {
    const briefCard = $("agent-brief-card");
    const batchesCount = ((STATE.workspaceDetail && STATE.workspaceDetail.batches) || []).length;
    if (briefCard) {
      briefCard.classList.toggle("hidden", batchesCount === 0);
    }
    if (batchesCount === 0) return;

    const bodyEl = $("ag-brief-body");
    const metaPill = $("ag-brief-meta-pill");
    const genBtn = $("ag-btn-brief-generate");
    const editBtn = $("ag-btn-brief-edit");
    const copyBtn = $("ag-btn-brief-copy");
    const toggleBtn = $("ag-btn-brief-toggle");
    const editWrap = $("ag-brief-edit-wrap");
    const statusEl = $("ag-brief-status");
    if (!bodyEl) return;

    const brief = (STATE.workspaceDetail && STATE.workspaceDetail.writeup_brief) || { exists: false };
    const hasBrief = Boolean(brief && brief.exists && brief.text);
    if (briefCard) {
      briefCard.classList.toggle("client-brief-empty", !hasBrief && !STATE.briefEditing);
    }

    if (genBtn && !STATE.briefGenerating) {
      genBtn.textContent = hasBrief ? "Refresh Write-Up" : "Generate Write-Up";
      genBtn.disabled = !STATE.llmReady;
    }
    if (editBtn) editBtn.classList.toggle("hidden", !hasBrief || STATE.briefEditing);
    if (copyBtn) copyBtn.classList.toggle("hidden", !hasBrief);
    if (toggleBtn) {
      toggleBtn.classList.toggle("hidden", !hasBrief);
      toggleBtn.textContent = STATE.briefCollapsed ? "Show" : "Hide";
    }
    if (metaPill) {
      if (hasBrief) {
        const srcTag = brief.source === "cpa_edited"
          ? "CPA Notes"
          : (brief.model ? friendlyModelLabel(brief.model) : "Local AI");
        const datePart = brief.updated_at ? String(brief.updated_at).slice(0, 10) : "";
        metaPill.textContent = datePart ? (srcTag + " \u00b7 " + datePart) : srcTag;
        metaPill.className = "paper-pill ok";
      } else {
        metaPill.textContent = STATE.llmReady ? "Ready to Generate" : "Local AI Off";
        metaPill.className = "paper-pill info";
      }
    }
    if (editWrap) editWrap.classList.toggle("hidden", !STATE.briefEditing);
    if (statusEl && !STATE.briefGenerating && !statusEl.dataset.keep) {
      statusEl.classList.add("hidden");
    }

    if (STATE.briefEditing) {
      bodyEl.classList.add("hidden");
      return;
    }
    if (hasBrief && STATE.briefCollapsed) {
      bodyEl.classList.add("hidden");
      return;
    }
    bodyEl.classList.remove("hidden");
    if (hasBrief) {
      bodyEl.innerHTML = renderBriefMarkdownSafe(brief.text);
    } else {
      bodyEl.innerHTML =
        '<span class="hint">Click <strong>Generate Write-Up</strong> to have your private local AI summarize this client&apos;s statements, tie-outs, uploaded documents, key flags, and next CPA steps.</span>';
    }
  }

  function renderClientSetupHeroCard() {
    const card = $("agent-client-setup-card");
    if (!card) return;
    if (!STATE.activeSlug || !STATE.workspaceDetail) {
      card.classList.add("hidden");
      return;
    }
    const ws = STATE.workspaceDetail.workspace || {};
    const ctx = STATE.workspaceDetail.client_context || {};
    const hasCtx = Boolean((ctx.business_summary || "").trim() || (ctx.industry || ws.industry || "").trim());
    const dismissed = Boolean(STATE.clientSetupDismissed && STATE.clientSetupDismissed[STATE.activeSlug]);
    if (hasCtx || dismissed) {
      card.classList.add("hidden");
      return;
    }
    card.classList.remove("hidden");
    const cname = ws.display_name || STATE.activeSlug;
    if ($("ag-setup-client-name")) $("ag-setup-client-name").textContent = cname;
    STATE.setupHeroMix = ctx.account_mix || STATE.setupHeroMix || "business_only";
    document.querySelectorAll("#ag-setup-mix-pills [data-setup-mix]").forEach((b) => {
      b.classList.toggle("active", b.dataset.setupMix === STATE.setupHeroMix);
    });
    const sumVal = ($("ag-setup-summary") && $("ag-setup-summary").value) || "";
    renderAiAssumptionPreview($("ag-setup-assumption-preview"), cname, STATE.setupHeroMix, "", sumVal);
  }

  async function refreshAgentWorkspace() {
    if (!STATE.activeSlug || !STATE.workspaceDetail) return;
    renderClientSetupHeroCard();
    renderClientWriteupBrief();
    const d = STATE.workspaceDetail;
    const w = d.workspace || {};
    const c = d.counts || {};
    const bas = d.bank_accounts || [];

    // Populate agent bank account dropdown (Auto-detect first so mixed folders route cleanly)
    const sel = $("ag-bank-account");
    if (sel) {
      const prevVal = sel.value || "auto";
      const optsHtml =
        '<option value="auto">Auto-detect account (Recommended — sorts Checking &amp; Credit Cards)</option>' +
        bas.map((b) => '<option value="' + esc(b.id) + '">' + esc(b.account_code + " · " + (b.institution || b.account_name || b.kind) + (b.last4 ? " (••" + b.last4 + ")" : "")) + "</option>").join("");
      sel.innerHTML = optsHtml;
      if (Array.from(sel.options).some((o) => o.value === prevVal)) {
        sel.value = prevVal;
      } else {
        sel.value = "auto";
      }
    }

    const ty = String(w.tax_year || 2026);
    $("ag-report-year").value = ty === "2025" ? "2025" : "2026";
    $("ag-report-heading").textContent =
      (w.display_name || STATE.activeSlug) + (AGENT_REPORT === "documents" ? " — Documents Vault" : " — Live Reports");
    updateDocumentCountBadges(d.documents_count != null ? d.documents_count : (d.batches || []).length);

    // Update 4-step progress strip & honest tie-out pill
    const firmRow = STATE.workspaces.find((x) => x.slug === STATE.activeSlug) || {};
    const batchList = d.batches || [];
    const batches = batchList.length;
    let tiedCount = 0;
    let varianceCount = 0;
    let previewCount = 0;
    batchList.forEach((b) => {
      const hasOpen = b.opening_cents != null || b.opening_balance_cents != null;
      const hasClose = b.closing_cents != null || b.closing_balance_cents != null;
      if (!hasOpen || !hasClose) {
        previewCount += 1;
      } else if (Number(b.variance_cents) === 0) {
        tiedCount += 1;
      } else {
        varianceCount += 1;
      }
    });

    const tiePill = $("agent-tieout-pill");
    if (tiePill) {
      if (batches === 0) {
        tiePill.className = "paper-pill info";
        tiePill.textContent = "Ready to Import";
      } else if (varianceCount > 0) {
        tiePill.className = "paper-pill warn";
        tiePill.textContent = "Tie-Out Variance";
      } else if (previewCount > 0) {
        tiePill.className = "paper-pill info";
        tiePill.textContent = "Preview Mode";
      } else {
        tiePill.className = "paper-pill ok";
        tiePill.textContent = "Exact $0.00 Tie-Out";
      }
    }

    const needs = firmRow.needs_review_count || 0;
    const unrec = firmRow.unreconciled_batches_count || 0;
    const w9Miss = firmRow.missing_w9_1099_count || 0;

    let step1Sub = "Drop CSV or PDF";
    if (batches > 0) {
      const untiedCount = varianceCount + previewCount;
      if (tiedCount > 0 && untiedCount > 0) {
        step1Sub = tiedCount + " tied out · " + untiedCount + " needs tie-out";
      } else if (varianceCount > 0) {
        step1Sub = varianceCount + (varianceCount === 1 ? " statement needs tie-out" : " statements need tie-out");
      } else if (previewCount > 0) {
        step1Sub = previewCount + (previewCount === 1 ? " preview imported" : " previews imported");
      } else {
        step1Sub = tiedCount + (tiedCount === 1 ? " statement tied out" : " statements tied out");
      }
    }
    $("ag-step-1").className = "agent-step agent-step-clickable " + (tiedCount > 0 && varianceCount === 0 && previewCount === 0 ? "done" : "active");
    $("ag-step-1-sub").textContent = step1Sub;
    // Smart Auto-Compact Upload Chute: giant dropzone at 0 statements, sleek 1-line bar once files are loaded
    const impCard = $("agent-import-card");
    if (impCard) {
      impCard.classList.remove("hidden");
      const shouldCompact = batches > 0 && !STATE.chuteExpandedManual;
      impCard.classList.toggle("chute-compact", shouldCompact);
      const closeImpEl = $("ag-btn-close-import");
      if (closeImpEl) closeImpEl.textContent = shouldCompact ? "Expand" : "Compact";
    }
    $("ag-step-2").className = "agent-step agent-step-clickable " + (needs === 0 && batches > 0 ? "done" : (needs > 0 ? "active" : ""));
    $("ag-step-2-sub").textContent = needs === 0 ? "All reviewed" : needs + " txns left";
    $("ag-step-3").className = "agent-step agent-step-clickable " + (unrec === 0 && batches > 0 ? "done" : "");
    $("ag-step-3-sub").textContent = unrec === 0 ? "Reconciled" : unrec + " batches open";
    $("ag-step-4").className = "agent-step agent-step-clickable " + (needs === 0 && unrec === 0 && batches > 0 ? "done" : "");
    $("ag-step-4-sub").textContent = w9Miss > 0 ? w9Miss + " W-9 missing" : "Ready to export";
    $("ag-w9-pill").textContent = w9Miss > 0 ? w9Miss + " Missing W-9" : "W-9s Complete";
    $("ag-w9-pill").className = "paper-pill " + (w9Miss > 0 ? "warn" : "ok");
    const binderBtn = $("ag-btn-build-packet");
    if (binderBtn) {
      binderBtn.className = (needs === 0 && unrec === 0 && batches > 0) ? "btn-pop" : "btn-pop-emerald";
    }

    // Fetch needs_review queue for plain-English decision cards
    try {
      const qData = await api("/api/smb/review-queue?slug=" + encodeURIComponent(STATE.activeSlug) + "&status=needs_review");
      STATE.queueData = qData;
      renderAgentDecisions(qData);
    } catch (_err) {
      // Non-fatal
    }
    await refreshAgentReport();
  }

  function _syncVersionLabels() {
    const ver = STATE.appVersion ? ("v" + STATE.appVersion) : "";
    const prefVer = $("pref-app-version");
    if (prefVer && ver) prefVer.textContent = ver;
    const menuBtn = $("btn-check-updates");
    if (menuBtn && ver && !menuBtn.disabled) {
      menuBtn.textContent = "Check for Updates (" + ver + ")";
    }
  }

  function applyTextSize(size, opts) {
    const clean = (size === "large" || size === "xlarge") ? size : "normal";
    document.documentElement.classList.toggle("text-size-large", clean === "large");
    document.documentElement.classList.toggle("text-size-xlarge", clean === "xlarge");
    document.body.classList.remove("text-size-large", "text-size-xlarge");
    if ($("pref-text-size")) $("pref-text-size").value = clean;
    try {
      localStorage.setItem("local_cpa_text_size", clean);
    } catch (_e) {}
    if (opts && opts.persist) {
      api("/api/preferences", { text_size: clean })
        .then((saved) => {
          if (saved && typeof saved === "object") {
            STATE.preferences = Object.assign({}, STATE.preferences, saved);
          }
        })
        .catch(() => {});
    }
  }

  function applyTheme(theme) {
    const isDark = theme !== "light";
    document.body.classList.toggle("theme-dark", isDark);
    document.documentElement.setAttribute("data-theme", isDark ? "dark" : "light");
    const tbtn = $("btn-toggle-theme");
    if (tbtn) {
      const label = isDark ? "Switch to Light Mode" : "Switch to Dark Mode";
      tbtn.setAttribute("aria-label", label);
      tbtn.title = label;
      tbtn.setAttribute("aria-pressed", isDark ? "true" : "false");
    }
    try {
      localStorage.setItem("local_cpa_theme", isDark ? "dark" : "light");
    } catch (_e) {
      // Ignore storage errors
    }
  }

  function bindAgentEvents() {
    let savedTheme = "dark";
    try {
      savedTheme = localStorage.getItem("local_cpa_theme") || "dark";
    } catch (_e) {
      savedTheme = "dark";
    }
    applyTheme(savedTheme);
    if (typeof MutationObserver === "function") {
      const themeObs = new MutationObserver(() => {
        const attr = document.documentElement.getAttribute("data-theme");
        if (attr === "light" || attr === "dark") {
          const wantDark = attr === "dark";
          if (document.body.classList.contains("theme-dark") !== wantDark) {
            document.body.classList.toggle("theme-dark", wantDark);
            const tbtn = $("btn-toggle-theme");
            if (tbtn) {
              const label = wantDark ? "Switch to Light Mode" : "Switch to Dark Mode";
              tbtn.setAttribute("aria-label", label);
              tbtn.title = label;
              tbtn.setAttribute("aria-pressed", wantDark ? "true" : "false");
            }
          }
        }
      });
      themeObs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    }
    try {
      applyTextSize(localStorage.getItem("local_cpa_text_size") || "normal");
    } catch (_e) {
      applyTextSize("normal");
    }
    const textSizeSel = $("pref-text-size");
    if (textSizeSel) {
      textSizeSel.addEventListener("change", () => applyTextSize(textSizeSel.value, { persist: true }));
    }
    const themeBtn = $("btn-toggle-theme");
    if (themeBtn) {
      themeBtn.addEventListener("click", () => {
        applyTheme(document.body.classList.contains("theme-dark") ? "light" : "dark");
      });
    }

    const toggleBtn = $("btn-toggle-view-mode");
    if (toggleBtn) {
      toggleBtn.addEventListener("click", () => {
        setViewMode(AGENT_VIEW_MODE === "agent" ? "classic" : "agent");
      });
    }
    const backWsBtn = $("btn-back-to-workspace");
    if (backWsBtn) {
      backWsBtn.addEventListener("click", () => setViewMode("agent"));
    }
    const topbarMenu = $("topbar-menu");
    if (topbarMenu) {
      topbarMenu.addEventListener("toggle", () => {
        const pop = topbarMenu.querySelector(".topbar-menu-pop");
        if (!pop) return;
        pop.classList.toggle(
          "align-left",
          topbarMenu.open && topbarMenu.getBoundingClientRect().right < 185
        );
      });
      topbarMenu.addEventListener("click", (e) => {
        if (e.target && e.target.closest("button")) {
          topbarMenu.removeAttribute("open");
        }
      });
      document.addEventListener("click", (e) => {
        if (topbarMenu.hasAttribute("open") && !topbarMenu.contains(e.target)) {
          topbarMenu.removeAttribute("open");
        }
      });
      document.addEventListener("keydown", (e) => {
        if (e.key === "Escape" && topbarMenu.hasAttribute("open")) {
          topbarMenu.removeAttribute("open");
          const summary = topbarMenu.querySelector("summary");
          if (summary) summary.focus();
        }
      });
    }
    const newClientBtn = $("agent-btn-new-client");
    if (newClientBtn) {
      newClientBtn.addEventListener("click", () => {
        setInlineError("nc-error", "");
        if (!($("nc-slug") && $("nc-slug").value.trim())) {
          STATE.ncSlugTouched = false;
        }
        openModal("modal-new-client");
        const nameInp = $("nc-name");
        if (nameInp) nameInp.focus();
      });
    }
    const toggleImpBtn = $("ag-btn-toggle-import");
    const closeImpBtn = $("ag-btn-close-import");
    const impCardEl = $("agent-import-card");
    if (toggleImpBtn && impCardEl) {
      toggleImpBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        STATE.agentDecisionsExpanded = false;
        _syncDecisionsExpandedUI();
        STATE.chuteExpandedManual = true;
        impCardEl.classList.remove("hidden", "chute-compact");
        if (closeImpBtn) closeImpBtn.textContent = "Compact";
        if (typeof impCardEl.scrollIntoView === "function") {
          impCardEl.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
      });
    }
    if (closeImpBtn && impCardEl) {
      closeImpBtn.addEventListener("click", () => {
        const isComp = impCardEl.classList.contains("chute-compact");
        STATE.chuteExpandedManual = isComp;
        impCardEl.classList.toggle("chute-compact", !isComp);
        closeImpBtn.textContent = isComp ? "Compact" : "Expand";
      });
    }

    // Inline Front-and-Center Client Setup Hero actions
    const mixPills = $("ag-setup-mix-pills");
    if (mixPills) {
      mixPills.addEventListener("click", (e) => {
        const b = e.target.closest("button[data-setup-mix]");
        if (!b) return;
        STATE.setupHeroMix = b.dataset.setupMix || "business_only";
        mixPills.querySelectorAll("button[data-setup-mix]").forEach((x) => {
          x.classList.toggle("active", x === b);
        });
        const cname = (STATE.workspaceDetail && STATE.workspaceDetail.workspace && STATE.workspaceDetail.workspace.display_name) || STATE.activeSlug;
        renderAiAssumptionPreview($("ag-setup-assumption-preview"), cname, STATE.setupHeroMix, "", ($("ag-setup-summary") && $("ag-setup-summary").value) || "");
      });
    }
    const heroSum = $("ag-setup-summary");
    if (heroSum) {
      heroSum.addEventListener("input", () => {
        const cname = (STATE.workspaceDetail && STATE.workspaceDetail.workspace && STATE.workspaceDetail.workspace.display_name) || STATE.activeSlug;
        renderAiAssumptionPreview($("ag-setup-assumption-preview"), cname, STATE.setupHeroMix, "", heroSum.value);
      });
    }
    async function openVoiceInstallInSetup() {
      if ($("modal-preferences") && !$("modal-preferences").classList.contains("hidden")) {
        closeModal("modal-preferences", { skipRestoreFocus: true, preserveReturnFocus: true });
      }
      const setupPromise = openSetupModal("local", { showInstaller: true });
      const revealVoiceDetails = () => {
        STATE.setupShowInstaller = true;
        renderSetupActiveConnectionCard();
        const vDet = $("setup-voice-details");
        if (vDet) {
          vDet.open = true;
          if (typeof vDet.scrollIntoView === "function") {
            vDet.scrollIntoView({ behavior: "smooth", block: "nearest" });
          }
        }
      };
      revealVoiceDetails();
      setTimeout(revealVoiceDetails, 80);
      await setupPromise;
      revealVoiceDetails();
    }

    const heroSkip = $("ag-btn-setup-skip");
    if (heroSkip) {
      heroSkip.addEventListener("click", () => {
        if (STATE.activeSlug) STATE.clientSetupDismissed[STATE.activeSlug] = true;
        renderClientSetupHeroCard();
        if (STATE.queueData) renderAgentDecisions(STATE.queueData);
      });
    }
    const heroVoiceBtn = $("ag-btn-setup-voice-install");
    if (heroVoiceBtn) {
      heroVoiceBtn.addEventListener("click", () => {
        openVoiceInstallInSetup();
      });
    }
    const heroSave = $("ag-btn-setup-save");
    if (heroSave) {
      heroSave.addEventListener("click", async () => {
        if (!STATE.activeSlug) return;
        const stBox = $("ag-setup-status");
        const rawNote = ($("ag-setup-summary") && $("ag-setup-summary").value.trim()) || "";
        const cname = (STATE.workspaceDetail && STATE.workspaceDetail.workspace && STATE.workspaceDetail.workspace.display_name) || STATE.activeSlug;
        heroSave.disabled = true;
        heroSave.textContent = rawNote ? "Reading note & saving…" : "Saving…";
        try {
          let finalMix = STATE.setupHeroMix || "business_only";
          let finalInd = "";
          let finalSum = rawNote;
          let flippedStrict = null;
          let explain = "";
          if (rawNote) {
            const parsed = await api("/api/smb/client-context/parse-note", {
              ramble_text: rawNote,
              client_name: cname,
              base_url: STATE.llmReady ? ($("classify-llm-url").value || $("llm-url").value).trim() : "",
              model: STATE.llmReady ? ($("classify-llm-model").value || $("llm-model").value).trim() : "",
              allow_private_lan: Boolean($("classify-allow-lan") && $("classify-allow-lan").checked),
            });
            if (parsed.account_mix && STATE.setupHeroMix === "business_only") finalMix = parsed.account_mix;
            if (parsed.industry) finalInd = parsed.industry;
            if (parsed.business_summary) finalSum = parsed.business_summary;
            if (parsed.ai_strictness) flippedStrict = parsed.ai_strictness;
            explain = parsed.changes_explained || "";
          }
          const savedCtx = await api("/api/smb/client-context", {
            slug: STATE.activeSlug,
            account_mix: finalMix,
            industry: finalInd,
            business_summary: finalSum || ("Configured as " + finalMix.replace("_", " ") + " account."),
          });
          if (flippedStrict) {
            STATE.preferences = await api("/api/preferences", { ai_strictness: flippedStrict });
          }
          if (STATE.workspaceDetail) STATE.workspaceDetail.client_context = savedCtx;
          if (stBox) stBox.classList.add("hidden");
          renderClientSetupHeroCard();
          if (STATE.queueData) renderAgentDecisions(STATE.queueData);
          showBanner(
            "Saved client context (" + finalMix.replace("_", " ") + ")" + (explain ? (" — " + explain) : "") + ".",
            "ok"
          );
        } catch (err) {
          if (stBox) {
            stBox.className = "banner banner-err mt-10";
            stBox.textContent = "Could not save context: " + err.message;
            stBox.classList.remove("hidden");
          }
        } finally {
          heroSave.disabled = false;
          heroSave.textContent = "Auto-Configure & Save Context";
        }
      });
    }

    // Client Write-Up Brief actions (Generate / Refresh / Edit / Save / Copy / Hide)
    const briefGenBtn = $("ag-btn-brief-generate");
    const briefEditBtn = $("ag-btn-brief-edit");
    const briefCopyBtn = $("ag-btn-brief-copy");
    const briefToggleBtn = $("ag-btn-brief-toggle");
    const briefSaveBtn = $("ag-btn-brief-save");
    const briefCancelBtn = $("ag-btn-brief-cancel");

    if (briefGenBtn) {
      briefGenBtn.addEventListener("click", async () => {
        if (!STATE.activeSlug || STATE.briefGenerating) return;
        const stEl = $("ag-brief-status");
        STATE.briefGenerating = true;
        STATE.briefCollapsed = false;
        STATE.briefEditing = false;
        briefGenBtn.disabled = true;
        briefGenBtn.textContent = "Writing brief…";
        if (stEl) {
          stEl.className = "banner banner-info mt-10";
          stEl.textContent = "Reading verified accounts, tie-outs, documents, and pending payees with your local AI…";
          stEl.classList.remove("hidden");
        }
        try {
          const reqSlug = STATE.activeSlug;
          const res = await api("/api/smb/writeup-brief/generate", {
            slug: reqSlug,
            base_url: ($("classify-llm-url").value || $("llm-url").value).trim(),
            model: ($("classify-llm-model").value || $("llm-model").value).trim(),
            allow_private_lan: Boolean($("classify-allow-lan") && $("classify-allow-lan").checked),
          });
          if (STATE.activeSlug === reqSlug && STATE.workspaceDetail) {
            STATE.workspaceDetail.writeup_brief = res;
          }
          if (stEl) stEl.classList.add("hidden");
        } catch (err) {
          if (stEl) {
            stEl.className = "banner banner-err mt-10";
            stEl.textContent = "Could not generate write-up: " + err.message;
            stEl.classList.remove("hidden");
          }
        } finally {
          STATE.briefGenerating = false;
          renderClientWriteupBrief();
        }
      });
    }
    if (briefEditBtn) {
      briefEditBtn.addEventListener("click", () => {
        const brief = (STATE.workspaceDetail && STATE.workspaceDetail.writeup_brief) || {};
        if ($("ag-brief-textarea")) $("ag-brief-textarea").value = brief.text || "";
        STATE.briefEditing = true;
        STATE.briefCollapsed = false;
        renderClientWriteupBrief();
        if ($("ag-brief-textarea")) $("ag-brief-textarea").focus();
      });
    }
    if (briefCancelBtn) {
      briefCancelBtn.addEventListener("click", () => {
        STATE.briefEditing = false;
        renderClientWriteupBrief();
      });
    }
    if (briefSaveBtn) {
      briefSaveBtn.addEventListener("click", async () => {
        if (!STATE.activeSlug) return;
        const txt = ($("ag-brief-textarea") && $("ag-brief-textarea").value) || "";
        briefSaveBtn.disabled = true;
        try {
          const saved = await api("/api/smb/writeup-brief/save", { slug: STATE.activeSlug, text: txt });
          if (STATE.workspaceDetail) STATE.workspaceDetail.writeup_brief = saved;
          STATE.briefEditing = false;
          renderClientWriteupBrief();
        } catch (err) {
          const stEl = $("ag-brief-status");
          if (stEl) {
            stEl.className = "banner banner-err mt-10";
            stEl.textContent = "Save failed: " + err.message;
            stEl.classList.remove("hidden");
          }
        } finally {
          briefSaveBtn.disabled = false;
        }
      });
    }
    if (briefCopyBtn) {
      briefCopyBtn.addEventListener("click", async () => {
        const brief = (STATE.workspaceDetail && STATE.workspaceDetail.writeup_brief) || {};
        if (!brief.text) return;
        const ok = await copyTextToClipboard(brief.text);
        const orig = briefCopyBtn.textContent;
        briefCopyBtn.textContent = ok ? "Copied!" : "Copy failed";
        setTimeout(() => { briefCopyBtn.textContent = orig; }, 1400);
      });
    }
    if (briefToggleBtn) {
      briefToggleBtn.addEventListener("click", () => {
        STATE.briefCollapsed = !STATE.briefCollapsed;
        renderClientWriteupBrief();
      });
    }

    // Make all 4 top workflow step cards clickable navigation shortcuts
    function bindStepCard(stepId, handler) {
      const el = $(stepId);
      if (!el) return;
      el.addEventListener("click", (e) => {
        if (e.target && e.target.closest("button")) return;
        handler();
      });
      el.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          handler();
        }
      });
    }
    bindStepCard("ag-step-1", () => {
      STATE.agentDecisionsExpanded = false;
      _syncDecisionsExpandedUI();
      STATE.chuteExpandedManual = true;
      if (impCardEl) impCardEl.classList.remove("hidden", "chute-compact");
      if (closeImpBtn) closeImpBtn.textContent = "Compact";
      const docTab = $("ag-tab-documents");
      if (docTab) docTab.click();
      if (impCardEl && typeof impCardEl.scrollIntoView === "function") {
        impCardEl.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    });
    bindStepCard("ag-step-2", () => {
      STATE.agentDecisionsExpanded = !STATE.agentDecisionsExpanded;
      if (STATE.agentDecisionsExpanded) STATE.agentDecisionLimit = Math.max(50, STATE.agentDecisionLimit || 50);
      _syncDecisionsExpandedUI();
      if (STATE.queueData) renderAgentDecisions(STATE.queueData);
      const decCard = $("agent-decisions-card");
      if (decCard && typeof decCard.scrollIntoView === "function") {
        decCard.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    });
    bindStepCard("ag-step-3", () => {
      setViewMode("classic");
      switchTab("reconcile");
    });
    bindStepCard("ag-step-4", () => {
      STATE.agentDecisionsExpanded = false;
      _syncDecisionsExpandedUI();
      const agGridEl = $("agent-grid");
      if (agGridEl) agGridEl.classList.remove("reports-collapsed");
      const expandRepBtn = $("ag-btn-expand-reports");
      if (expandRepBtn) expandRepBtn.classList.add("hidden");
      const rightPane = $("agent-right-pane");
      if (rightPane) rightPane.classList.remove("hidden");
      const targetCard = $("agent-binder-card") || rightPane;
      if (targetCard) {
        targetCard.classList.remove("hidden");
        if (typeof targetCard.scrollIntoView === "function") {
          targetCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
      }
    });

    // Expand / Compact toggles in Decisions header
    const expDecBtn = $("ag-btn-expand-decisions");
    if (expDecBtn) {
      expDecBtn.addEventListener("click", () => {
        STATE.agentDecisionsExpanded = !STATE.agentDecisionsExpanded;
        if (STATE.agentDecisionsExpanded) STATE.agentDecisionLimit = Math.max(50, STATE.agentDecisionLimit || 50);
        _syncDecisionsExpandedUI();
        if (STATE.queueData) renderAgentDecisions(STATE.queueData);
      });
    }
    const cmpDecBtn = $("ag-btn-compact-toggle");
    if (cmpDecBtn) {
      cmpDecBtn.addEventListener("click", () => {
        STATE.agentDecisionCompact = !STATE.agentDecisionCompact;
        _syncDecisionsExpandedUI();
        if (STATE.queueData) renderAgentDecisions(STATE.queueData);
      });
    }

    // Batch-approve selection & action controls
    const btnSelHigh = $("ag-btn-select-high-conf");
    if (btnSelHigh) {
      btnSelHigh.addEventListener("click", () => {
        const shown = STATE._lastShownDecisions || [];
        shown.forEach((x) => {
          if (x.g.confidence != null && Number(x.g.confidence) >= 0.9) {
            STATE.agentSelectedIdx.add(x.origIdx);
          }
        });
        if (STATE.queueData) renderAgentDecisions(STATE.queueData);
      });
    }
    const btnSelAll = $("ag-btn-select-all");
    if (btnSelAll) {
      btnSelAll.addEventListener("click", () => {
        const decListEl = $("ag-decision-list");
        const shown = STATE._lastShownDecisions || [];
        shown.forEach((x) => {
          const g = x.g;
          if (!g) return;
          const cardEl = decListEl ? decListEl.querySelector('.decision-card[data-ag-idx="' + x.origIdx + '"]') : null;
          const selEl = cardEl ? cardEl.querySelector(".ag-acct-select") : null;
          const chosenAcct = selEl ? selEl.value : (g.suggested_account_code || "");
          const flagsJoined = (g.guardrail_flags || []).join(" ").toLowerCase();
          const isTransfer = g.paired_count > 0 || flagsJoined.includes("transfer") || flagsJoined.includes("card_payment");
          const isDraw = chosenAcct === "3200" || chosenAcct === "3100" || (!chosenAcct && (flagsJoined.includes("owner_draw") || flagsJoined.includes("commingled")));
          if (isTransfer || isDraw || Boolean(chosenAcct)) {
            STATE.agentSelectedIdx.add(x.origIdx);
          }
        });
        if (STATE.queueData) renderAgentDecisions(STATE.queueData);
      });
    }
    const btnSelNone = $("ag-btn-select-none");
    if (btnSelNone) {
      btnSelNone.addEventListener("click", () => {
        STATE.agentSelectedIdx = new Set();
        if (STATE.queueData) renderAgentDecisions(STATE.queueData);
      });
    }
    const btnApproveSel = $("ag-btn-approve-selected");
    if (btnApproveSel) {
      btnApproveSel.addEventListener("click", async () => {
        if (!STATE.activeSlug || !STATE.agentSelectedIdx || STATE.agentSelectedIdx.size === 0) return;
        const groups = (STATE.queueData && STATE.queueData.groups) || [];
        const decListEl = $("ag-decision-list");
        const items = [];
        Array.from(STATE.agentSelectedIdx).forEach((idx) => {
          const g = groups[idx];
          if (!g) return;
          const cardEl = decListEl ? decListEl.querySelector('.decision-card[data-ag-idx="' + idx + '"]') : null;
          const selEl = cardEl ? cardEl.querySelector(".ag-acct-select") : null;
          const chosenAcct = selEl ? selEl.value : (g.suggested_account_code || "");
          const flagsJoined = (g.guardrail_flags || []).join(" ").toLowerCase();
          const txns = g.transactions || [];
          const tids = txns.map((t) => t.bank_txn_id);
          if (g.paired_count > 0 || flagsJoined.includes("transfer") || flagsJoined.includes("card_payment")) {
            items.push({
              action: "transfer",
              transactions: txns.filter((t) => t.status !== "posted").map((t) => ({
                bank_txn_id: t.bank_txn_id,
                paired_bank_txn_id: t.paired_bank_txn_id || null,
              })),
            });
          } else if (chosenAcct === "3200" || chosenAcct === "3100" || (!chosenAcct && (flagsJoined.includes("owner_draw") || flagsJoined.includes("commingled")))) {
            items.push({ action: "owner_draw", bank_txn_ids: tids });
          } else if (chosenAcct) {
            items.push({ action: "approve", bank_txn_ids: tids, target_account_code: chosenAcct });
          }
        });
        const banner = $("ag-decision-banner");
        if (!items.length) {
          if (banner) {
            banner.className = "banner banner-err mb-10";
            banner.textContent = "None of the selected payees have a category chosen yet.";
          }
          return;
        }
        btnApproveSel.disabled = true;
        btnApproveSel.textContent = "Approving...";
        try {
          const res = await api("/api/smb/review/approve-batch", {
            slug: STATE.activeSlug,
            items,
            actor: (STATE.preferences && STATE.preferences.default_preparer) || currentReviewActor(),
          });
          STATE.agentSelectedIdx = new Set();
          if (banner) {
            banner.className = "banner banner-ok mb-10";
            banner.textContent =
              "Batch-approved " + (res.approved_groups || 0) + " payee group(s) (" +
              (res.approved_txns || 0) + " txns) \u2014 ready to post." +
              ((res.errors && res.errors.length) ? (" (" + res.errors.length + " skipped: " + res.errors[0] + ")") : "");
          }
          await selectWorkspace(STATE.activeSlug);
        } catch (err) {
          if (banner) {
            banner.className = "banner banner-err mb-10";
            banner.textContent = "Batch approve error: " + err.message;
          }
        } finally {
          if (STATE.queueData) renderAgentDecisions(STATE.queueData);
        }
      });
    }

    // Preferences & Client Context modal wiring
    async function openPreferencesModal(focusClientCtx) {
      const statusBox = $("pref-status-banner");
      if (statusBox) statusBox.classList.add("hidden");
      try {
        const prefs = await api("/api/preferences");
        STATE.preferences = Object.assign({}, STATE.preferences, prefs || {});
      } catch (_e) {
        /* use cached */
      }
      const pr = STATE.preferences || {};
      if ($("pref-auto-classify")) $("pref-auto-classify").checked = Boolean(pr.auto_classify_on_upload);
      if ($("pref-speed-mode")) $("pref-speed-mode").value = pr.ai_speed_mode || "auto";
      if ($("pref-strictness")) $("pref-strictness").value = pr.ai_strictness || "balanced";
      if ($("pref-upload-sound")) $("pref-upload-sound").checked = pr.upload_sound !== false;
      if ($("pref-preparer")) $("pref-preparer").value = pr.default_preparer || "cpa";
      let savedTextSize = pr.text_size || "";
      if (!savedTextSize) {
        try {
          savedTextSize = localStorage.getItem("local_cpa_text_size") || "normal";
        } catch (_e) {
          savedTextSize = "normal";
        }
      }
      applyTextSize(savedTextSize);
      _syncVersionLabels();

      const ctxSec = $("pref-client-context-section");
      if (ctxSec) {
        if (STATE.activeSlug && STATE.workspaceDetail) {
          ctxSec.classList.remove("hidden");
          const ws = STATE.workspaceDetail.workspace || {};
          const ctx = STATE.workspaceDetail.client_context || {};
          if ($("pref-ctx-client-name")) $("pref-ctx-client-name").textContent = ws.display_name || STATE.activeSlug;
          if ($("ctx-account-mix")) $("ctx-account-mix").value = ctx.account_mix || "business_only";
          if ($("ctx-industry")) $("ctx-industry").value = ctx.industry || ws.industry || "";
          if ($("ctx-business-summary")) $("ctx-business-summary").value = ctx.business_summary || "";
          if ($("pref-delete-slug-hint")) $("pref-delete-slug-hint").textContent = STATE.activeSlug;
          if ($("pref-delete-confirm-slug")) $("pref-delete-confirm-slug").value = "";
          if ($("pref-danger-zone")) $("pref-danger-zone").open = false;
          renderAiAssumptionPreview(
            $("ctx-ai-assumption-preview"),
            ws.display_name || STATE.activeSlug,
            ctx.account_mix || "business_only",
            ctx.industry || ws.industry || "",
            ctx.business_summary || ""
          );
        } else {
          ctxSec.classList.add("hidden");
        }
      }
      openModal("modal-preferences");
      if (focusClientCtx && $("ctx-account-mix")) {
        $("ctx-account-mix").focus();
      }
    }

    const openPrefBtn = $("btn-open-preferences");
    if (openPrefBtn) openPrefBtn.addEventListener("click", () => openPreferencesModal(false));
    const openCtxBtn = $("ag-btn-client-context");
    if (openCtxBtn) openCtxBtn.addEventListener("click", () => openPreferencesModal(true));
    const nudgeCtxBtn = $("ag-btn-context-nudge");
    if (nudgeCtxBtn) {
      nudgeCtxBtn.addEventListener("click", async () => {
        await openPreferencesModal(true);
        if ($("ctx-business-summary")) $("ctx-business-summary").focus();
      });
    }

    // Live "What Local AI assumes" preview listeners in Preferences & New Client modals
    function bindAssumptionLive(boxId, nameGetter, mixId, indId, sumId) {
      const refresh = () => {
        renderAiAssumptionPreview(
          $(boxId),
          nameGetter(),
          $(mixId) ? $(mixId).value : "business_only",
          $(indId) ? $(indId).value : "",
          $(sumId) ? $(sumId).value : ""
        );
      };
      [mixId, indId, sumId].forEach((id) => {
        const el = $(id);
        if (el) {
          el.addEventListener("input", refresh);
          el.addEventListener("change", refresh);
        }
      });
      return refresh;
    }
    bindAssumptionLive(
      "ctx-ai-assumption-preview",
      () => (STATE.workspaceDetail && STATE.workspaceDetail.workspace && STATE.workspaceDetail.workspace.display_name) || STATE.activeSlug,
      "ctx-account-mix",
      "ctx-industry",
      "ctx-business-summary"
    );
    const refreshNcPreview = bindAssumptionLive(
      "nc-ai-assumption-preview",
      () => ($("nc-name") && $("nc-name").value) || "",
      "nc-account-mix",
      "nc-industry",
      "nc-business-summary"
    );
    if ($("nc-name")) $("nc-name").addEventListener("input", refreshNcPreview);
    refreshNcPreview();

    // Voice / Ramble -> Auto-Flip Settings handlers (both Preferences/Client Context & New Client)
    async function runRambleParse({ textElId, mixElId, strictElId, indElId, btnElId, statusElId, previewBoxId, nameGetter }) {
      const txtEl = $(textElId);
      const btn = $(btnElId);
      const stBox = $(statusElId);
      const rawNote = (txtEl && txtEl.value.trim()) || "";
      if (!rawNote) {
        if (stBox) {
          stBox.className = "banner banner-err mb-10";
          stBox.textContent = "Speak or type a quick note about this client first.";
          stBox.classList.remove("hidden");
        }
        return;
      }
      const origLabel = btn ? btn.textContent : "";
      if (btn) {
        btn.disabled = true;
        btn.textContent = "Reading note & flipping settings…";
      }
      try {
        const res = await api("/api/smb/client-context/parse-note", {
          ramble_text: rawNote,
          client_name: nameGetter(),
          base_url: STATE.llmReady ? ($("classify-llm-url").value || $("llm-url").value).trim() : "",
          model: STATE.llmReady ? ($("classify-llm-model").value || $("llm-model").value).trim() : "",
          allow_private_lan: Boolean($("classify-allow-lan") && $("classify-allow-lan").checked),
        });
        if (mixElId && $(mixElId) && res.account_mix) $(mixElId).value = res.account_mix;
        if (strictElId && $(strictElId) && res.ai_strictness) $(strictElId).value = res.ai_strictness;
        if (indElId && $(indElId) && res.industry) $(indElId).value = res.industry;
        if (txtEl && res.business_summary) txtEl.value = res.business_summary;
        renderAiAssumptionPreview(
          $(previewBoxId),
          nameGetter(),
          $(mixElId) ? $(mixElId).value : "business_only",
          $(indElId) ? $(indElId).value : "",
          txtEl ? txtEl.value : ""
        );
        if (stBox) {
          stBox.className = "banner banner-ok mb-10";
          stBox.textContent = "Updated from your note: " + (res.changes_explained || "Applied settings") + " — click Save to lock in.";
          stBox.classList.remove("hidden");
        }
      } catch (err) {
        if (stBox) {
          stBox.className = "banner banner-err mb-10";
          stBox.textContent = "Could not parse note: " + err.message;
          stBox.classList.remove("hidden");
        }
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.textContent = origLabel;
        }
      }
    }

    const btnCtxEnableVoice = $("btn-ctx-enable-voice");
    if (btnCtxEnableVoice) {
      btnCtxEnableVoice.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        openVoiceInstallInSetup();
      });
    }

    const btnCtxParse = $("btn-ctx-parse-ramble");
    if (btnCtxParse) {
      btnCtxParse.addEventListener("click", () => runRambleParse({
        textElId: "ctx-business-summary",
        mixElId: "ctx-account-mix",
        strictElId: "pref-strictness",
        indElId: "ctx-industry",
        btnElId: "btn-ctx-parse-ramble",
        statusElId: "pref-status-banner",
        previewBoxId: "ctx-ai-assumption-preview",
        nameGetter: () => (STATE.workspaceDetail && STATE.workspaceDetail.workspace && STATE.workspaceDetail.workspace.display_name) || STATE.activeSlug,
      }));
    }
    const btnNcParse = $("btn-nc-parse-ramble");
    if (btnNcParse) {
      btnNcParse.addEventListener("click", () => runRambleParse({
        textElId: "nc-business-summary",
        mixElId: "nc-account-mix",
        strictElId: null,
        indElId: "nc-industry",
        btnElId: "btn-nc-parse-ramble",
        statusElId: "nc-error",
        previewBoxId: "nc-ai-assumption-preview",
        nameGetter: () => ($("nc-name") && $("nc-name").value) || "",
      }));
    }

    const savePrefBtn = $("btn-save-preferences");
    if (savePrefBtn) {
      savePrefBtn.addEventListener("click", async () => {
        const statusBox = $("pref-status-banner");
        savePrefBtn.disabled = true;
        try {
          const chosenTextSize = ($("pref-text-size") && $("pref-text-size").value) || "normal";
          const saved = await api("/api/preferences", {
            auto_classify_on_upload: Boolean($("pref-auto-classify") && $("pref-auto-classify").checked),
            ai_speed_mode: ($("pref-speed-mode") && $("pref-speed-mode").value) || "auto",
            ai_strictness: ($("pref-strictness") && $("pref-strictness").value) || "balanced",
            upload_sound: Boolean($("pref-upload-sound") && $("pref-upload-sound").checked),
            default_preparer: ($("pref-preparer") && $("pref-preparer").value.trim()) || "cpa",
            text_size: chosenTextSize,
          });
          STATE.preferences = saved;
          applyTextSize(saved.text_size || chosenTextSize);
          if (STATE.activeSlug && $("pref-client-context-section") && !$("pref-client-context-section").classList.contains("hidden")) {
            const savedCtx = await api("/api/smb/client-context", {
              slug: STATE.activeSlug,
              account_mix: ($("ctx-account-mix") && $("ctx-account-mix").value) || "business_only",
              industry: ($("ctx-industry") && $("ctx-industry").value.trim()) || "",
              business_summary: ($("ctx-business-summary") && $("ctx-business-summary").value.trim()) || "",
            });
            if (STATE.workspaceDetail) STATE.workspaceDetail.client_context = savedCtx;
          }
          if (statusBox) {
            statusBox.className = "banner banner-ok mb-10";
            statusBox.textContent = "Preferences & client context saved locally.";
            statusBox.classList.remove("hidden");
          }
          renderClientSetupHeroCard();
          if (STATE.queueData) renderAgentDecisions(STATE.queueData);
        } catch (err) {
          if (statusBox) {
            statusBox.className = "banner banner-err mb-10";
            statusBox.textContent = "Could not save preferences: " + err.message;
            statusBox.classList.remove("hidden");
          }
        } finally {
          savePrefBtn.disabled = false;
        }
      });
    }

    async function runCheckForUpdates() {
      const prefBtn = $("btn-pref-check-updates");
      const menuBtn = $("btn-check-updates");
      const stEl = $("pref-update-status");
      if (prefBtn && prefBtn.disabled) return;
      if (prefBtn) {
        prefBtn.disabled = true;
        prefBtn.textContent = "Checking\u2026";
      }
      if (menuBtn) {
        menuBtn.disabled = true;
        menuBtn.textContent = "Checking for Updates\u2026";
      }
      if (stEl) {
        stEl.className = "banner banner-info mt-10";
        stEl.textContent = "Checking GitHub Releases for a newer version of LocalCPA\u2026";
        stEl.classList.remove("hidden");
      }
      try {
        const res = await api("/api/check-updates", {});
        if (res && res.current_version) {
          STATE.appVersion = String(res.current_version);
        }
        if (!stEl) return;
        if (res && res.offline) {
          stEl.className = "banner banner-warn mt-10";
          stEl.textContent = res.error || "Offline \u2014 could not reach GitHub Releases. You can check manually anytime on GitHub.";
        } else if (res && res.error) {
          stEl.className = "banner banner-err mt-10";
          stEl.textContent = "Update check failed: " + res.error;
        } else if (res && res.update_available) {
          const curVer = res.current_version || STATE.appVersion || "";
          const latVer = res.latest_version || "";
          const pubDate = res.published_at ? (" \u00b7 Released " + String(res.published_at).slice(0, 10)) : "";
          const summaryTxt = res.summary ? (" \u2014 " + String(res.summary).trim()) : "";
          const relUrl = String(res.release_url || "");
          const safeUrl = /^https:\/\/github\.com\/[^\s"'<>]+$/i.test(relUrl) ? relUrl : "";
          stEl.className = "banner banner-ok mt-10";
          stEl.innerHTML =
            "<strong>Update available: v" + esc(latVer) + "</strong> (installed: v" + esc(curVer) + esc(pubDate) + ")" +
            esc(summaryTxt) +
            (safeUrl ? (' <a href="' + esc(safeUrl) + '" target="_blank" rel="noopener noreferrer">View Release &amp; Download</a>') : "");
        } else {
          const curVer = (res && res.current_version) || STATE.appVersion || "";
          const latVer = (res && res.latest_version) || curVer;
          stEl.className = "banner banner-ok mt-10";
          stEl.textContent = "You\u2019re up to date on LocalCPA v" + curVer + (latVer && latVer !== curVer ? (" (latest: v" + latVer + ")") : "") + ".";
        }
      } catch (err) {
        if (stEl) {
          stEl.className = "banner banner-err mt-10";
          stEl.textContent = "Could not check for updates: " + err.message;
        }
      } finally {
        if (prefBtn) {
          prefBtn.disabled = false;
          prefBtn.textContent = "Check for Updates";
        }
        if (menuBtn) {
          menuBtn.disabled = false;
          menuBtn.textContent = STATE.appVersion ? ("Check for Updates (v" + STATE.appVersion + ")") : "Check for Updates";
        }
        _syncVersionLabels();
      }
    }

    const prefCheckUpdatesBtn = $("btn-pref-check-updates");
    if (prefCheckUpdatesBtn) {
      prefCheckUpdatesBtn.addEventListener("click", () => {
        runCheckForUpdates();
      });
    }
    const menuCheckUpdatesBtn = $("btn-check-updates");
    if (menuCheckUpdatesBtn) {
      menuCheckUpdatesBtn.addEventListener("click", async () => {
        await openPreferencesModal(false);
        const upSec = $("pref-updates-section");
        if (upSec && typeof upSec.scrollIntoView === "function") {
          upSec.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
        runCheckForUpdates();
      });
    }

    const btnDeleteClient = $("btn-delete-client");
    if (btnDeleteClient) {
      btnDeleteClient.addEventListener("click", async () => {
        if (!STATE.activeSlug) return;
        const statusBox = $("pref-status-banner");
        const typed = ($("pref-delete-confirm-slug") && $("pref-delete-confirm-slug").value.trim()) || "";
        if (typed !== STATE.activeSlug) {
          if (statusBox) {
            statusBox.className = "banner banner-err mb-10";
            statusBox.textContent = "Type '" + STATE.activeSlug + "' in the confirmation box first to delete this client.";
            statusBox.classList.remove("hidden");
          }
          return;
        }
        btnDeleteClient.disabled = true;
        try {
          const doomedSlug = STATE.activeSlug;
          await api("/api/smb/workspace/delete", { slug: doomedSlug, confirm_slug: typed });
          try {
            if (localStorage.getItem("local_cpa_active_slug") === doomedSlug) {
              localStorage.removeItem("local_cpa_active_slug");
            }
            if (sessionStorage.getItem("local_cpa_active_slug") === doomedSlug) {
              sessionStorage.removeItem("local_cpa_active_slug");
            }
            if (localStorage.getItem("localcpa.activeSlug") === doomedSlug) {
              localStorage.removeItem("localcpa.activeSlug");
            }
          } catch (_e) {}
          closeModal("modal-preferences");
          STATE.activeSlug = "";
          STATE.workspaceDetail = null;
          STATE.queueData = null;
          await loadFirmOverview();
        } catch (err) {
          if (statusBox) {
            statusBox.className = "banner banner-err mb-10";
            statusBox.textContent = "Delete failed: " + err.message;
            statusBox.classList.remove("hidden");
          }
        } finally {
          btnDeleteClient.disabled = false;
        }
      });
    }

    // Office LAN GPU Server connect / disconnect in Setup & Connections
    function syncSetupLanUI() {
      const pr = STATE.preferences || {};
      const urlInp = $("setup-lan-url");
      const discBtn = $("btn-setup-lan-disconnect");
      if (urlInp && !urlInp.value && pr.lan_server_url) {
        urlInp.value = pr.lan_server_url;
      }
      if (discBtn) discBtn.classList.toggle("hidden", !pr.lan_server_enabled);
    }
    const btnLanConnect = $("btn-setup-lan-connect");
    const btnLanDisconnect = $("btn-setup-lan-disconnect");
    if (btnLanConnect) {
      btnLanConnect.addEventListener("click", async () => {
        const urlInp = $("setup-lan-url");
        const stBox = $("setup-lan-status");
        const rawUrl = (urlInp && urlInp.value.trim()) || "";
        if (!rawUrl) {
          if (stBox) {
            stBox.className = "banner banner-err mt-10";
            stBox.textContent = "Enter your Office LAN GPU server URL (e.g., http://192.168.1.50:18090/v1).";
            stBox.classList.remove("hidden");
          }
          return;
        }
        btnLanConnect.disabled = true;
        btnLanConnect.textContent = "Testing LAN server…";
        try {
          const probe = await api("/api/llms/test-lan", { base_url: rawUrl });
          if (!probe.reachable) {
            throw new Error(probe.error || "Could not reach LAN server at " + probe.base_url);
          }
          const bestM = (probe.models && probe.models[0]) || "";
          const saved = await api("/api/preferences", {
            lan_server_enabled: true,
            lan_server_url: probe.base_url,
            lan_server_model: bestM,
          });
          STATE.preferences = saved;
          if (urlInp) urlInp.value = probe.base_url;
          syncSetupLanUI();
          await detectLlms({ background: false });
          renderSetupActiveConnectionCard();
          if (stBox) {
            stBox.className = "banner banner-ok mt-10";
            stBox.textContent =
              "Connected to Office LAN GPU Server (" + probe.base_url + ")" +
              (bestM ? (" · Model: " + bestM) : "") + ".";
            stBox.classList.remove("hidden");
          }
        } catch (err) {
          if (stBox) {
            stBox.className = "banner banner-err mt-10";
            stBox.textContent = err.message;
            stBox.classList.remove("hidden");
          }
        } finally {
          btnLanConnect.disabled = false;
          btnLanConnect.textContent = "Test & Connect LAN Server";
        }
      });
    }
    if (btnLanDisconnect) {
      btnLanDisconnect.addEventListener("click", async () => {
        const stBox = $("setup-lan-status");
        try {
          STATE.preferences = await api("/api/preferences", { lan_server_enabled: false });
          syncSetupLanUI();
          await detectLlms({ background: false });
          renderSetupActiveConnectionCard();
          if (stBox) {
            stBox.className = "banner banner-info mt-10";
            stBox.textContent = "Disconnected Office LAN GPU server (using loopback AI only).";
            stBox.classList.remove("hidden");
          }
        } catch (err) {
          if (stBox) {
            stBox.className = "banner banner-err mt-10";
            stBox.textContent = err.message;
            stBox.classList.remove("hidden");
          }
        }
      });
    }

    // Dropzone click, keyboard, and drag-and-drop multi-file selection (auto-imports immediately!)
    const dz = $("ag-dropzone");
    const fi = $("ag-file-input");
    const impForm = $("agent-import-form");
    function setAgentImportFiles(fileList) {
      const arr = Array.from(fileList || []).sort((a, b) =>
        (a.name || "").localeCompare(b.name || "", undefined, { numeric: true, sensitivity: "base" })
      );
      STATE.selectedAgentFiles = arr;
      STATE.selectedAgentFile = arr[0] || null;
      const lbl = $("ag-file-label");
      if (lbl) {
        if (!arr.length) {
          lbl.textContent = "Auto-sorts Checking & Cards · $0.00 tie-outs · Auto-files Insurance, Mortgage & Tax docs";
        } else if (arr.length === 1) {
          lbl.textContent = "Selected: " + arr[0].name;
        } else {
          const preview = arr.slice(0, 3).map((f) => f.name).join(", ") + (arr.length > 3 ? " +" + (arr.length - 3) + " more" : "");
          lbl.textContent = "Selected " + arr.length + " files: " + preview;
        }
      }
      const btn = $("ag-btn-import");
      if (btn) {
        btn.textContent = arr.length > 1 ? ("Import " + arr.length + " Statements") : "Import Selected Files";
      }
    }
    function triggerAutoImportIfReady() {
      if (!impForm || !STATE.activeSlug) return;
      const files = STATE.selectedAgentFiles || [];
      if (!files.length) return;
      // Immediately start importing when dropped/picked (zero extra button click needed!)
      impForm.requestSubmit ? impForm.requestSubmit() : impForm.dispatchEvent(new Event("submit", { cancelable: true, bubbles: true }));
    }
    if (dz && fi) {
      dz.addEventListener("click", () => fi.click());
      dz.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          fi.click();
        }
      });
      dz.addEventListener("dragover", (e) => {
        e.preventDefault();
        dz.classList.add("drag-over");
      });
      dz.addEventListener("dragleave", () => dz.classList.remove("drag-over"));
      dz.addEventListener("drop", (e) => {
        e.preventDefault();
        dz.classList.remove("drag-over");
        if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
          setAgentImportFiles(e.dataTransfer.files);
          triggerAutoImportIfReady();
        }
      });
      fi.addEventListener("change", () => {
        if (fi.files && fi.files.length) {
          setAgentImportFiles(fi.files);
          triggerAutoImportIfReady();
        }
      });
    }
    document.addEventListener("click", (e) => {
      const clearBtn = e.target.closest("[data-clear-import-result]");
      if (clearBtn) {
        const box = clearBtn.closest("#ag-import-result, #import-tieout-banner");
        if (box) {
          box.innerHTML = "";
          box.classList.add("hidden");
        }
      }
    });
    // Prevent stray window file drops outside dropzones from navigating native WebView away from 127.0.0.1
    window.addEventListener("dragover", (e) => {
      if (e.dataTransfer && Array.from(e.dataTransfer.types || []).includes("Files")) {
        e.preventDefault();
      }
    });
    window.addEventListener("drop", (e) => {
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length > 0) {
        e.preventDefault();
      }
    });

    // Inline + Add Bank / Card sub-panel inside Guided View import card
    function suggestNextBankCode(kind) {
      const bankAccts = (STATE.workspaceDetail && STATE.workspaceDetail.bank_accounts) || [];
      const glAccts = (STATE.workspaceDetail && STATE.workspaceDetail.accounts) || [];
      const usedBankCodes = new Set(bankAccts.map((b) => String(b.account_code)));
      const acctTypeMap = {};
      glAccts.forEach((a) => { acctTypeMap[String(a.code)] = a.acct_type; });
      const expectedType = kind === "credit_card" ? "LIABILITY" : "ASSET";
      const isFree = (code) => !usedBankCodes.has(code) && (!acctTypeMap[code] || acctTypeMap[code] === expectedType);

      const candidates =
        kind === "credit_card"
          ? ["2110", "2120", "2130", "2140", "2150", "2160", "2170", "2180", "2190"]
          : kind === "savings"
            ? ["1020", "1025", "1030", "1035", "1040", "1015", "1010"]
            : ["1010", "1015", "1020", "1025", "1030", "1035", "1040", "1050"];

      for (const c of candidates) {
        if (isFree(c)) return c;
      }
      let num = kind === "credit_card" ? 2110 : 1010;
      const step = kind === "credit_card" ? 10 : 5;
      while (!isFree(String(num)) && num < 2999) {
        num += step;
      }
      return String(num);
    }

    function syncAgentAddAcctDefaults() {
      const kindEl = $("ag-ba-kind");
      const codeEl = $("ag-ba-code");
      const signEl = $("ag-ba-sign");
      if (!kindEl) return;
      const kind = kindEl.value || "checking";
      if (codeEl) codeEl.value = suggestNextBankCode(kind);
      if (signEl) signEl.value = kind === "credit_card" ? "positive_outflow" : "positive_inflow";
    }

    const btnToggleAddAcct = $("ag-btn-toggle-add-acct");
    const addAcctBox = $("ag-add-acct-box");
    const baKindEl = $("ag-ba-kind");
    const btnSaveAcct = $("ag-btn-save-acct");
    const btnCancelAcct = $("ag-btn-cancel-acct");

    if (btnToggleAddAcct && addAcctBox) {
      btnToggleAddAcct.addEventListener("click", () => {
        const opening = addAcctBox.classList.contains("hidden");
        addAcctBox.classList.toggle("hidden", !opening);
        setInlineError("ag-ba-error", "");
        if (opening) {
          syncAgentAddAcctDefaults();
        }
      });
    }
    if (baKindEl) {
      baKindEl.addEventListener("change", syncAgentAddAcctDefaults);
    }
    if (btnCancelAcct && addAcctBox) {
      btnCancelAcct.addEventListener("click", () => {
        addAcctBox.classList.add("hidden");
        setInlineError("ag-ba-error", "");
      });
    }
    if (addAcctBox && btnSaveAcct) {
      addAcctBox.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          btnSaveAcct.click();
        }
      });
    }
    if (btnSaveAcct && addAcctBox) {
      btnSaveAcct.addEventListener("click", async () => {
        if (!STATE.activeSlug) return;
        setInlineError("ag-ba-error", "");
        const code = ($("ag-ba-code") ? $("ag-ba-code").value : "").trim();
        if (!code) {
          setInlineError("ag-ba-error", "GL Account Code is required (e.g. 1015 or 2110).");
          return;
        }
        const kind = $("ag-ba-kind") ? $("ag-ba-kind").value : "checking";
        const inst = ($("ag-ba-inst") ? $("ag-ba-inst").value : "").trim();
        const last4 = ($("ag-ba-last4") ? $("ag-ba-last4").value : "").trim();
        const sign = $("ag-ba-sign") ? $("ag-ba-sign").value : "positive_inflow";
        btnSaveAcct.disabled = true;
        try {
          const created = await api("/api/smb/bank-accounts", {
            slug: STATE.activeSlug,
            account_code: code,
            institution: inst,
            last4,
            kind,
            sign_convention: sign,
            opening_balance_cents: 0,
          });
          addAcctBox.classList.add("hidden");
          if ($("ag-ba-inst")) $("ag-ba-inst").value = "";
          if ($("ag-ba-last4")) $("ag-ba-last4").value = "";
          await selectWorkspace(STATE.activeSlug);
          const baSel = $("ag-bank-account");
          if (baSel && created && created.id != null) {
            baSel.value = String(created.id);
          }
          showBanner("Added bank/card account " + code + ".", "ok");
        } catch (err) {
          setInlineError("ag-ba-error", err.message);
        } finally {
          btnSaveAcct.disabled = false;
        }
      });
    }

    // Agent CSV/PDF multi-file import submit (auto-routes mixed Checking/Cards by default)
    if (impForm) {
      impForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (!STATE.activeSlug) return;
        const files = (STATE.selectedAgentFiles && STATE.selectedAgentFiles.length)
          ? STATE.selectedAgentFiles
          : (STATE.selectedAgentFile ? [STATE.selectedAgentFile] : (fi && fi.files && fi.files.length ? Array.from(fi.files) : []));
        const resBox = $("ag-import-result");
        if (!files.length) {
          resBox.className = "mt-10 banner banner-err";
          resBox.textContent = "Drop or choose one or more CSV or PDF files first.";
          resBox.classList.remove("hidden");
          return;
        }
        let baId = ($("ag-bank-account") && $("ag-bank-account").value) || "auto";
        const useAutoRoute = baId === "auto";
        const opening = $("ag-opening").value.trim();
        const closing = $("ag-closing").value.trim();

        resBox.className = "mt-10 banner banner-info";
        resBox.textContent = files.length > 1
          ? ("Loading 1 of " + files.length + " files on this computer...")
          : ("Loading " + files[0].name + " on this computer...");
        resBox.classList.remove("hidden");
        try {
          const oCents = opening ? parseDollarsToCents(opening) : null;
          const cCents = closing ? parseDollarsToCents(closing) : null;
          if ((oCents == null) !== (cCents == null)) {
            throw new Error("Enter both Opening and Closing statement balances to verify the $0.00 tie-out, or leave both blank for a quick activity preview.");
          }
          if (files.length > 1 && (oCents != null || cCents != null)) {
            throw new Error("Leave Opening and Closing balances blank when importing multiple files at once (PDFs auto-detect their own balances).");
          }
          if (baId === "__auto_checking__") {
            const createdAcct = await api("/api/smb/bank-accounts", {
              slug: STATE.activeSlug,
              account_code: "1010",
              account_name: "Operating Checking",
              kind: "checking",
              sign_convention: "positive_inflow",
              opening_balance_cents: 0,
            });
            baId = String(createdAcct.id);
          }

          const batchItems = files.map((f) => ({
            filename: f.name,
            status: "pending",
            tied: false,
            rows: 0,
            dups: 0,
            paired: 0,
            routedLabel: "",
            badge: "QUEUED",
            badgeCls: "batch-badge-muted",
            detail: "",
          }));
          renderLiveBatchProgress(resBox, batchItems, 0, { baseClass: "mt-10 banner" });

          for (let idx = 0; idx < files.length; idx++) {
            const f = files[idx];
            const isPdf = (f.name || "").toLowerCase().endsWith(".pdf") || f.type === "application/pdf";
            const isCsv = (f.name || "").toLowerCase().endsWith(".csv") || f.type === "text/csv";
            batchItems[idx].status = "loading";
            batchItems[idx].badge = "LOADING";
            batchItems[idx].badgeCls = "batch-badge-muted";
            batchItems[idx].detail = "Parsing on this computer…";
            renderLiveBatchProgress(resBox, batchItems, idx, { baseClass: "mt-10 banner" });

            if (!isPdf && !isCsv) {
              batchItems[idx] = {
                filename: f.name,
                status: "doc",
                tied: false,
                rows: 0,
                dups: 0,
                paired: 0,
                routedLabel: "",
                badge: "UNSUPPORTED",
                badgeCls: "batch-badge-muted",
                detail: "Only bank/card PDF and CSV statements are imported here. Upload images in Receipts.",
              };
              playChuteSound("skip");
              renderLiveBatchProgress(resBox, batchItems, idx + 1, { baseClass: "mt-10 banner" });
              continue;
            }
            const qs = new URLSearchParams({ slug: STATE.activeSlug, bank_account_id: baId, filename: f.name });
            if (useAutoRoute) qs.set("auto_route", "1");
            qs.set("save_supporting", "1");
            if (files.length === 1 && oCents != null) qs.set("opening_cents", String(oCents));
            if (files.length === 1 && cCents != null) qs.set("closing_cents", String(cCents));
            if (isPdf) {
              appendPdfVisionParams(qs);
            }

            try {
              const buf = await f.arrayBuffer();
              const resp = await fetch((isPdf ? "/api/smb/import-pdf?" : "/api/smb/import-csv?") + qs.toString(), {
                method: "POST",
                headers: {
                  "X-LocalCPA-Token": SESSION_TOKEN,
                  "Content-Type": isPdf ? "application/pdf" : "text/csv",
                },
                body: buf,
              });
              const data = await resp.json();
              if (!resp.ok) throw new Error(data.error || ("HTTP " + resp.status));
              if (data.filed_as_supporting) {
                const tagsSummary = (data.tags || []).length ? " · Tags: " + data.tags.join(", ") : "";
                batchItems[idx] = {
                  filename: f.name,
                  status: "filed",
                  tied: false,
                  rows: 0,
                  dups: 0,
                  paired: 0,
                  routedLabel: data.doc_label || "Documents",
                  badge: "FILED",
                  badgeCls: "batch-badge-info",
                  detail: (data.message || "Filed in Documents") + tagsSummary,
                };
                playChuteSound("ok");
              } else {
                const hasBal = data.opening_balance_cents != null && data.closing_balance_cents != null;
                const tied = Boolean(data.reconciled_tie_out);
                const rowsCnt = Number(data.rows_inserted || 0);
                const dupsCnt = Number(data.cross_batch_duplicates_skipped || 0);
                const pairedCnt = data.transfer_pairing ? Number(data.transfer_pairing.paired_count || 0) : 0;
                const modeTag = data.extraction_mode === "vision_ocr" ? " · Local Vision AI" : "";
                const routedLabel = data.routed_account && data.routed_account.label
                  ? (data.routed_account.label + (data.routed_account.auto_created ? " (new)" : ""))
                  : "";
                batchItems[idx] = {
                  filename: f.name,
                  status: (!tied && hasBal) ? "variance" : "ok",
                  tied,
                  rows: rowsCnt,
                  dups: dupsCnt,
                  paired: pairedCnt,
                  routedLabel,
                  badge: tied ? "TIED $0.00" : (hasBal ? ("VARIANCE " + fmtCents(data.variance_cents)) : "LOADED"),
                  badgeCls: tied ? "batch-badge-ok" : (hasBal ? "batch-badge-warn" : "batch-badge-ok"),
                  detail: rowsCnt + (rowsCnt === 1 ? " transaction" : " transactions") + (dupsCnt ? " (" + dupsCnt + " duplicates skipped)" : "") + modeTag,
                };
                playChuteSound("ok");
              }
            } catch (fileErr) {
              const cls = classifyImportError(fileErr.message);
              batchItems[idx] = {
                filename: f.name,
                status: cls.kind,
                tied: false,
                rows: 0,
                dups: 0,
                paired: 0,
                routedLabel: "",
                badge: cls.badge,
                badgeCls: cls.cls,
                detail: fileErr.message,
              };
              playChuteSound(cls.kind === "doc" ? "skip" : "err");
            }
            renderLiveBatchProgress(resBox, batchItems, idx + 1, { baseClass: "mt-10 banner" });
          }

          const importedTxnsCount = batchItems.reduce((acc, it) => acc + Number((it && it.rows) || 0), 0);
          const willAutoClassify = Boolean(
            importedTxnsCount > 0 &&
            STATE.preferences &&
            STATE.preferences.auto_classify_on_upload &&
            STATE.llmReady &&
            !STATE.activeClassifyController
          );
          renderBatchImportSummary(resBox, batchItems, {
            baseClass: "mt-10 banner",
            autoClassifyRunning: willAutoClassify,
          });
          playChuteSound("done");
          hideBanner();
          if (fi) fi.value = "";
          setAgentImportFiles([]);
          await selectWorkspace(STATE.activeSlug);
          if (willAutoClassify) {
            const autoClsBtn = $("ag-btn-ai-classify");
            if (autoClsBtn && !autoClsBtn.disabled) autoClsBtn.click();
          }
        } catch (err) {
          resBox.className = "mt-10 banner banner-err";
          resBox.textContent = err.message;
          resBox.classList.remove("hidden");
        }
      });
    }

    // Decision filter pills
    const decFilters = $("ag-decision-filters");
    if (decFilters) {
      decFilters.addEventListener("click", (e) => {
        const fbtn = e.target.closest("button[data-ag-filter]");
        if (!fbtn) return;
        STATE.agentDecisionFilter = fbtn.dataset.agFilter || "all";
        STATE.agentDecisionLimit = 12;
        renderAgentDecisions(STATE.queueData);
      });
    }

    // Decision card checkboxes + 1-click actions & expand/table footer buttons
    const decList = $("ag-decision-list");
    if (decList) {
      decList.addEventListener("change", (e) => {
        const chk = e.target.closest("input[data-ag-check]");
        if (!chk) return;
        const idx = Number(chk.dataset.agCheck);
        if (chk.checked) {
          STATE.agentSelectedIdx.add(idx);
        } else {
          STATE.agentSelectedIdx.delete(idx);
        }
        _updateBatchBarUI(STATE._lastShownDecisions || []);
      });
      decList.addEventListener("click", async (e) => {
        const moreBtn = e.target.closest("button[data-ag-more]");
        if (moreBtn) {
          const mode = moreBtn.dataset.agMore;
          if (mode === "25") {
            STATE.agentDecisionLimit = Number(STATE.agentDecisionLimit || 12) + 25;
            renderAgentDecisions(STATE.queueData);
          } else if (mode === "all") {
            STATE.agentDecisionLimit = 99999;
            renderAgentDecisions(STATE.queueData);
          } else if (mode === "collapse") {
            STATE.agentDecisionLimit = 12;
            renderAgentDecisions(STATE.queueData);
          } else if (mode === "classic") {
            setViewMode("classic");
            switchTab("review");
          }
          return;
        }
        const btn = e.target.closest("button[data-ag-act]");
        if (!btn) return;
        const card = btn.closest(".decision-card");
        const idx = Number(card && card.dataset.agIdx);
        const groups = (STATE.queueData && STATE.queueData.groups) || [];
        const g = groups[idx];
        if (!g) return;
        const act = btn.dataset.agAct;
        const sel = card.querySelector(".ag-acct-select");
        const chosenAcct = sel ? sel.value : "";
        const tids = (g.transactions || []).map((t) => t.bank_txn_id);
        const banner = $("ag-decision-banner");
        try {
          if (act === "approve") {
            if (!chosenAcct) {
              banner.className = "banner banner-err mb-10";
              banner.textContent = "Pick a category from the dropdown first.";
              return;
            }
            await api("/api/smb/review/approve", {
              slug: STATE.activeSlug,
              bank_txn_ids: tids,
              target_account_code: chosenAcct,
              actor: currentReviewActor(),
            });
            banner.className = "banner banner-ok mb-10";
            banner.textContent = "Approved " + g.norm_payee + " (" + tids.length + " txn) — ready to post.";
          } else if (act === "draw") {
            await api("/api/smb/review/owner-draw", {
              slug: STATE.activeSlug,
              bank_txn_ids: tids,
              actor: currentReviewActor(),
            });
            banner.className = "banner banner-ok mb-10";
            banner.textContent = "Marked " + g.norm_payee + " as Owner Draw (0% tax impact).";
          } else if (act === "transfer") {
            for (const t of (g.transactions || [])) {
              if (t.status === "posted") continue;
              await api("/api/smb/review/transfer", {
                slug: STATE.activeSlug,
                bank_txn_id: t.bank_txn_id,
                paired_bank_txn_id: t.paired_bank_txn_id || null,
                actor: currentReviewActor(),
              });
            }
            banner.className = "banner banner-ok mb-10";
            banner.textContent = "Marked " + g.norm_payee + " as Account Transfer.";
          } else if (act === "ask") {
            openAskModal(tids, g.norm_payee);
            return;
          }
          await selectWorkspace(STATE.activeSlug);
        } catch (err) {
          banner.className = "banner banner-err mb-10";
          banner.textContent = err.message;
        }
      });
    }

    // Run Local AI Classifier button in Agent pane (with live NDJSON progress bar & elapsed timer)
    const aiClsBtn = $("ag-btn-ai-classify");
    if (aiClsBtn) {
      aiClsBtn.addEventListener("click", async () => {
        if (!STATE.activeSlug) return;
        const banner = $("ag-decision-banner");
        const orig = aiClsBtn.textContent;
        const reqSlug = STATE.activeSlug;
        if (STATE.activeClassifyController) {
          try { STATE.activeClassifyController.abort(); } catch (_e) {}
        }
        const controller = new AbortController();
        STATE.activeClassifyController = controller;

        aiClsBtn.disabled = true;
        const t0 = Date.now();
        let totalGroups = 0;
        let doneGroups = 0;
        let curIndex = 0;
        let curPayee = "";

        const renderClassifyProgress = () => {
          if (STATE.activeSlug !== reqSlug) return;
          const sec = Math.floor((Date.now() - t0) / 1000);
          aiClsBtn.textContent = totalGroups > 0
            ? "Classifying (" + doneGroups + "/" + totalGroups + ")..."
            : "Classifying (" + sec + "s)...";
          banner.className = "banner banner-info mb-10";
          const pct = totalGroups > 0
            ? Math.max(4, Math.min(99, Math.round(((doneGroups + (curIndex > doneGroups ? 0.35 : 0)) / totalGroups) * 100)))
            : 0;
          const label = totalGroups > 0 && curPayee
            ? "Checking payee " + Math.min(curIndex, totalGroups) + " of " + totalGroups + ": " + curPayee + " (" + sec + "s)..."
            : "Starting private local AI on uncovered payees (" + sec + "s)...";
          banner.innerHTML =
            "<div>" + esc(label) + "</div>" +
            '<progress class="setup-progress mt-10" max="100"' + (totalGroups > 0 ? ' value="' + pct + '"' : "") + "></progress>";
        };

        function _modelSizeHint(name) {
          const m = String(name || "").match(/(\d+(?:\.\d+)?)\s*b\b/i);
          return m ? parseFloat(m[1]) : 9;
        }

        function _resolveSpeedTargets() {
          const defUrl = ($("classify-llm-url").value || $("llm-url").value).trim();
          const defModel = ($("classify-llm-model").value || $("llm-model").value).trim();
          const speedMode = (STATE.preferences && STATE.preferences.ai_speed_mode) || "auto";
          const readyEps = (STATE.llmEndpoints || []).filter((ep) => ep && ep.reachable && ep.models && ep.models.length);
          const pool = [];
          readyEps.forEach((ep) => {
            (ep.models || []).forEach((m) => {
              pool.push({ base_url: ep.base_url, model: m, size: _modelSizeHint(m) });
            });
          });
          if (pool.length < 2) {
            return { base_url: defUrl, model: defModel, escalation_base_url: null, escalation_model: null };
          }
          pool.sort((a, b) => a.size - b.size);
          const fastest = pool[0];
          const largest = pool[pool.length - 1];
          if (speedMode === "fast") {
            return { base_url: fastest.base_url, model: fastest.model, escalation_base_url: null, escalation_model: null };
          }
          if (speedMode === "accurate") {
            return { base_url: largest.base_url, model: largest.model, escalation_base_url: null, escalation_model: null };
          }
          return {
            base_url: fastest.base_url,
            model: fastest.model,
            escalation_base_url: largest.base_url,
            escalation_model: largest.model,
          };
        }

        renderClassifyProgress();
        const tickId = setInterval(renderClassifyProgress, 500);
        try {
          const targets = _resolveSpeedTargets();
          const res = await streamSmbClassify(
            {
              slug: reqSlug,
              base_url: targets.base_url,
              model: targets.model,
              strictness: (STATE.preferences && STATE.preferences.ai_strictness) || "balanced",
              escalation_base_url: targets.escalation_base_url,
              escalation_model: targets.escalation_model,
              allow_private_lan: $("classify-allow-lan").checked,
            },
            (ev) => {
              if (STATE.activeSlug !== reqSlug) return;
              if (ev.type === "start") {
                totalGroups = Number(ev.total_groups || 0);
              } else if (ev.type === "group_start") {
                totalGroups = Number(ev.total_groups || totalGroups);
                curIndex = Number(ev.index || curIndex);
                curPayee = String(ev.payee || "");
              } else if (ev.type === "group_done") {
                totalGroups = Number(ev.total_groups || totalGroups);
                doneGroups = Number(ev.index || doneGroups);
              }
              renderClassifyProgress();
            },
            controller.signal
          );
          if (STATE.activeSlug !== reqSlug) return;
          const totalSec = ((Date.now() - t0) / 1000).toFixed(1);
          if ((res.groups_processed || 0) === 0) {
            banner.className = "banner banner-info mb-10";
            banner.textContent = "All payees already have category suggestions. Approve cards below to move them to Post Ready.";
          } else {
            const suggestedN = res.suggested_groups != null
              ? Number(res.suggested_groups)
              : Math.max(0, Number(res.groups_processed || 0) - Number(res.unsure_groups || 0));
            const unsureN = Number(res.unsure_groups || 0);
            banner.className = "banner banner-ok mb-10";
            banner.textContent =
              "Local AI checked " + (res.groups_processed || 0) +
              " payee group(s) (" + (res.rows_updated || 0) + " rows) in " + totalSec + "s: " +
              suggestedN + " categorized & ready to approve" +
              (unsureN > 0 ? (", " + unsureN + " need your call (ambiguous retail/info)") : "") +
              ". Approve cards below to move them into Post Ready.";
            if (suggestedN > 0) {
              STATE.agentDecisionFilter = "suggested";
            }
          }
          if (STATE.activeClassifyController === controller) STATE.activeClassifyController = null;
          await selectWorkspace(STATE.activeSlug);
        } catch (err) {
          if ((err && err.name === "AbortError") || STATE.activeSlug !== reqSlug) return;
          banner.className = "banner banner-err mb-10";
          banner.textContent = "Local AI classifier error: " + err.message;
          aiClsBtn.textContent = orig;
        } finally {
          clearInterval(tickId);
          if (STATE.activeClassifyController === controller) STATE.activeClassifyController = null;
          aiClsBtn.disabled = !STATE.llmReady;
          if (STATE.queueData) renderAgentDecisions(STATE.queueData);
        }
      });
    }

    // Post Ready Entries button in Agent pane
    const postBtn = $("ag-btn-post-ready");
    if (postBtn) {
      postBtn.addEventListener("click", async () => {
        if (!STATE.activeSlug) return;
        const banner = $("ag-decision-banner");
        try {
          const res = await api("/api/smb/post-ready", { slug: STATE.activeSlug });
          banner.className = "banner banner-ok mb-10";
          banner.textContent = "Posted " + res.posted_entries + " verified journal entries (" + res.posted_txns + " bank lines) to the ledger.";
          await selectWorkspace(STATE.activeSlug);
        } catch (err) {
          banner.className = "banner banner-err mb-10";
          banner.textContent = err.message;
        }
      });
    }

    // Build & Download Year-End Binder in Agent pane
    const buildBtn = $("ag-btn-build-packet");
    const dlBtn = $("ag-btn-download-packet");
    if (buildBtn) {
      buildBtn.addEventListener("click", async () => {
        if (!STATE.activeSlug) return;
        const ty = Number($("ag-report-year").value || "2026");
        const box = $("ag-packet-result");
        box.className = "mt-10 banner banner-info";
        box.textContent = "Building verified year-end binder...";
        try {
          const res = await api("/api/smb/packet", { slug: STATE.activeSlug, tax_year: ty });
          $("packet-year").value = String(ty);
          box.className = "mt-10 banner banner-ok";
          box.textContent = "Built " + res.file_count + " workpapers (" + formatByteSize(res.byte_size) + ") · Verification ID: " + String(res.packet_sha256 || "").slice(0, 16);
          if (dlBtn) dlBtn.classList.remove("hidden");
        } catch (err) {
          box.className = "mt-10 banner banner-err";
          box.textContent = err.message;
        }
      });
    }
    if (dlBtn) {
      dlBtn.addEventListener("click", () => downloadPacket());
    }
    const agXlsxBtn = $("ag-btn-download-xlsx");
    if (agXlsxBtn) {
      agXlsxBtn.addEventListener("click", () => downloadWorkpapersXlsx($("ag-report-year") && $("ag-report-year").value));
    }

    // Right-Pane Live Report Tabs
    const rTabs = $("ag-report-tabs");
    if (rTabs) {
      rTabs.addEventListener("click", async (e) => {
        const btn = e.target.closest("button[data-ag-report]");
        if (!btn) return;
        AGENT_REPORT = btn.dataset.agReport;
        rTabs.querySelectorAll("button[data-ag-report]").forEach((b) => b.classList.toggle("active", b === btn));
        await refreshAgentReport();
      });
    }
    if ($("ag-report-year")) {
      $("ag-report-year").addEventListener("change", refreshAgentReport);
    }
    if ($("ag-btn-refresh-report")) {
      $("ag-btn-refresh-report").addEventListener("click", refreshAgentReport);
    }
    const classicDocsBox = $("classic-documents-vault");
    if (classicDocsBox) {
      bindDocumentsVaultContainer(classicDocsBox);
    }
    const classicDocsRefresh = $("btn-refresh-documents");
    if (classicDocsRefresh) {
      classicDocsRefresh.addEventListener("click", () => {
        refreshDocumentsVault().catch(() => {});
      });
    }
    const collapseRepBtn = $("ag-btn-collapse-reports");
    const expandRepBtn = $("ag-btn-expand-reports");
    const agGridEl = $("agent-grid");
    if (collapseRepBtn && expandRepBtn && agGridEl) {
      collapseRepBtn.addEventListener("click", () => {
        agGridEl.classList.add("reports-collapsed");
        expandRepBtn.classList.remove("hidden");
      });
      expandRepBtn.addEventListener("click", () => {
        agGridEl.classList.remove("reports-collapsed");
        expandRepBtn.classList.add("hidden");
      });
    }
    // Drill-down clicks inside Right-Pane report canvas
    const rCanvas = $("ag-report-canvas");
    if (rCanvas) {
      rCanvas.addEventListener("click", (e) => {
        const row = e.target.closest("tr[data-drill-acct], tr[data-drill-tax-line]");
        if (!row) return;
        openGlDrilldown({
          accountCode: row.dataset.drillAcct || null,
          taxLine: row.dataset.drillTaxLine || null,
          title: row.dataset.drillTitle || "General Ledger Drill-Down",
        });
      });
    }

    // Mini Read-Only Local AI Ask box in Left Feed (live spinner, tool badges, & streaming)
    const askForm = $("agent-ask-form");
    const askOut = $("ag-ask-output");
    const askSendBtn = $("ag-ask-send");
    function friendlyAskToolLabel(toolName) {
      const map = {
        smb_profit_and_loss: "Profit & Loss",
        smb_balance_sheet: "Balance Sheet",
        smb_trial_balance: "Trial Balance",
        smb_tax_summary: "Tax Lead Sheet",
        smb_1099_nec: "1099-NEC List",
        smb_review_queue: "Open Review Items",
        smb_reconcile_summary: "Bank Tie-Outs",
        smb_list_workspaces: "Client Workspaces",
      };
      return map[toolName] || String(toolName || "exact-math tool").replace(/^smb_/, "").replace(/_/g, " ");
    }

    async function runAgentAsk(question) {
      if (!question || !STATE.activeSlug) return;
      askOut.classList.remove("hidden");
      if (!STATE.llmReady) {
        askOut.innerHTML =
          '<div class="banner banner-info">' +
          (STATE.voiceReady
            ? "Your voice note is transcribed above! Turn on <strong>Private Offline AI</strong> in <strong>Setup &amp; Connections</strong> to ask questions about your books."
            : "Turn on <strong>Private Offline AI</strong> in <strong>Setup &amp; Connections</strong> to ask questions about your books.") +
          "</div>";
        return;
      }
      if (STATE.activeAskController) {
        try { STATE.activeAskController.abort(); } catch (_e) {}
      }
      const controller = new AbortController();
      STATE.activeAskController = controller;
      const reqToken = (STATE.askRequestToken || 0) + 1;
      STATE.askRequestToken = reqToken;
      const reqSlug = STATE.activeSlug;
      const isStale = () => STATE.askRequestToken !== reqToken || STATE.activeSlug !== reqSlug;

      const origSend = askSendBtn ? askSendBtn.textContent : "Ask";
      if (askSendBtn) {
        askSendBtn.disabled = true;
        askSendBtn.textContent = "Working...";
      }
      document.querySelectorAll(".ag-chip").forEach((chip) => {
        chip.disabled = true;
      });
      const t0 = Date.now();
      let statusMsg = "Starting local assistant on this computer...";
      let turnRaw = "";
      let liveVisible = "";
      const doneTools = [];
      let activeTool = "";

      const renderWorking = () => {
        if (isStale()) return;
        const sec = Math.floor((Date.now() - t0) / 1000);
        const chipsHtml = doneTools.length || activeTool
          ? '<div class="ask-working-steps">' +
              doneTools.map((t) => '<span class="ask-step-chip">✓ ' + esc(t) + "</span>").join("") +
              (activeTool ? '<span class="ask-step-chip"><span class="inline-spinner" aria-hidden="true"></span> ' + esc(activeTool) + "</span>" : "") +
            "</div>"
          : "";
        const statusHtml =
          '<div class="ask-working-row">' +
            '<span class="inline-spinner" aria-hidden="true"></span>' +
            "<span>" + esc(statusMsg + " (" + sec + "s)") + "</span>" +
          "</div>" + chipsHtml;
        if (liveVisible) {
          askOut.innerHTML = statusHtml + '<div class="mt-10">' + renderMarkdownSafe(liveVisible) + "</div>";
        } else {
          askOut.innerHTML = statusHtml;
        }
      };

      renderWorking();
      const tickId = setInterval(renderWorking, 500);
      try {
        const reqBody = {
          slug: reqSlug,
          message: question,
          base_url: $("llm-url").value.trim(),
          model: $("llm-model").value.trim(),
          allow_private_lan: $("classify-allow-lan") ? $("classify-allow-lan").checked : false,
        };
        const resp = await fetch("/api/chat/stream", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-LocalCPA-Token": SESSION_TOKEN,
          },
          body: JSON.stringify(reqBody),
          signal: controller.signal,
        });
        if (isStale()) return;
        if (!resp.ok || !resp.body || !resp.body.getReader) {
          const errObj = await resp.json().catch(() => ({}));
          throw new Error(errObj.error || ("HTTP " + resp.status));
        }

        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buf = "";
        let finalReply = null;

        const handleEv = (ev) => {
          if (isStale() || !ev || !ev.event) return;
          if (ev.event === "start") {
            statusMsg = "Reading your question locally...";
          } else if (ev.event === "llm_turn") {
            turnRaw = "";
            if (ev.turn > 1) statusMsg = "Drafting answer from verified numbers...";
          } else if (ev.event === "thinking") {
            statusMsg = "Reasoning locally on your books...";
          } else if (ev.event === "tool_start") {
            activeTool = friendlyAskToolLabel(ev.tool);
            statusMsg = "Checking " + activeTool + "...";
          } else if (ev.event === "tool_done") {
            const lbl = friendlyAskToolLabel(ev.tool);
            doneTools.push(lbl);
            activeTool = "";
            statusMsg = "Verified " + lbl + " — drafting reply...";
          } else if (ev.event === "delta") {
            turnRaw += String(ev.text || "");
            let visible = turnRaw;
            const closeIdx = turnRaw.toLowerCase().indexOf("</think>");
            if (closeIdx !== -1) {
              visible = turnRaw.slice(closeIdx + 8).trimStart();
            } else if (turnRaw.trimStart().toLowerCase().startsWith("<think>")) {
              statusMsg = "Reasoning locally on your books...";
              renderWorking();
              return;
            }
            if (visible) {
              liveVisible = visible;
              statusMsg = "Writing reply...";
            }
          } else if (ev.event === "done" && ev.result) {
            finalReply = ev.result.reply || "(No response)";
          } else if (ev.event === "error") {
            throw new Error(ev.error || "Local assistant stream failed");
          }
          renderWorking();
        };

        while (true) {
          const chunk = await reader.read();
          if (isStale()) {
            try { await reader.cancel(); } catch (_e) {}
            return;
          }
          if (chunk.done) break;
          buf += decoder.decode(chunk.value, { stream: true });
          let nl = buf.indexOf("\n");
          while (nl !== -1) {
            const line = buf.slice(0, nl).trim();
            buf = buf.slice(nl + 1);
            if (line) handleEv(JSON.parse(line));
            if (isStale()) return;
            nl = buf.indexOf("\n");
          }
        }
        if (isStale()) return;
        if (buf.trim()) handleEv(JSON.parse(buf.trim()));
        if (isStale()) return;
        const replyText = finalReply !== null ? finalReply : (liveVisible || "(No response)");
        const verifiedHtml = doneTools.length
          ? '<div class="ask-working-steps mb-10">' +
              doneTools.map((t) => '<span class="ask-step-chip">✓ Verified ' + esc(t) + "</span>").join("") +
            "</div>"
          : "";
        askOut.innerHTML = verifiedHtml + renderMarkdownSafe(replyText);
      } catch (err) {
        if ((err && err.name === "AbortError") || isStale()) return;
        askOut.innerHTML = '<div class="banner banner-warn">Offline AI error — check Setup &amp; Connections (' + esc(err.message) + ")</div>";
      } finally {
        clearInterval(tickId);
        if (STATE.activeAskController === controller) {
          STATE.activeAskController = null;
        }
        if (STATE.askRequestToken === reqToken) {
          if (askSendBtn) {
            askSendBtn.disabled = !STATE.llmReady;
            askSendBtn.textContent = origSend;
          }
          document.querySelectorAll(".ag-chip").forEach((chip) => {
            chip.disabled = !STATE.llmReady;
          });
        }
      }
    }
    if (askForm) {
      askForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const q = $("ag-ask-input").value.trim();
        if (!q) return;
        await runAgentAsk(q);
      });
    }
    const agAskInp = $("ag-ask-input");
    if (agAskInp) {
      agAskInp.addEventListener("keydown", async (e) => {
        if (e.key === "Enter" && !e.shiftKey && !STATE.llmReady && STATE.voiceReady) {
          e.preventDefault();
          const q = agAskInp.value.trim() || "voice note";
          await runAgentAsk(q);
        }
      });
    }
    document.querySelectorAll(".ag-chip").forEach((chip) => {
      chip.addEventListener("click", async () => {
        const q = chip.dataset.q || "";
        $("ag-ask-input").value = q;
        await runAgentAsk(q);
      });
    });

    // Setup & Connections Modal (Guided Mode Choice: Truly Local Scanned Bundle vs Claude/Grok)
    function switchSetupModeTab(mode) {
      const isCloud = mode === "cloud";
      const tabLocal = $("tab-btn-mode-local");
      const tabCloud = $("tab-btn-mode-cloud");
      const paneLocal = $("setup-pane-local");
      const paneCloud = $("setup-pane-cloud");
      if (tabLocal) {
        tabLocal.classList.toggle("active", !isCloud);
        tabLocal.setAttribute("aria-selected", String(!isCloud));
      }
      if (tabCloud) {
        tabCloud.classList.toggle("active", isCloud);
        tabCloud.setAttribute("aria-selected", String(isCloud));
      }
      if (paneLocal) paneLocal.classList.toggle("hidden", isCloud);
      if (paneCloud) paneCloud.classList.toggle("hidden", !isCloud);
    }
    async function openSetupModal(mode, opts) {
      STATE.setupShowInstaller = Boolean(opts && opts.showInstaller);
      openModal("modal-setup");
      switchSetupModeTab(mode === "cloud" ? "cloud" : "local");
      renderSetupActiveConnectionCard();
      if ($("setup-lan-url") && STATE.preferences && STATE.preferences.lan_server_url && !$("setup-lan-url").value) {
        $("setup-lan-url").value = STATE.preferences.lan_server_url;
      }
      if ($("btn-setup-lan-disconnect")) {
        $("btn-setup-lan-disconnect").classList.toggle("hidden", !(STATE.preferences && STATE.preferences.lan_server_enabled));
      }
      const aiCard = $("setup-offline-ai-card");
      if (aiCard) {
        aiCard.classList.toggle("setup-card-highlight", mode === true || mode === "local");
      }
      const supDetails = $("setup-support-details");
      if (supDetails) {
        supDetails.open = (mode === "support");
      }
      await Promise.allSettled([detectLlms({ background: false }), loadSetupDoctor()]);
      renderSetupActiveConnectionCard();
      if (supDetails && mode === "support" && typeof supDetails.scrollIntoView === "function") {
        supDetails.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    }
    const btnRecheckAi = $("btn-setup-recheck-ai");
    if (btnRecheckAi) {
      btnRecheckAi.addEventListener("click", async () => {
        btnRecheckAi.disabled = true;
        btnRecheckAi.textContent = "Checking…";
        try {
          await detectLlms({ background: false });
          await loadLocalAiStatus();
          renderSetupActiveConnectionCard();
        } finally {
          btnRecheckAi.disabled = false;
          btnRecheckAi.textContent = "Re-check";
        }
      });
    }
    const btnToggleInstaller = $("btn-setup-toggle-installer");
    if (btnToggleInstaller) {
      btnToggleInstaller.addEventListener("click", () => {
        STATE.setupShowInstaller = !STATE.setupShowInstaller;
        renderSetupActiveConnectionCard();
      });
    }
    function openHowtoModal() {
      openModal("howto-modal");
    }
    const btnOpenHowto = $("btn-open-howto");
    if (btnOpenHowto) {
      btnOpenHowto.addEventListener("click", () => openHowtoModal());
    }
    document.querySelectorAll("[data-open-howto]").forEach((btn) => {
      btn.addEventListener("click", () => openHowtoModal());
    });
    const btnHowtoSeedDemo = $("btn-howto-seed-demo");
    if (btnHowtoSeedDemo) {
      btnHowtoSeedDemo.addEventListener("click", () => {
        closeModal("howto-modal", true);
        loadSampleClient();
      });
    }
    const btnHowtoOpenSetup = $("btn-howto-open-setup");
    if (btnHowtoOpenSetup) {
      btnHowtoOpenSetup.addEventListener("click", () => {
        closeModal("howto-modal", { skipRestoreFocus: true, preserveReturnFocus: true });
        openSetupModal("local");
      });
    }
    const btnOpenSetup = $("btn-open-setup");
    if (btnOpenSetup) {
      btnOpenSetup.addEventListener("click", () => openSetupModal("local"));
    }
    document.querySelectorAll("[data-open-offline-ai]").forEach((btn) => {
      btn.addEventListener("click", () => openSetupModal("local"));
    });
    document.querySelectorAll("[data-open-cloud-ai]").forEach((btn) => {
      btn.addEventListener("click", () => openSetupModal("cloud"));
    });
    document.querySelectorAll("[data-open-support]").forEach((btn) => {
      btn.addEventListener("click", () => openSetupModal("support"));
    });
    document.querySelectorAll("[data-setup-mode]").forEach((tab) => {
      tab.addEventListener("click", () => switchSetupModeTab(tab.getAttribute("data-setup-mode") || "local"));
    });
    ["setup-bundle-include-llm", "setup-bundle-include-voice", "setup-local-ai-model-select", "setup-voice-model-select"].forEach((id) => {
      const el = $(id);
      if (el) el.addEventListener("change", () => _refreshSuggestedBundleCta());
    });
    ["llm-url", "llm-model", "classify-llm-url", "classify-llm-model"].forEach((id) => {
      const el = $(id);
      if (el) {
        el.addEventListener("input", () => {
          el.dataset.userEdited = el.value.trim() ? "1" : "";
        });
      }
    });
    const btnCopyGrok = $("btn-setup-copy-grok");
    if (btnCopyGrok) {
      btnCopyGrok.addEventListener("click", async () => {
        const cmd = STATE.lastMcpCommandLine || "localcpa setup --client grok --acknowledge-cloud-egress";
        const ok = await copyTextToClipboard(cmd);
        showSetupResult(
          ok ? "ok" : "info",
          (ok ? "Copied MCP command: " : "Run or add to Grok / Codex MCP config: ") + cmd
        );
      });
    }
    const btnDismissAiCallout = $("ag-callout-btn-dismiss");
    if (btnDismissAiCallout) {
      btnDismissAiCallout.addEventListener("click", () => {
        STATE.aiCalloutDismissed = true;
        const bar = $("agent-ai-callout");
        if (bar) bar.classList.add("hidden");
      });
    }
    const btnSetupRefresh = $("btn-setup-refresh");
    if (btnSetupRefresh) {
      btnSetupRefresh.addEventListener("click", () => loadSetupDoctor());
    }
    const btnSetupClaude = $("btn-setup-connect-claude");
    if (btnSetupClaude) {
      btnSetupClaude.addEventListener("click", () => runSetupAction("/api/setup/claude"));
    }
    const btnSetupSandbox = $("btn-setup-claude-sandbox");
    if (btnSetupSandbox) {
      btnSetupSandbox.addEventListener("click", () => runSetupAction("/api/setup/claude-code"));
    }
    const btnLocalAiEnable = $("btn-setup-local-ai-enable");
    if (btnLocalAiEnable) {
      btnLocalAiEnable.addEventListener("click", () => enableLocalAi());
    }
    const btnLocalAiCancel = $("btn-setup-local-ai-cancel");
    if (btnLocalAiCancel) {
      btnLocalAiCancel.addEventListener("click", () => cancelLocalAiDownload());
    }
    const btnLocalAiStop = $("btn-setup-local-ai-stop");
    if (btnLocalAiStop) {
      btnLocalAiStop.addEventListener("click", () => stopLocalAi());
    }
    const btnVoiceInstall = $("btn-setup-voice-install");
    if (btnVoiceInstall) {
      btnVoiceInstall.addEventListener("click", () => installLocalVoice());
    }
    const btnVoiceCancel = $("btn-setup-voice-cancel");
    if (btnVoiceCancel) {
      btnVoiceCancel.addEventListener("click", () => cancelLocalVoiceDownload());
    }
    const btnVoiceRemove = $("btn-setup-voice-remove");
    if (btnVoiceRemove) {
      btnVoiceRemove.addEventListener("click", () => removeLocalVoice());
    }
    bindVoiceDraftControls();
    function showSupportResult(kind, msg) {
      const el = $("setup-support-result");
      if (!el) {
        showSetupResult(kind, msg);
        return;
      }
      el.className = "mt-10 banner " + (kind === "info" ? "banner-info" : "banner-ok");
      el.textContent = msg;
      el.classList.remove("hidden");
    }
    const btnCopyDiag = $("btn-setup-copy-diag");
    if (btnCopyDiag) {
      btnCopyDiag.addEventListener("click", async () => {
        const txt = STATE.lastSupportReport || "";
        if (!txt) return;
        if (await copyTextToClipboard(txt)) {
          showSupportResult("ok", "Copied redacted support diagnostics to clipboard (zero client names, file paths, or financial numbers).");
        } else {
          showSupportResult("info", txt);
        }
      });
    }
    const btnCopyFeedbackUrl = $("btn-setup-copy-feedback-url");
    if (btnCopyFeedbackUrl) {
      btnCopyFeedbackUrl.addEventListener("click", async () => {
        const url = "https://github.com/mozap01/localcpa/issues";
        if (await copyTextToClipboard(url)) {
          showSupportResult("ok", "Copied " + url + " — paste into your browser to report a CSV format or issue.");
        } else {
          showSupportResult("info", "Open in your browser: " + url);
        }
      });
    }
    const btnCopyPrompt = $("btn-setup-copy-prompt");
    if (btnCopyPrompt) {
      btnCopyPrompt.addEventListener("click", async () => {
        const el = $("setup-check-prompt");
        if (!el) return;
        if (await copyTextToClipboard(el.textContent || "")) {
          showSetupResult("ok", "Copied agent prompt. Paste it into Claude, Grok, Gemini, Cursor, or Codex.");
        } else {
          showSetupResult("info", "Select and copy the prompt box above.");
        }
      });
    }
    document.querySelectorAll("[data-copy-ollama]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const cmd = btn.getAttribute("data-copy-ollama") || "";
        if (!cmd) return;
        const outEl = $("setup-ollama-result");
        const copied = await copyTextToClipboard(cmd);
        if (outEl) {
          outEl.className = "mt-10 banner " + (copied ? "banner-ok" : "banner-info");
          outEl.textContent = copied
            ? "Copied: " + cmd + " — paste into Terminal (Mac) or PowerShell (Windows) to run in Ollama."
            : "Run in Terminal (Mac) or PowerShell (Windows): " + cmd;
          outEl.classList.remove("hidden");
        }
      });
    });
    const btnStop = $("btn-stop-server");
    if (btnStop) {
      btnStop.addEventListener("click", async () => {
        const nativeApi = window.pywebview && window.pywebview.api;
        if (nativeApi && typeof nativeApi.quit_app === "function") {
          try {
            const qres = await nativeApi.quit_app(SESSION_TOKEN);
            if (!qres || qres.ok !== false) {
              return;
            }
          } catch (_err) {
            // Fall through to HTTP shutdown if native bridge call failed
          }
        }
        try {
          await api("/api/shutdown", {});
        } catch (_err) {
          // Server may close the loopback socket right after queuing shutdown
        }
        document.body.innerHTML =
          '<div class="agent-empty">' +
          "<h2>LocalCPA Stopped</h2>" +
          "<p>LocalCPA has shut down cleanly on this computer. You can close this browser tab.</p>" +
          "</div>";
      });
    }
  }

  function showSetupResult(kind, msg) {
    const el = $("setup-action-result");
    if (!el) return;
    const cls =
      kind === "err" ? "banner-err"
      : kind === "warn" ? "banner-warn"
      : kind === "info" ? "banner-info"
      : "banner-ok";
    el.className = "mt-10 banner " + cls;
    el.textContent = msg;
    el.classList.remove("hidden");
  }

  async function loadSetupDoctor() {
    const sumEl = $("setup-doctor-summary");
    const claudeEl = $("setup-claude-status");
    if (!sumEl) return;
    sumEl.innerHTML = '<p class="hint">Checking local data folder, PDF support, offline AI, and Claude Desktop...</p>';
    try {
      const doc = await api("/api/doctor");
      STATE.lastSupportReport = doc.redacted_support_report || "";
      if (doc.mcp_command && doc.mcp_command.command) {
        const mc = doc.mcp_command;
        STATE.lastMcpCommandLine = '"' + mc.command + '" ' + (mc.args || []).join(" ");
      }
      const promptEl = $("setup-check-prompt");
      if (promptEl) {
        const mcpCmd = STATE.lastMcpCommandLine || "uvx localcpa mcp --profile full";
        const dataLine = doc.data_dir ? "\nLocal data folder: " + doc.data_dir : "";
        promptEl.textContent =
          "I have LocalCPA installed on this computer to handle exact bookkeeping math, $0.00 bank tie-outs, tax lead sheets, and Excel workpapers locally.\n\n" +
          "Connect to LocalCPA's local MCP server using:\n  " + mcpCmd + dataLine + "\n\n" +
          "Once connected, confirm you see LocalCPA tools (like smb_list_workspaces) and tell me the local data folder path. " +
          "If you are a web chat without local tool access, say so clearly and do not make up numbers. " +
          "Start with the built-in fake Apex Plumbing Demo (or my policy-approved books), keep journal entries draft-only unless I explicitly approve posting, " +
          "and never ask me to upload unconsented live client PII to cloud chat (IRC 7216).";
      }
      const syncHtml = doc.cloud_sync_warning
        ? '<div class="banner banner-err mt-10">' + esc(doc.cloud_sync_warning) + "</div>"
        : '<div class="banner banner-ok mt-10">Local Data Folder Safe: <code>' + esc(doc.data_dir) + "</code> (not inside OneDrive/Dropbox/iCloud)</div>";
      const pdfBadge = doc.pdf_intake_installed
        ? "Ready (built in)"
        : "CSV ready · bank PDF statements need the optional PDF add-on";
      const llmCount = (doc.local_llms || []).length;
      const llmBadge = llmCount > 0
        ? "Online (" + esc(doc.local_llms.map((x) => x.name).join(", ")) + ")"
        : "Not installed (optional — everything works without AI)";
      sumEl.innerHTML =
        "<p><strong>Version:</strong> v" + esc(doc.version) + " · <strong>Bank PDF Statements:</strong> " + esc(pdfBadge) + " · <strong>Offline Local AI:</strong> " + llmBadge + "</p>" +
        syncHtml +
        (doc.app_location_warning ? '<div class="banner banner-warn mt-10">' + esc(doc.app_location_warning) + "</div>" : "") +
        (doc.windows_ntfs_notice ? '<p class="hint mt-10">' + esc(doc.windows_ntfs_notice) + "</p>" : "");

      const cd = doc.claude_desktop || {};
      const cdDetails = $("setup-claude-desktop-details");
      if (cdDetails) {
        cdDetails.open = Boolean(cd.installed);
      }
      if (claudeEl) {
        const msixTag = cd.msix_detected ? " [Windows Store / MSIX detected]" : "";
        const conflictNote = cd.conflict_detected
          ? " NOTE: Both Windows Store (MSIX) and legacy Roaming Claude folders exist; wiring the active MSIX config."
          : "";
        const statusTxt = cd.installed && cd.has_local_cpa_entry
          ? "Claude Desktop detected" + msixTag + " & LocalCPA connector is already configured at: " + cd.active_config_path
          : cd.installed
            ? "Claude Desktop detected" + msixTag + " (config: " + cd.active_config_path + "). Click below to wire LocalCPA automatically."
            : cd.has_local_cpa_entry
              ? "Claude Desktop app is not installed on this computer yet (connector config pre-saved at " + cd.active_config_path + "). Download it from claude.ai/download, or use Private Offline AI (Tab 1)."
              : "Claude Desktop app is not installed on this computer yet. Download it from claude.ai/download — or use Private Offline AI (Tab 1) / work 100% without AI.";
        claudeEl.textContent = statusTxt + conflictNote + (cd.stale_command_warning ? " WARNING: " + cd.stale_command_warning : "");
      }
      if (doc && doc.version) {
        STATE.appVersion = String(doc.version);
        _syncVersionLabels();
      }
      STATE.allowShutdown = Boolean(doc && doc.allow_shutdown);
      STATE.nativeWindow = Boolean((doc && doc.native_window) || (nativeMeta && nativeMeta.content === "1"));
      syncStopServerButtonVisibility();
      await loadLocalAiStatus();
    } catch (err) {
      sumEl.innerHTML = '<div class="banner banner-err">Diagnostics failed: ' + esc(err.message) + "</div>";
    }
  }

  let _localAiPollTimer = null;

  function _showLocalAiStatus(kind, msg) {
    const el = $("setup-local-ai-status");
    if (!el) return;
    const cls =
      kind === "err" ? "banner-err"
      : kind === "warn" ? "banner-warn"
      : kind === "info" ? "banner-info"
      : "banner-ok";
    el.className = "mt-10 banner " + cls;
    el.textContent = msg;
    el.classList.remove("hidden");
  }

  function _showVoiceSetupStatus(kind, msg) {
    const el = $("setup-voice-status");
    if (!el) return;
    const cls =
      kind === "err" ? "banner-err"
      : kind === "warn" ? "banner-warn"
      : kind === "info" ? "banner-info"
      : "banner-ok";
    el.className = "mt-10 banner " + cls;
    el.textContent = msg;
    el.classList.remove("hidden");
  }

  function _syncVoiceBarsVisibility(isReady) {
    const prev = Boolean(STATE.voiceReady);
    STATE.voiceReady = Boolean(isReady);
    document.querySelectorAll("[data-voice-bar]").forEach((bar) => {
      bar.classList.toggle("hidden", !STATE.voiceReady);
    });
    const ctxVoiceHint = $("btn-ctx-enable-voice");
    if (ctxVoiceHint) ctxVoiceHint.classList.toggle("hidden", Boolean(STATE.voiceReady));
    const heroVoiceHint = $("ag-btn-setup-voice-install");
    if (heroVoiceHint) heroVoiceHint.classList.toggle("hidden", Boolean(STATE.voiceReady));
    if (prev !== STATE.voiceReady) {
      applyLocalAiAvailability(Boolean(STATE.llmReady));
    }
  }

  function _renderVoiceSetupState(vst) {
    if (!vst) return;
    _syncVoiceBarsVisibility(Boolean(vst.ready));
    const badge = $("setup-voice-badge");
    const details = $("setup-voice-details");
    const btnInst = $("btn-setup-voice-install");
    const btnCanc = $("btn-setup-voice-cancel");
    const btnRem = $("btn-setup-voice-remove");
    const progWrap = $("setup-voice-progress-wrap");
    const progEl = $("setup-voice-progress");
    const selEl = $("setup-voice-model-select");

    if (badge) {
      if (vst.ready) {
        badge.textContent = "Ready · Offline";
        badge.className = "badge-ok";
      } else if (vst.state === "downloading") {
        badge.textContent = "Downloading (" + Math.round(Number(vst.percent || 0)) + "%)";
        badge.className = "badge-warn";
      } else {
        badge.textContent = "~" + Math.round(Number(vst.total_download_mb || 322)) + " MB";
        badge.className = "badge-info";
      }
    }
    if (selEl && vst.active_voice_id && vst.state !== "downloading") {
      selEl.value = vst.active_voice_id;
    }
    if (btnInst) {
      btnInst.disabled = vst.state === "downloading";
      btnInst.textContent = vst.ready ? "Offline Voice Notes Ready" : "Install Offline Voice Notes";
    }
    if (btnCanc) {
      btnCanc.classList.toggle("hidden", vst.state !== "downloading");
    }
    if (btnRem) {
      const hasFiles = Boolean(vst.ready || (vst.installed_models && vst.installed_models.length > 0) || vst.engine_installed);
      btnRem.classList.toggle("hidden", !hasFiles || vst.state === "downloading");
    }
    if (progWrap && progEl) {
      const active = vst.state === "downloading";
      progWrap.classList.toggle("hidden", !active);
      progEl.value = Math.max(0, Math.min(100, Number(vst.percent || 0)));
    }
    if (vst.message) {
      const kind = vst.state === "error" ? "err" : vst.ready ? "ok" : "info";
      _showVoiceSetupStatus(kind, vst.message);
    }
  }

  let _lastLocalAiSnapshot = null;
  let _bundleDefaultsInitialized = false;
  let _pendingChainedVoiceInstall = null;
  let _autoStartTriggered = false;

  function _describeScannedMachine(hw) {
    if (!hw) return "Local computer detected";
    let osLabel = "Computer";
    if (hw.os_name === "darwin") {
      osLabel = hw.is_apple_silicon ? "Apple Mac (Apple Silicon)" : "Intel Mac";
    } else if (hw.os_name === "windows") {
      osLabel = hw.arch === "arm64" ? "Windows 11 ARM PC" : "Windows PC";
    } else if (hw.os_name === "linux") {
      osLabel = "Linux Workstation";
    }
    const gpuPart = hw.nvidia_gpu_name
      ? " · " + hw.nvidia_gpu_name + " (" + hw.nvidia_vram_gb + " GB graphics memory)"
      : "";
    return osLabel + gpuPart + " · " + hw.total_ram_gb + " GB Memory · " + hw.free_disk_gb + " GB Free Disk";
  }

  function _refreshSuggestedBundleCta() {
    const st = _lastLocalAiSnapshot;
    if (!st) return;
    const btnEnable = $("btn-setup-local-ai-enable");
    const chkLlm = $("setup-bundle-include-llm");
    const chkVoice = $("setup-bundle-include-voice");
    const modelSel = $("setup-local-ai-model-select");
    const voiceSel = $("setup-voice-model-select");
    if (!btnEnable) return;

    const llmBusy = st.state === "downloading" || st.state === "starting";
    const voiceBusy = Boolean(st.voice && st.voice.state === "downloading");
    if (llmBusy || voiceBusy) {
      btnEnable.disabled = true;
      if (st.state === "starting") {
        btnEnable.textContent = "Starting Private Offline AI...";
      } else if (llmBusy) {
        btnEnable.textContent = "Downloading Offline AI... (" + Math.round(Number(st.percent || 0)) + "%)";
      } else {
        btnEnable.textContent = "Downloading Voice Notes... (" + Math.round(Number((st.voice && st.voice.percent) || 0)) + "%)";
      }
      return;
    }

    const wantLlm = Boolean(chkLlm && chkLlm.checked);
    const wantVoice = Boolean(chkVoice && chkVoice.checked && st.voice && st.voice.engine_supported !== false);
    if (!wantLlm && !wantVoice) {
      btnEnable.disabled = true;
      btnEnable.textContent = "Check an Option Above to Download";
      return;
    }

    let downloadGb = 0;
    let llmAlreadyReady = !wantLlm;
    if (wantLlm) {
      const tiers = Array.isArray(st.tiers) ? st.tiers : [];
      const selVal = modelSel ? modelSel.value : "";
      if (selVal.startsWith("file:")) {
        llmAlreadyReady = Boolean(st.engine_installed);
        if (!st.engine_installed && st.engine_auto_install_available) {
          downloadGb += Number(st.engine_download_mb || 20) / 1024;
        }
      } else {
        const tid = selVal.startsWith("tier:") ? selVal.slice(5) : (st.recommended_tier && st.recommended_tier.tier_id);
        const tObj = tiers.find((t) => t.tier_id === tid) || tiers.find((t) => t.tier_id !== "tier0_deterministic");
        if (tObj) {
          if (!tObj.already_downloaded) {
            downloadGb += Number(tObj.approx_size_gb || 0);
          }
          if (!st.engine_installed && st.engine_auto_install_available) {
            downloadGb += Number(st.engine_download_mb || 20) / 1024;
          }
          llmAlreadyReady = Boolean(tObj.already_downloaded && st.engine_installed);
        }
      }
    }

    let voiceAlreadyReady = !wantVoice;
    if (wantVoice && st.voice) {
      const vId = voiceSel ? voiceSel.value : (st.voice.active_voice_id || "voice_cohere_nano_apache");
      const vTiers = Array.isArray(st.voice.tiers) ? st.voice.tiers : [];
      const vObj = vTiers.find((v) => v.voice_id === vId) || vTiers[0];
      const vModelReady = Boolean(vObj && vObj.already_downloaded);
      const vEngReady = Boolean(st.voice.engine_installed);
      voiceAlreadyReady = vModelReady && vEngReady;
      if (!vModelReady && vObj) {
        downloadGb += Number(vObj.approx_size_mb || 320) / 1024;
      }
      if (!vEngReady) {
        downloadGb += 0.018;
      }
    }

    const llmRunning = st.state === "running";
    if ((!wantLlm || llmRunning) && voiceAlreadyReady) {
      btnEnable.disabled = true;
      btnEnable.textContent = wantLlm && wantVoice
        ? "Offline AI + Voice Ready"
        : wantLlm
        ? "Private Offline AI Ready"
        : "Offline Voice Notes Ready";
      return;
    }

    btnEnable.disabled = false;
    if (llmAlreadyReady && voiceAlreadyReady) {
      btnEnable.textContent = wantLlm && wantVoice
        ? "Start Offline AI + Voice (Already Downloaded)"
        : "Start Private Offline AI (Already Downloaded)";
    } else {
      const sizeLabel = downloadGb >= 1.0
        ? "~" + downloadGb.toFixed(1) + " GB"
        : "~" + Math.max(20, Math.round(downloadGb * 1024)) + " MB";
      if (wantLlm && wantVoice) {
        btnEnable.textContent = "Enable Offline AI + Voice (" + sizeLabel + ")";
      } else if (wantLlm) {
        btnEnable.textContent = "Enable Private Offline AI (" + sizeLabel + ")";
      } else {
        btnEnable.textContent = "Install Offline Voice Notes (" + sizeLabel + ")";
      }
    }
  }

  async function loadLocalAiStatus() {
    const sumEl = $("setup-local-ai-summary");
    const scanLineEl = $("setup-machine-scan-line");
    const headlineEl = $("setup-bundle-headline");
    const llmLblEl = $("setup-bundle-llm-label");
    const chkLlm = $("setup-bundle-include-llm");
    const chkVoice = $("setup-bundle-include-voice");
    const voiceRow = $("setup-bundle-voice-row");
    const progWrap = $("setup-local-ai-progress-wrap");
    const progEl = $("setup-local-ai-progress");
    const btnCancel = $("btn-setup-local-ai-cancel");
    const btnStop = $("btn-setup-local-ai-stop");
    const modelRow = $("setup-local-ai-model-row");
    const modelSel = $("setup-local-ai-model-select");
    try {
      const st = await api("/api/setup/local-ai");
      _lastLocalAiSnapshot = st;
      STATE.localAiLifecycle = String(st.state || "");
      STATE.localAiPercent = Number(st.percent || 0);
      STATE.localAiErrorMsg = st.state === "error" ? String(st.message || "") : "";
      if (st.voice) {
        _renderVoiceSetupState(st.voice);
      }
      syncAiStatusIndicator();
      if (scanLineEl) {
        scanLineEl.textContent = _describeScannedMachine(st.hardware);
      }
      if (!sumEl) return;
      const rec = st.recommended_tier || {};
      const installed = Array.isArray(st.installed_models) ? st.installed_models : [];
      const tiers = Array.isArray(st.tiers) ? st.tiers.filter((t) => t.tier_id !== "tier0_deterministic") : [];
      const knownFiles = new Set(tiers.map((t) => t.filename));
      const customFiles = installed.filter((m) => m.filename && !knownFiles.has(m.filename));

      if (modelRow && modelSel) {
        const prevVal = modelSel.value;
        modelSel.innerHTML = "";
        tiers.forEach((t) => {
          const opt = document.createElement("option");
          opt.value = "tier:" + t.tier_id;
          const dlTag = t.already_downloaded ? " · Downloaded" : " · ~" + t.approx_size_gb + " GB";
          const recTag = t.tier_id === rec.tier_id ? " (Recommended)" : "";
          opt.textContent = t.display_name + dlTag + recTag;
          modelSel.appendChild(opt);
        });
        customFiles.forEach((m) => {
          const opt = document.createElement("option");
          opt.value = "file:" + m.filename;
          opt.textContent = "Local Model: " + m.filename + " (" + m.size_gb + " GB · Ready on disk)";
          modelSel.appendChild(opt);
        });
        if (prevVal && Array.from(modelSel.options).some((o) => o.value === prevVal)) {
          modelSel.value = prevVal;
        } else if (customFiles.length > 0 && rec.tier_id === "tier0_deterministic") {
          modelSel.value = "file:" + customFiles[0].filename;
        } else if (rec.tier_id && rec.tier_id !== "tier0_deterministic") {
          modelSel.value = "tier:" + rec.tier_id;
        } else if (tiers.length > 0) {
          modelSel.value = "tier:" + tiers[0].tier_id;
        }
      }

      const voiceSupported = Boolean(st.voice && st.voice.engine_supported !== false);
      if (voiceRow) {
        voiceRow.classList.toggle("hidden", !voiceSupported);
      }

      const isLightMachine = rec.tier_id === "tier0_deterministic" && customFiles.length === 0;
      if (!_bundleDefaultsInitialized) {
        _bundleDefaultsInitialized = true;
        if (chkLlm) chkLlm.checked = !isLightMachine;
        // Voice notes are strictly opt-in unless already installed on this computer
        if (chkVoice) chkVoice.checked = Boolean(voiceSupported && st.voice && st.voice.ready);
      }

      if (headlineEl) {
        if (rec.tier_id === "tier3_workstation_35b") {
          headlineEl.textContent = "Recommended for Your Computer: Workstation Offline Assistant";
        } else if (rec.tier_id === "tier2_office_box_14b") {
          headlineEl.textContent = "Recommended for Your Computer: Pro Offline Assistant";
        } else if (rec.tier_id === "tier0_5_compact_4b") {
          headlineEl.textContent = "Recommended for Your Computer: Fast Compact Offline Assistant";
        } else if (!isLightMachine) {
          headlineEl.textContent = "Recommended for Your Computer: Standard Offline Assistant";
        } else {
          headlineEl.textContent = "Recommended for Your Computer: Built-In Exact Math (No AI Download Needed)";
        }
      }
      if (llmLblEl) {
        const chosenTier = tiers.find((t) => modelSel && modelSel.value === "tier:" + t.tier_id) || tiers[0];
        const tName = chosenTier ? chosenTier.display_name : "Offline Accounting Assistant";
        const tSize = chosenTier ? " (~" + chosenTier.approx_size_gb + " GB)" : "";
        const lowRamNote = isLightMachine ? " — optional (16 GB+ memory recommended for fast replies)" : "";
        llmLblEl.innerHTML =
          "<strong>" + esc(tName + tSize) + "</strong> — suggests categories for messy payees &amp; answers read-only questions" + esc(lowRamNote);
      }

      sumEl.textContent = isLightMachine
        ? "Your computer has limited memory, so LocalCPA's built-in exact math ($0.00 tie-outs & tax exports) runs fastest without a large download. Check the first box below only if you want to try the compact 2.6 GB assistant, or use Tab 2 to connect Claude Desktop."
        : (st.reason_plain_english || "Your computer can run LocalCPA's private offline accounting assistant smoothly.") + " Everything stays 100% on this computer once downloaded.";

      _refreshSuggestedBundleCta();

      const anyDownloading = st.state === "downloading" || Boolean(st.voice && st.voice.state === "downloading");
      if (btnCancel) {
        btnCancel.classList.toggle("hidden", !anyDownloading);
      }
      if (btnStop) {
        btnStop.classList.toggle("hidden", st.state !== "running" && st.state !== "starting");
      }
      if (progWrap && progEl) {
        const active = st.state === "downloading" || st.state === "starting";
        progWrap.classList.toggle("hidden", !active);
        progEl.value = Math.max(0, Math.min(100, Number(st.percent || 0)));
      }
      if (st.message) {
        const kind = st.state === "error" ? "err" : st.state === "running" ? "ok" : "info";
        _showLocalAiStatus(kind, st.message);
      }
      if (_localAiPollTimer) {
        clearTimeout(_localAiPollTimer);
        _localAiPollTimer = null;
      }
      // Auto-start already-downloaded Private Offline AI on relaunch so Ask works immediately
      const askHint = $("ag-ask-offline-hint");
      const askHintSpan = askHint ? askHint.querySelector(".hint") : null;
      if (st.auto_start_ready && !_autoStartTriggered) {
        _autoStartTriggered = true;
        STATE.localAiLifecycle = "starting";
        syncAiStatusIndicator();
        const autoPayload = { consent_download: false };
        if (st.auto_start_custom_filename) {
          autoPayload.custom_filename = st.auto_start_custom_filename;
        } else if (st.auto_start_tier_id) {
          autoPayload.tier_id = st.auto_start_tier_id;
        }
        api("/api/setup/local-ai/enable", autoPayload)
          .then(() => {
            _localAiPollTimer = setTimeout(() => loadLocalAiStatus(), 700);
          })
          .catch((err) => {
            STATE.localAiLifecycle = "error";
            STATE.localAiErrorMsg = err.message || "";
            if (askHintSpan) {
              askHintSpan.textContent = "Could not start Private Offline AI (" + err.message + "). Open Setup & Connections to retry, or continue using Exact Math Mode.";
            }
            _showLocalAiStatus("warn", "Could not auto-start Private Offline AI: " + err.message);
            detectLlms();
          });
      }
      if (askHintSpan) {
        if (st.state === "starting" || (st.auto_start_ready && _autoStartTriggered && st.state !== "error" && st.state !== "stopped")) {
          askHintSpan.textContent = "Starting your downloaded Private Offline AI on this computer... Ask will unlock in a few seconds.";
        } else if (st.state === "error") {
          askHintSpan.textContent = "Private Offline AI could not start" + (st.message ? " (" + st.message + ")" : "") + ". Open Setup & Connections to retry, or continue using Exact Math Mode.";
        } else if (st.state === "stopped" || st.state !== "running") {
          askHintSpan.textContent = DEFAULT_ASK_OFFLINE_HINT;
        }
      }
      const voiceDownloading = Boolean(st.voice && st.voice.state === "downloading");
      if (st.state === "downloading" || st.state === "starting" || voiceDownloading) {
        _localAiPollTimer = setTimeout(() => loadLocalAiStatus(), 1200);
      } else {
        if (st.state === "running") {
          await detectLlms();
          if (_pendingChainedVoiceInstall && st.voice && !st.voice.ready) {
            const chainReq = _pendingChainedVoiceInstall;
            _pendingChainedVoiceInstall = null;
            const vRes = await api("/api/setup/local-voice/install", chainReq);
            _showVoiceSetupStatus("info", vRes.message || "Installing Offline Voice Notes...");
            _localAiPollTimer = setTimeout(() => loadLocalAiStatus(), 1000);
            return;
          }
        }
        if (st.state === "error" || st.state === "stopped") {
          _pendingChainedVoiceInstall = null;
          await detectLlms();
        }
      }
    } catch (err) {
      if (sumEl) sumEl.textContent = "Could not check offline AI status: " + err.message;
    }
  }

  async function enableLocalAi() {
    const ackEl = $("setup-ack-local-download");
    const consent = Boolean(ackEl && ackEl.checked);
    const chkLlm = $("setup-bundle-include-llm");
    const chkVoice = $("setup-bundle-include-voice");
    const wantLlm = !chkLlm || chkLlm.checked;
    const wantVoice = Boolean(chkVoice && chkVoice.checked);

    const aiStatEl = $("setup-local-ai-status");
    const vStatEl = $("setup-voice-status");
    if (aiStatEl && !wantLlm) aiStatEl.classList.add("hidden");
    if (vStatEl && !wantVoice) vStatEl.classList.add("hidden");
    _pendingChainedVoiceInstall = null;

    try {
      const selEl = $("setup-voice-model-select");
      const voiceId = selEl ? selEl.value : "voice_cohere_nano_apache";
      const voiceNeedsInstall = wantVoice && !(_lastLocalAiSnapshot && _lastLocalAiSnapshot.voice && _lastLocalAiSnapshot.voice.ready);

      if (wantLlm) {
        if (voiceNeedsInstall) {
          _pendingChainedVoiceInstall = { voice_id: voiceId, consent_download: consent };
        }
        const modelSel = $("setup-local-ai-model-select");
        const payload = { consent_download: consent };
        if (modelSel && modelSel.value) {
          if (modelSel.value.startsWith("file:")) {
            payload.custom_filename = modelSel.value.slice(5);
          } else if (modelSel.value.startsWith("tier:")) {
            payload.tier_id = modelSel.value.slice(5);
          }
        }
        const res = await api("/api/setup/local-ai/enable", payload);
        STATE.localAiLifecycle = "starting";
        syncAiStatusIndicator();
        _showLocalAiStatus("info", res.message || "Installing Private Offline AI...");
      } else if (voiceNeedsInstall) {
        const vRes = await api("/api/setup/local-voice/install", {
          voice_id: voiceId,
          consent_download: consent,
        });
        _showVoiceSetupStatus("info", vRes.message || "Installing Offline Voice Notes...");
      }
      await loadLocalAiStatus();
    } catch (err) {
      _pendingChainedVoiceInstall = null;
      if (wantLlm) {
        _showLocalAiStatus("warn", err.message);
      } else {
        _showVoiceSetupStatus("warn", err.message);
      }
    }
  }

  async function cancelLocalAiDownload() {
    try {
      await Promise.allSettled([
        api("/api/setup/local-ai/cancel", {}),
        api("/api/setup/local-voice/cancel", {}),
      ]);
      _showLocalAiStatus("info", "Bundle download paused — click Download Suggested Bundle anytime to resume.");
      await loadLocalAiStatus();
    } catch (err) {
      _showLocalAiStatus("err", err.message);
    }
  }

  async function stopLocalAi() {
    try {
      await api("/api/setup/local-ai/stop", {});
      _showLocalAiStatus("info", "Private Offline AI stopped. Built-in exact math remains active.");
      await loadLocalAiStatus();
      await detectLlms();
    } catch (err) {
      _showLocalAiStatus("err", err.message);
    }
  }

  async function installLocalVoice() {
    const ackEl = $("setup-ack-local-download");
    const consent = Boolean(ackEl && ackEl.checked);
    const selEl = $("setup-voice-model-select");
    const voiceId = selEl ? selEl.value : "voice_cohere_nano_apache";
    try {
      const res = await api("/api/setup/local-voice/install", {
        voice_id: voiceId,
        consent_download: consent,
      });
      _showVoiceSetupStatus("info", res.message || "Installing Offline Voice Notes...");
      await loadLocalAiStatus();
    } catch (err) {
      _showVoiceSetupStatus("warn", err.message);
    }
  }

  async function cancelLocalVoiceDownload() {
    try {
      const res = await api("/api/setup/local-voice/cancel", {});
      _showVoiceSetupStatus("info", res.message || "Voice download paused.");
      await loadLocalAiStatus();
    } catch (err) {
      _showVoiceSetupStatus("err", err.message);
    }
  }

  async function removeLocalVoice() {
    try {
      const res = await api("/api/setup/local-voice/remove", {});
      _showVoiceSetupStatus("info", res.message || "Offline Voice Notes removed.");
      await loadLocalAiStatus();
    } catch (err) {
      _showVoiceSetupStatus("err", err.message);
    }
  }

  // --- Offline Voice-to-Draft Recorder & Audio File Decoder (16 kHz Mono PCM16 WAV, Zero Auto-Post) ---
  let _activeVoiceRec = null;
  let _pendingVoiceUploadTarget = "";

  function _encodeMonoFloat32ToWav16k(samplesFloat32, sampleRate) {
    const numSamples = samplesFloat32.length;
    const buffer = new ArrayBuffer(44 + numSamples * 2);
    const view = new DataView(buffer);
    const writeStr = (off, s) => {
      for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i));
    };
    writeStr(0, "RIFF");
    view.setUint32(4, 36 + numSamples * 2, true);
    writeStr(8, "WAVE");
    writeStr(12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, sampleRate, true);
    view.setUint32(28, sampleRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeStr(36, "data");
    view.setUint32(40, numSamples * 2, true);
    let offset = 44;
    for (let i = 0; i < numSamples; i++) {
      const s = Math.max(-1, Math.min(1, samplesFloat32[i]));
      view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
      offset += 2;
    }
    return new Blob([buffer], { type: "audio/wav" });
  }

  function _downsampleFloat32(chunks, inRate, outRate) {
    let totalLen = 0;
    for (const c of chunks) totalLen += c.length;
    if (totalLen === 0) return new Float32Array(0);
    const merged = new Float32Array(totalLen);
    let pos = 0;
    for (const c of chunks) {
      merged.set(c, pos);
      pos += c.length;
    }
    if (inRate === outRate) return merged;
    const ratio = inRate / outRate;
    const outLen = Math.max(1, Math.round(totalLen / ratio));
    const out = new Float32Array(outLen);
    for (let i = 0; i < outLen; i++) {
      const srcPos = i * ratio;
      const idx = Math.floor(srcPos);
      const frac = srcPos - idx;
      const a = merged[Math.min(idx, totalLen - 1)];
      const b = merged[Math.min(idx + 1, totalLen - 1)];
      out[i] = a + (b - a) * frac;
    }
    return out;
  }

  async function _sendWavBlobForDraft(wavBlob, targetId) {
    const revEl = $("voice-review-" + targetId);
    const wrapSplit = targetId === "split-voice-note" ? $("split-voice-note-wrap") : null;
    if (wrapSplit) wrapSplit.classList.remove("hidden");
    if (revEl) {
      revEl.className = "banner banner-info mb-10";
      revEl.textContent = "Transcribing privately on your computer...";
      revEl.classList.remove("hidden");
    }
    try {
      const resp = await fetch("/api/voice/transcribe", {
        method: "POST",
        headers: {
          "Content-Type": "audio/wav",
          "X-LocalCPA-Token": SESSION_TOKEN,
        },
        body: wavBlob,
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        throw new Error(data.error || ("Voice transcription failed (HTTP " + resp.status + ")"));
      }
      const box = $(targetId);
      const heard = String(data.text || "").trim();
      if (!heard) {
        throw new Error("We didn't catch any spoken words — try speaking a little closer to the microphone.");
      }
      if (box) {
        const cur = String(box.value || "").trim();
        const sep = box.tagName === "INPUT" ? " " : "\n";
        box.value = cur ? (cur + sep + heard) : heard;
        box.dispatchEvent(new Event("input", { bubbles: true }));
        box.focus();
      }
      if (revEl) {
        revEl.className = "banner banner-ok mb-10";
        revEl.textContent = data.review_warning || "Draft inserted below — please double-check all numbers before submitting.";
      }
    } catch (err) {
      if (revEl) {
        revEl.className = "banner banner-warn mb-10";
        revEl.textContent = err.message;
      }
    }
  }

  async function _stopActiveVoiceRecording(shouldTranscribe) {
    const rec = _activeVoiceRec;
    if (!rec) return;
    _activeVoiceRec = null;
    if (rec.timerId) clearInterval(rec.timerId);
    try {
      if (rec.processor) rec.processor.disconnect();
      if (rec.source) rec.source.disconnect();
    } catch (_e) { /* ignore */ }
    try {
      if (rec.stream) rec.stream.getTracks().forEach((t) => t.stop());
    } catch (_e) { /* ignore */ }
    try {
      if (rec.audioCtx && rec.audioCtx.state !== "closed") await rec.audioCtx.close();
    } catch (_e) { /* ignore */ }

    if (rec.btn) {
      rec.btn.classList.remove("recording");
      rec.btn.textContent = rec.origLabel;
    }
    if (rec.liveEl) rec.liveEl.classList.add("hidden");

    if (shouldTranscribe) {
      const pcm16k = _downsampleFloat32(rec.chunks, rec.sampleRate, 16000);
      if (pcm16k.length < 4000) {
        const revEl = $("voice-review-" + rec.targetId);
        if (revEl) {
          revEl.className = "banner banner-warn mb-10";
          revEl.textContent = "Recording was under 0.25 seconds — click Speak and talk clearly, then click Stop & Review.";
          revEl.classList.remove("hidden");
        }
        return;
      }
      const wavBlob = _encodeMonoFloat32ToWav16k(pcm16k, 16000);
      await _sendWavBlobForDraft(wavBlob, rec.targetId);
    }
  }

  async function _toggleVoiceRecording(btn, targetId) {
    if (_activeVoiceRec) {
      const sameTarget = _activeVoiceRec.targetId === targetId;
      await _stopActiveVoiceRecording(true);
      if (sameTarget) return;
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      const revEl = $("voice-review-" + targetId);
      if (revEl) {
        revEl.className = "banner banner-warn mb-10";
        revEl.textContent = "Microphone access is unavailable in this window — use 'Upload Voice Memo' or system dictation.";
        revEl.classList.remove("hidden");
      }
      return;
    }
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    let stream = null;
    let audioCtx = null;
    try {
      audioCtx = new AudioCtx();
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (audioCtx.state === "suspended") {
        await audioCtx.resume();
      }
      const source = audioCtx.createMediaStreamSource(stream);
      const processor = audioCtx.createScriptProcessor(4096, 1, 1);
      const chunks = [];
      const liveEl = document.querySelector('[data-voice-live="' + targetId + '"]');
      const timerEl = document.querySelector('[data-voice-timer="' + targetId + '"]');
      const meterEl = document.querySelector('[data-voice-meter="' + targetId + '"]');
      const hearEl = document.querySelector('[data-voice-hear="' + targetId + '"]');

      processor.onaudioprocess = (ev) => {
        const ch0 = ev.inputBuffer.getChannelData(0);
        chunks.push(new Float32Array(ch0));
        let sumSq = 0;
        for (let i = 0; i < ch0.length; i++) sumSq += ch0[i] * ch0[i];
        const rms = Math.sqrt(sumSq / Math.max(1, ch0.length));
        const lvl = Math.min(100, Math.round(rms * 450));
        if (meterEl) meterEl.value = lvl;
        if (hearEl) hearEl.textContent = lvl >= 6 ? "We hear you" : "Speak up slightly";
      };
      source.connect(processor);
      processor.connect(audioCtx.destination);

      const origLabel = btn.textContent;
      btn.classList.add("recording");
      btn.textContent = "Stop & Review";
      if (liveEl) liveEl.classList.remove("hidden");
      const startedAt = Date.now();
      const timerId = setInterval(() => {
        const sec = Math.min(60, Math.floor((Date.now() - startedAt) / 1000));
        if (timerEl) timerEl.textContent = "0:" + String(sec).padStart(2, "0") + " / 1:00";
        if (sec >= 60) {
          _stopActiveVoiceRecording(true);
        }
      }, 250);

      _activeVoiceRec = {
        targetId,
        btn,
        origLabel,
        stream,
        audioCtx,
        source,
        processor,
        chunks,
        sampleRate: audioCtx.sampleRate || 48000,
        liveEl,
        timerId,
      };
    } catch (err) {
      if (stream) stream.getTracks().forEach((t) => t.stop());
      if (audioCtx && audioCtx.state !== "closed") {
        try { await audioCtx.close(); } catch (_ce) { /* ignore */ }
      }
      const revEl = $("voice-review-" + targetId);
      if (revEl) {
        revEl.className = "banner banner-warn mb-10";
        revEl.textContent = "Could not access microphone (" + err.message + "). You can allow microphone access or click 'Upload Voice Memo'.";
        revEl.classList.remove("hidden");
      }
    }
  }

  async function _decodeUploadedAudioFileToWav16k(file) {
    const arrBuf = await file.arrayBuffer();
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    const ctx = new AudioCtx();
    try {
      const decoded = await ctx.decodeAudioData(arrBuf.slice(0));
      const chCount = decoded.numberOfChannels || 1;
      const len = decoded.length;
      const mono = new Float32Array(len);
      for (let c = 0; c < chCount; c++) {
        const cd = decoded.getChannelData(c);
        for (let i = 0; i < len; i++) mono[i] += cd[i] / chCount;
      }
      const resampled = _downsampleFloat32([mono], decoded.sampleRate, 16000);
      return _encodeMonoFloat32ToWav16k(resampled, 16000);
    } finally {
      try { await ctx.close(); } catch (_e) { /* ignore */ }
    }
  }

  function bindVoiceDraftControls() {
    document.querySelectorAll(".btn-voice-record").forEach((btn) => {
      btn.addEventListener("click", () => {
        const targetId = btn.getAttribute("data-voice-target") || "";
        if (targetId) _toggleVoiceRecording(btn, targetId);
      });
    });
    const fileInp = $("voice-hidden-file-input");
    document.querySelectorAll(".btn-voice-upload").forEach((btn) => {
      btn.addEventListener("click", () => {
        const targetId = btn.getAttribute("data-voice-target") || "";
        if (!targetId || !fileInp) return;
        _pendingVoiceUploadTarget = targetId;
        fileInp.value = "";
        fileInp.click();
      });
    });
    if (fileInp) {
      fileInp.addEventListener("change", async () => {
        const f = fileInp.files && fileInp.files[0];
        const targetId = _pendingVoiceUploadTarget;
        if (!f || !targetId) return;
        try {
          const wavBlob = await _decodeUploadedAudioFileToWav16k(f);
          await _sendWavBlobForDraft(wavBlob, targetId);
        } catch (err) {
          const revEl = $("voice-review-" + targetId);
          if (revEl) {
            revEl.className = "banner banner-warn mb-10";
            revEl.textContent = "Could not read audio file (" + err.message + "). Try a standard .wav, .m4a, or .mp3 recording.";
            revEl.classList.remove("hidden");
          }
        }
      });
    }
  }

  async function runSetupAction(endpoint) {
    const ackEl = $("setup-ack-cloud");
    const ack = Boolean(ackEl && ackEl.checked);
    if (!ack) {
      showSetupResult("warn", "Please check the IRC § 7216 cloud-disclosure acknowledgement box first.");
      return;
    }
    try {
      const res = await api(endpoint, { acknowledge_cloud_egress: true });
      if (endpoint === "/api/setup/claude") {
        if (res.claude_desktop_installed === false) {
          showSetupResult(
            "warn",
            "Saved LocalCPA connector config (" + (res.config_path || "") + "), but Claude Desktop app was not found on this computer yet. Install it from claude.ai/download and it will connect automatically."
          );
        } else {
          showSetupResult(
            "ok",
            "Connected Claude Desktop (" + (res.config_path || "") + "). " + (res.restart_instruction || "Quit and reopen Claude Desktop.")
          );
        }
      } else {
        showSetupResult(
          "ok",
          "Created safe Claude Code sandbox at " + (res.sandbox_dir || "") + ". Open your terminal there and run plain `claude` (never use --dangerously-skip-permissions)."
        );
      }
      await loadSetupDoctor();
    } catch (err) {
      showSetupResult("err", err.message);
    }
  }

  async function checkDesktopShutdownSupport() {
    try {
      const r = await fetch("/api/health", { credentials: "same-origin" });
      if (!r.ok) return;
      const h = await r.json();
      if (h && h.version) {
        STATE.appVersion = String(h.version);
        _syncVersionLabels();
      }
      STATE.allowShutdown = Boolean(h && h.allow_shutdown);
      STATE.nativeWindow = Boolean((h && h.native_window) || (nativeMeta && nativeMeta.content === "1"));
      syncStopServerButtonVisibility();
    } catch (_e) {
      /* ignore */
    }
  }

  window.addEventListener("pywebviewready", syncStopServerButtonVisibility);

  async function loadPreferences() {
    try {
      const prefs = await api("/api/preferences");
      if (prefs && typeof prefs === "object") {
        STATE.preferences = Object.assign({}, STATE.preferences, prefs);
        if (prefs.text_size) {
          applyTextSize(prefs.text_size);
        }
      }
    } catch (_e) {
      /* keep defaults */
    }
  }

  async function boot() {
    bindEvents();
    syncAiStatusIndicator();
    startLlmHeartbeat();
    syncStopServerButtonVisibility();
    updateClientVisibility();
    const firmPromise = loadFirmOverview();
    const bgPromises = Promise.allSettled([loadPreferences(), initCalcTab(), detectLlms(), checkDesktopShutdownSupport(), loadLocalAiStatus()]);
    try {
      await firmPromise;
      let savedSlug = "";
      try {
        savedSlug = sessionStorage.getItem("local_cpa_active_slug") || localStorage.getItem("local_cpa_active_slug") || "";
      } catch (_e) {
        savedSlug = "";
      }
      const realWorkspaces = STATE.workspaces.filter((w) => w.slug !== "apex-plumbing-demo");
      if (savedSlug && STATE.workspaces.some((w) => w.slug === savedSlug)) {
        await selectWorkspace(savedSlug);
      } else if (realWorkspaces.length > 0) {
        await selectWorkspace(realWorkspaces[0].slug);
      } else if (STATE.workspaces.some((w) => w.slug === "apex-plumbing-demo")) {
        await selectWorkspace("apex-plumbing-demo");
      } else if (STATE.workspaces.length === 1) {
        await selectWorkspace(STATE.workspaces[0].slug);
      }
    } finally {
      STATE.bootComplete = true;
      updateClientVisibility();
    }
    await bgPromises;
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
