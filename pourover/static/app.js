// Everything works without this file. It only shows fresh tasks when you come back, and says when a form is sending.
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && document.body.hasAttribute("data-fresh")) location.reload();
});
document.addEventListener("submit", (e) => {
  const b = e.target.querySelector("[data-busy]");
  if (b) { b.dataset.idle = b.textContent; b.textContent = b.dataset.busy; b.disabled = true; }
});
window.addEventListener("pageshow", (e) => {
  if (!e.persisted) return;
  if (document.body.hasAttribute("data-fresh")) location.reload();
  for (const b of document.querySelectorAll("[data-idle]")) { b.textContent = b.dataset.idle; b.disabled = false; }
});
