const $ = (q) => document.querySelector(q);
const all = (q) => document.querySelectorAll(q);

// One view at a time: the devices, or one device. The address keeps it, so links and Back work.
const title = document.title;
function show(first) {
  const target = document.getElementById(decodeURIComponent(location.hash.slice(1)));
  const panel = target?.closest(".panel");
  $("#home").hidden = !!panel;
  all(".panel").forEach((p) => { p.hidden = p !== panel; });
  document.title = panel ? `${panel.dataset.title} · ${title}` : title;
  if (first && !panel) return;
  scrollTo(0, 0);
  (panel ?? $("#home")).querySelector("h1, h2").focus({ preventScroll: true });
}
addEventListener("hashchange", () => show(false));
show(true);
addEventListener("load", () => { if (location.hash) scrollTo(0, 0); });

// The chosen answer decides what the Flash button installs. A question that can wipe settings has no default.
for (const button of all("esp-web-install-button")) {
  const radios = all(`input[name="${button.dataset.fw}"]`);
  const go = button.querySelector(".go");
  const hint = button.parentElement.querySelector(".answer");
  const sync = () => radios.forEach((r) => {
    if (!r.checked) return;
    button.setAttribute("manifest", r.value);
    go.disabled = false;
    if (hint) hint.hidden = true;
  });
  // The installer listens on its own slot, so a click while disabled must not reach it.
  button.addEventListener("click", (e) => { if (go.disabled) e.stopPropagation(); }, true);
  radios.forEach((r) => r.addEventListener("change", sync));
  sync(); // browsers restore the choice on reload
}

const said = $("#said");
for (const b of all("[data-copy]")) {
  const label = b.innerHTML;
  b.addEventListener("click", async () => {
    let ok = true;
    try { await navigator.clipboard.writeText(b.dataset.copy); } catch { ok = false; }
    if (!ok) { prompt("Copy this command:", b.dataset.copy); return; }
    b.textContent = "Copied";
    said.textContent = "Copied. Paste it in a terminal on the Cardputer Zero.";
    setTimeout(() => { b.innerHTML = label; said.textContent = ""; }, 1800);
  });
}

const search = $("#q");
function filter() {
  const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
  const group = $("input[name=group]:checked").value;
  let found = 0;
  for (const g of all(".group")) {
    let here = 0;
    for (const app of g.querySelectorAll(".app")) {
      const text = app.querySelector(".about").textContent.toLowerCase();
      app.hidden = (group && g.dataset.group !== group) || !words.every((w) => text.includes(w));
      if (!app.hidden) here++;
    }
    g.hidden = !here;
    found += here;
  }
  $("#none").hidden = found > 0;
}
search.addEventListener("input", filter);
all("input[name=group]").forEach((r) => r.addEventListener("change", filter));
filter();

await customElements.whenDefined("esp-web-install-button");
if ($("esp-web-install-button[install-unsupported]")) {
  all(".cannot").forEach((e) => { e.hidden = false; });
  all(".can").forEach((e) => { e.hidden = true; });
}
