"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const show = (one) => {
    $("inbox").classList.toggle("one", one);
    $("with").setAttribute("aria-pressed", String(one)); $("without").setAttribute("aria-pressed", String(!one));
    for (const li of document.querySelectorAll("#inbox li:not(.kept)")) li.setAttribute("aria-hidden", String(one));
    $("verdict").textContent = one ? "Alice claimed Josh first. The other five were told: Taken."
      : "Six messages from one company. Josh stops answering all of them.";
  };
  $("with").addEventListener("click", () => show(true));
  $("without").addEventListener("click", () => show(false));
  $("mcp").textContent = location.origin + "/mcp";
  fetch("/api/health").then((r) => r.json()).then((h) => {
    if (h.repo) for (const e of document.querySelectorAll("[data-repo]")) { e.hidden = false; if (e.href !== undefined) e.href = h.repo; }
    if (h.checkout) { $("buy").href = h.checkout; $("buy").textContent = "Get Team"; }
  }).catch(() => {});
})();
