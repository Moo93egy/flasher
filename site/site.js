for (const box of document.querySelectorAll("[data-confirm]")) {
  const buttons = document.querySelectorAll(`[data-for="${box.dataset.confirm}"]`);
  const sync = () => buttons.forEach((b) => { b.disabled = !box.checked; });
  box.addEventListener("change", sync);
  sync(); // browsers restore ticks on reload
}

// The installer listens on its slot, so a click on a disabled button must not reach it.
document.addEventListener("click", (e) => {
  const go = e.target.closest?.(".go");
  if (go?.disabled) { e.preventDefault(); e.stopPropagation(); }
}, true);

const said = document.getElementById("said");
for (const b of document.querySelectorAll("[data-copy]")) {
  const label = b.innerHTML;
  b.addEventListener("click", async () => {
    let ok = true;
    try { await navigator.clipboard.writeText(b.dataset.copy); } catch { ok = false; }
    if (!ok) { prompt("Copy this command:", b.dataset.copy); return; }
    b.textContent = said.textContent = "Copied";
    setTimeout(() => { b.innerHTML = label; said.textContent = ""; }, 1800);
  });
}

await customElements.whenDefined("esp-web-install-button");
if (document.querySelector("esp-web-install-button[install-unsupported]")) {
  document.querySelector(".unsupported").hidden = false;
  document.querySelectorAll(".confirm").forEach((c) => { c.hidden = true; });
}
