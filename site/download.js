(() => {
  const ua = (navigator.userAgent || "").toLowerCase();
  const plat = (navigator.platform || "").toLowerCase();

  function highlightOs(targetKey, label) {
    const cards = document.querySelectorAll("[data-os-card]");
    cards.forEach((card) => {
      const key = card.getAttribute("data-os-card");
      const isMatch = key === targetKey;
      card.classList.toggle("dl-card-recommended", isMatch);
      const btn = card.querySelector("[data-os-btn]");
      if (btn) {
        btn.classList.toggle("btn-primary", isMatch);
        btn.classList.toggle("btn-secondary", !isMatch);
      }
      const badge = card.querySelector("[data-os-badge]");
      if (badge && isMatch && label) {
        badge.textContent = label;
        badge.classList.add("dl-badge-active");
      }
    });
  }

  if (/iphone|ipad|ipod|android/.test(ua)) {
    return;
  }

  if (ua.includes("win") || plat.includes("win")) {
    highlightOs("windows", "Recommended for Your Windows PC");
    return;
  }

  if (ua.includes("mac") || plat.includes("mac")) {
    if (navigator.userAgentData && typeof navigator.userAgentData.getHighEntropyValues === "function") {
      navigator.userAgentData
        .getHighEntropyValues(["architecture"])
        .then((vals) => {
          const arch = String((vals && vals.architecture) || "").toLowerCase();
          if (arch === "x86") {
            highlightOs("mac-intel", "Recommended for Your Intel Mac");
          } else {
            highlightOs("mac-arm64", "Recommended for Your Mac (Apple Chip)");
          }
        })
        .catch(() => {
          highlightOs("mac-arm64", "Recommended for Most Macs (M1-M4)");
        });
    } else {
      highlightOs("mac-arm64", "Recommended for Most Macs (M1-M4)");
    }
  }
})();
