(() => {
  const btn = document.getElementById("btnCopyMcp");
  const code = document.getElementById("mcpCmdCode");
  if (!btn || !code) return;
  btn.addEventListener("click", async () => {
    const txt = (code.textContent || "").trim();
    if (!txt) return;
    try {
      await navigator.clipboard.writeText(txt);
      const orig = btn.textContent;
      btn.textContent = "Copied";
      btn.setAttribute("data-copied", "true");
      setTimeout(() => {
        btn.textContent = orig;
        btn.removeAttribute("data-copied");
      }, 1600);
    } catch (_) {
      const sel = window.getSelection();
      const range = document.createRange();
      range.selectNodeContents(code);
      if (sel) {
        sel.removeAllRanges();
        sel.addRange(range);
      }
    }
  });
})();
