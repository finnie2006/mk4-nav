"use strict";
// MK4-kaartbouw: dunne UI boven webapp/server.py. Alle rekenwerk gebeurt in jobs op de server.

const $ = (s) => document.querySelector(s);
const esc = (x) => String(x ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const S = { info: null, gebied: null, laag: null, job: null, vanaf: 0, laatsteDry: null, kaart: null, tegelLaag: null, resLaag: null };

async function api(pad, body) {
  const opt = body ? { method: "POST", headers: { "Content-Type": "application/json", "X-MK4": "1" }, body: JSON.stringify(body) } : {};
  const r = await fetch(pad, opt);
  const j = await r.json();
  if (!r.ok) throw new Error(j.fout || r.statusText);
  return j;
}

// ------------------------------------------------------------------ schermen
function toon(naam) {
  document.querySelectorAll(".scherm").forEach((s) => s.classList.toggle("actief", s.id === naam));
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("actief", b.dataset.scherm === naam));
  if (naam === "selectie") { initKaart(); setTimeout(() => S.kaart.invalidateSize(), 50); }
  if (naam === "bouwen") toonGebied();
}
document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => toon(b.dataset.scherm)));

// ------------------------------------------------------------------ 1. inladen
const padTimer = {};
function controleerPad(veld, doel, verwacht) {
  clearTimeout(padTimer[veld]);
  padTimer[veld] = setTimeout(async () => {
    const p = $(veld).value.trim();
    const d = $(doel);
    if (!p) { d.textContent = ""; d.className = "info"; return; }
    try {
      const r = await api("/api/pad?p=" + encodeURIComponent(p));
      if (!r.bestaat) { d.textContent = "bestand niet gevonden"; d.className = "info fout"; return; }
      const gb = (r.grootte / 1e9).toFixed(2);
      if (!r.iso) { d.textContent = `${gb} GB, maar geen ISO 9660`; d.className = "info fout"; return; }
      const ok = !verwacht || r.volume_id === verwacht;
      d.textContent = `ISO 9660, volume ${r.volume_id}, ${gb} GB` + (ok ? "" : ` (verwacht ${verwacht})`);
      d.className = "info " + (ok ? "ok" : "fout");
    } catch (e) { d.textContent = e.message; d.className = "info fout"; }
  }, 300);
}
$("#src").addEventListener("input", () => { controleerPad("#src", "#srcinfo", "NAV_DB_21734"); S.laatsteDry = null; zetBouwknop(); });
$("#firmware").addEventListener("input", () => controleerPad("#firmware", "#fwinfo"));

$("#voorcheck").addEventListener("click", async () => {
  try {
    const p = { soort: "voorcheck", src: $("#src").value.trim(), firmware: $("#firmware").value.trim() || undefined };
    await startJob(p);
  } catch (e) { alert(e.message); }
});

function toonVoorcheck(r) {
  const vc = r.voorcheck;
  const d = $("#vcresultaat");
  if (!vc) { d.innerHTML = `<p class="status ${esc(r.status)}">${esc(r.status)}</p><p>${esc(r.reden || "")}</p>`; d.className = ""; return; }
  const rz = vc.ruimte || {};
  d.className = "";
  d.innerHTML = `<p class="status ${esc(r.status)}">${esc(r.status)}</p>
  <table>
    <tr><th>Volume</th><td>${esc(vc.volume_id)}</td></tr>
    <tr><th>Grootte</th><td class="getal">${(vc.grootte_bytes / 1e9).toFixed(2)} GB (${esc(vc.volume_sectoren)} sectoren)</td></tr>
    <tr><th>DB_0 / DB_1</th><td class="getal">${esc(vc.db0_bytes)} / ${esc(vc.db1_bytes)} bytes</td></tr>
    <tr><th>Pagina's</th><td class="getal">${esc(vc.paginas)}</td></tr>
    <tr><th>Eerder verhuisde tegels</th><td>${esc(Object.entries(vc.verhuisde_tegels || {}).map(([a, b]) => a + " → " + b).join(", ") || "geen")}</td></tr>
    <tr><th>Ruimte DVD5</th><td>${rz.past_dvd5 ? "past" : "past NIET"}, nog ${esc(rz.dvd5_rest_mb)} MB</td></tr>
    <tr><th>Ruimte DVD9</th><td>${rz.past_dvd9 ? "past" : "past NIET"}, nog ${esc(rz.dvd9_rest_mb)} MB</td></tr>
    <tr><th>Groei mogelijk</th><td>${vc.db1_laatste_extent ? "ja (DB_1 is het laatste bestand)" : "nee: DB_1 is niet het laatste bestand"}</td></tr>
    <tr><th>Pointerscan</th><td>${esc(vc.pointerscan)}</td></tr>
    ${vc.firmware ? `<tr><th>Firmware</th><td>${esc(vc.firmware.volume_id || "geen ISO")} (${esc(vc.firmware.pad)})</td></tr>` : ""}
  </table>
  ${r.status === "OK" ? '<button class="hoofd" onclick="toon(\'selectie\')">Verder naar selectie →</button>' : ""}`;
}

// ------------------------------------------------------------------ 2. selectie
function initKaart() {
  if (S.kaart) return;
  S.kaart = L.map("kaart", { doubleClickZoom: true }).setView([51.775, 5.94], 13);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>-bijdragers',
  }).addTo(S.kaart);
  S.tegelLaag = L.layerGroup().addTo(S.kaart);
  S.resLaag = L.layerGroup().addTo(S.kaart);
  S.diffLaag = L.layerGroup().addTo(S.kaart);
  S.kaart.on("moveend", laadTegels);
  tekenen();
}

function zetGebied(g) {
  if (S.laag) S.kaart.removeLayer(S.laag);
  S.gebied = g; S.laag = null;
  S.laatsteDry = null; zetBouwknop();
  if (!g) { $("#gebiedinfo").textContent = ""; return; }
  if (g.bbox) {
    const [w, s, e, n] = g.bbox;
    S.laag = L.rectangle([[s, w], [n, e]], { color: "#1f5fbf", weight: 2, fillOpacity: 0.06 }).addTo(S.kaart);
    const km = (e - w) * 111.32 * Math.cos(((s + n) / 2) * Math.PI / 180) * (n - s) * 110.57;
    $("#gebiedinfo").textContent = `rechthoek ${w.toFixed(4)}, ${s.toFixed(4)} – ${e.toFixed(4)}, ${n.toFixed(4)} (≈ ${km.toFixed(1)} km²)`;
  } else if (g.polygoon) {
    S.laag = L.polygon(g.polygoon.map(([x, y]) => [y, x]), { color: "#1f5fbf", weight: 2, fillOpacity: 0.06 }).addTo(S.kaart);
    $("#gebiedinfo").textContent = `vlak met ${g.polygoon.length} punten`;
  }
  $("#gebiedinfo").className = "info ok";
}

function tekenen() {
  const k = S.kaart;
  let modus = null, start = null, tijdelijk = null, punten = [];
  const stopModus = () => {
    modus = null; k.dragging.enable(); k.doubleClickZoom.enable();
    k.getContainer().style.cursor = "";
    $("#tekenrect").classList.remove("hoofd"); $("#tekenpoly").classList.remove("hoofd");
  };
  $("#tekenrect").onclick = () => { stopModus(); modus = "rect"; k.dragging.disable(); k.getContainer().style.cursor = "crosshair"; $("#tekenrect").classList.add("hoofd"); };
  $("#tekenpoly").onclick = () => { stopModus(); modus = "poly"; punten = []; k.doubleClickZoom.disable(); k.getContainer().style.cursor = "crosshair"; $("#tekenpoly").classList.add("hoofd"); };
  $("#wis").onclick = () => { stopModus(); if (tijdelijk) k.removeLayer(tijdelijk); tijdelijk = null; zetGebied(null); };
  k.on("mousedown", (e) => { if (modus !== "rect") return; start = e.latlng; });
  k.on("mousemove", (e) => {
    if (modus === "rect" && start) {
      if (tijdelijk) k.removeLayer(tijdelijk);
      tijdelijk = L.rectangle(L.latLngBounds(start, e.latlng), { color: "#1f5fbf", dashArray: "4", weight: 1 }).addTo(k);
    }
  });
  k.on("mouseup", (e) => {
    if (modus !== "rect" || !start) return;
    const b = L.latLngBounds(start, e.latlng);
    if (tijdelijk) k.removeLayer(tijdelijk); tijdelijk = null; start = null;
    stopModus();
    if (b.getEast() - b.getWest() > 1e-4) zetGebied({ bbox: [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()] });
  });
  k.on("click", (e) => {
    if (modus !== "poly") return;
    punten.push([e.latlng.lng, e.latlng.lat]);
    if (tijdelijk) k.removeLayer(tijdelijk);
    tijdelijk = L.polyline(punten.map(([x, y]) => [y, x]), { color: "#1f5fbf", dashArray: "4" }).addTo(k);
  });
  k.on("dblclick", () => {
    if (modus !== "poly") return;
    if (tijdelijk) k.removeLayer(tijdelijk); tijdelijk = null;
    const p = punten.slice(0, -1).length >= 3 ? punten.slice(0, -1) : punten;   // de dubbelklik telt ook als klik
    stopModus();
    if (p.length >= 3) zetGebied({ polygoon: p });
  });
}

async function laadTegels() {
  S.tegelLaag.clearLayers();
  if (!$("#toontegels").checked || S.kaart.getZoom() < 13) return;
  const b = S.kaart.getBounds();
  const lijst = await api(`/api/tegels?bbox=${b.getWest()},${b.getSouth()},${b.getEast()},${b.getNorth()}`);
  for (const t of lijst) {
    const [w, s, e, n] = t.bbox;
    L.rectangle([[s, w], [n, e]], { color: "#888", weight: 1, fill: false, dashArray: "2 3" })
      .bindTooltip(t.blok, { sticky: true })
      .on("click", () => {
        const ids = new Set($("#tegelids").value.split(/[ ,;]+/).filter(Boolean));
        ids.has(t.blok) ? ids.delete(t.blok) : ids.add(t.blok);
        $("#tegelids").value = [...ids].join(", "); S.laatsteDry = null; zetBouwknop();
      })
      .addTo(S.tegelLaag);
  }
}
$("#toontegels").addEventListener("change", laadTegels);

$("#zoekknop").addEventListener("click", zoek);
$("#zoek").addEventListener("keydown", (e) => { if (e.key === "Enter") zoek(); });
async function zoek() {
  const q = $("#zoek").value.trim();
  if (!q) return;
  const d = $("#zoekresultaten");
  d.textContent = "zoeken…";
  try {
    const r = await fetch("https://nominatim.openstreetmap.org/search?format=json&limit=6&q=" + encodeURIComponent(q));
    const lijst = await r.json();
    d.innerHTML = "";
    if (!lijst.length) d.textContent = "niets gevonden";
    for (const x of lijst) {
      const el = document.createElement("div");
      el.textContent = x.display_name;
      el.onclick = () => {
        const [s, n, w, e] = x.boundingbox.map(Number);
        S.kaart.fitBounds([[s, w], [n, e]]);
        zetGebied({ bbox: [w, s, e, n] });
        const nm = (x.name || q).toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9_.-]+/g, "_").slice(0, 40);
        if (nm) $("#naam").value = nm;
        d.innerHTML = "";
      };
      d.appendChild(el);
    }
  } catch (e) { d.textContent = "zoeken mislukt: " + e.message; }
}

document.querySelectorAll('input[name=osm]').forEach((r) => r.addEventListener("change", () => {
  $("#osmpad").disabled = document.querySelector('input[name=osm]:checked').value !== "bestand";
  S.laatsteDry = null; zetBouwknop();
}));
["#naam", "#osmpad", "#comp", "#tegelids", "#laag-namen", "#service", "#snap-aan", "#snap"].forEach((s) =>
  $(s).addEventListener("input", () => { S.laatsteDry = null; zetBouwknop(); }));
$("#naardryrun").addEventListener("click", () => toon("bouwen"));

// ------------------------------------------------------------------ 3. dry-run & bouwen
function parameters() {
  const p = { src: $("#src").value.trim(), firmware: $("#firmware").value.trim() || undefined, naam: $("#naam").value.trim() };
  if (S.gebied?.bbox) p.bbox = S.gebied.bbox;
  if (S.gebied?.polygoon) p.polygoon = S.gebied.polygoon;
  const t = $("#tegelids").value.trim();
  if (t) p.tegels = t;
  p.osm = document.querySelector('input[name=osm]:checked').value === "bestand" ? $("#osmpad").value.trim() : "overpass";
  p.lagen = ["wegen"].concat($("#laag-namen").checked ? ["namen"] : []);
  if ($("#service").checked) p.service = true;
  if ($("#snap-aan").checked) p.snap = Number($("#snap").value) || 40;
  if ($("#comp").value.trim()) p.comp = $("#comp").value.trim();
  return p;
}
const sleutel = (p) => JSON.stringify(p);

function toonGebied() {
  const p = parameters();
  const g = p.bbox ? `rechthoek ${p.bbox.map((x) => x.toFixed(4)).join(", ")}` : p.polygoon ? `vlak (${p.polygoon.length} punten)` : "";
  $("#samenvattinggebied").innerHTML = `Bron: <code>${esc(p.src || "-")}</code><br>Gebied: ${esc(g || "-")}${p.tegels ? " · tegels " + esc(p.tegels) : ""}
    <br>OSM: ${esc(p.osm)} · lagen: ${esc(p.lagen.join(", "))}${p.comp ? " · componenten " + esc(p.comp) : ""}`;
  zetBouwknop();
}

function zetBouwknop() {
  const ok = S.laatsteDry && S.laatsteDry === sleutel(parameters()) && !S.job;
  $("#bouw").disabled = !ok;
}

$("#dryrun").addEventListener("click", async () => {
  try { await startJob(Object.assign({ soort: "dryrun" }, parameters())); } catch (e) { alert(e.message); }
});
$("#bouw").addEventListener("click", async () => {
  const out = $("#out").value.trim();
  if (!out) { alert("Geef een naam voor het nieuwe image."); return; }
  try { await startJob(Object.assign({ soort: "bouw", out }, parameters())); } catch (e) { alert(e.message); }
});
$("#stop").addEventListener("click", async () => { if (S.job) await api(`/api/jobs/${S.job}/stop`, {}); });

async function startJob(p) {
  const r = await api("/api/jobs", p);
  S.job = r.id; S.vanaf = 0; S.jobParams = p;
  $("#log").innerHTML = ""; $("#stappen").innerHTML = ""; $("#uitkomst").innerHTML = "";
  if (p.soort !== "voorcheck") { $("#rapport").innerHTML = '<span class="leeg">Bezig…</span>'; toon("bouwen"); }
  else $("#vcresultaat").innerHTML = '<span class="leeg">Bezig… (zie ook het logboek onder 3)</span>';
  $("#stop").disabled = false; zetBouwknop();
  $("#jobstatus").textContent = `${p.soort} bezig`; $("#jobstatus").className = "pil bezig";
  volg();
}

const stappen = {};
async function volg() {
  if (!S.job) return;
  let r;
  try { r = await api(`/api/jobs/${S.job}?vanaf=${S.vanaf}`); } catch (e) { setTimeout(volg, 2000); return; }
  const log = $("#log");
  const onder = log.scrollTop + log.clientHeight >= log.scrollHeight - 30;
  for (const ev of r.log) {
    const el = document.createElement("div");
    if (ev.soort === "stap") { el.className = "kop"; el.textContent = `▶ ${ev.tekst}`; stappen[ev.stap] = "BEZIG"; }
    else if (ev.soort === "einde") { el.className = ev.status === "OK" ? "kop" : ev.status.toLowerCase(); el.textContent = `■ ${ev.stap}: ${ev.status}`; stappen[ev.stap] = ev.status; }
    else { el.className = ev.niveau || ""; el.textContent = `  ${ev.tekst}`; }
    log.appendChild(el);
  }
  if (onder) log.scrollTop = log.scrollHeight;
  S.vanaf = r.volgende;
  $("#logteller").textContent = `(${S.vanaf} regels)`;
  $("#stappen").innerHTML = Object.entries(stappen).filter(([k]) => r.log.length || true)
    .map(([k, v]) => `<li><span>${esc(k)}</span><span class="st ${esc(v)}">${esc(v)}</span></li>`).join("");
  if (r.bezig) { setTimeout(volg, 1000); return; }
  // klaar
  const job = S.job;
  S.job = null; $("#stop").disabled = true;
  $("#jobstatus").textContent = `${r.soort}: ${r.status}`; $("#jobstatus").className = "pil";
  for (const k in stappen) delete stappen[k];
  if (r.rapport) {
    $("#stappen").innerHTML = r.rapport.stappen.map((s) => `<li><span>${esc(s.stap)}</span><span class="st ${esc(s.status)}">${esc(s.status)} · ${esc(s.duur_s ?? "")} s</span></li>`).join("");
    if (r.soort === "voorcheck") toonVoorcheck(r.rapport);
    else toonRapport(r.rapport, job, r.soort);
    if (r.soort === "dryrun" && r.rapport.status === "OK") S.laatsteDry = sleutel(Object.fromEntries(Object.entries(S.jobParams).filter(([k]) => !["soort", "out"].includes(k))));
  } else {
    $("#uitkomst").innerHTML = `<p class="status FOUT">Job afgebroken</p>`;
  }
  zetBouwknop();
}

function toonRapport(r, job, soort) {
  const s = r.samenvatting || {};
  const ip = r.inpakken || {};
  const iso = ip.iso || {};
  const kaartje = (w, t) => `<div class="kaartje"><b>${esc(w)}</b><span>${esc(t)}</span></div>`;
  let h = `<p><span class="status ${esc(r.status)}">${esc(r.status)}</span>${r.reden ? " — " + esc(r.reden) : ""}
    · <a href="/api/jobs/${esc(job)}/rapport.html" target="_blank">volledig rapport</a></p>`;
  if (r.uitvoer && r.status === "OK" && soort === "bouw") {
    const naam = r.uitvoer.split("/").pop();
    h += `<p>Nieuw image: <code>${esc(r.uitvoer)}</code> (+ .cue) · <a href="/api/download?bestand=${encodeURIComponent(naam)}">downloaden</a></p>`;
  }
  if (r.samenvatting) {
    h += `<div class="kaartjes">
      ${kaartje(s.tegels_bijgewerkt, "tegels bijgewerkt")}${kaartje(s.tegels_in_place, "in place (0x01/zlib)")}
      ${kaartje(s.tegels_verhuisd, "verhuisd naar meer blokken")}${kaartje(s.nieuwe_segmenten, "nieuwe segmenten")}
      ${kaartje(s.nieuwe_km + " km", "nieuwe weglengte")}${kaartje(s.nieuwe_namen_index, "namen in de zoekindex")}
      ${kaartje(s.overgeslagen_componenten, "componenten overgeslagen")}
      ${kaartje((s.db1_groei_bytes / 1024).toFixed(1) + " KiB", "groei DB_1")}
      ${kaartje(s.past_dvd5 ? "ja" : "NEE", "past op DVD5")}</div>`;
  }
  if (r.tegels?.length) {
    h += `<h3>Tegels</h3><table><tr><th>Blok</th><th>Status</th><th>Comp.</th><th>Segm.</th><th>Inpakken</th><th>Namen / reden</th></tr>`;
    for (const t of r.tegels) {
      h += `<tr><td><code>${esc(t.blok)}</code>${t.nieuw_blok ? " → <code>" + esc(t.nieuw_blok) + "</code>" : ""}</td>
        <td class="st ${esc(t.status)}">${esc(t.status)}${t.verhuizen ? " · verhuizen" : ""}</td>
        <td>${esc((t.componenten || []).map((c) => "#" + c).join(" "))}</td><td class="getal">${esc(t.segmenten ?? "")}</td>
        <td>${esc(t.inpakken || "")}</td><td>${esc((t.nieuwe_namen || []).join(", ") || t.reden || "")}</td></tr>`;
    }
    h += `</table>`;
  }
  if (ip.keten?.length) {
    h += `<h3>Verhuizingen (ketting)</h3><table><tr><th>Niveau</th><th>Blok</th><th>Nieuw</th><th>Blokken</th><th>Vondsten / reden</th></tr>`;
    for (const k of ip.keten) h += `<tr><td>${esc(k.niveau)}</td><td><code>${esc(k.blok)}</code></td><td><code>${esc(k.nieuw || "")}</code></td><td>${esc(k.blokken || "")}</td><td>${esc(k.reden || Object.entries(k.vondsten || {}).map(([a, b]) => a + " " + b).join(", "))}</td></tr>`;
    h += `</table>`;
  }
  if (iso.volume_nieuw) h += `<p>ISO: DB_1 ${esc(iso.db1_oud)} → ${esc(iso.db1_nieuw)} bytes (+${esc(iso.groei_bytes)}), volume ${esc(iso.volume_oud)} → ${esc(iso.volume_nieuw)} sectoren, DVD5-rest ${esc(iso.dvd5_rest_mb)} MB, isoinfo ${iso.isoinfo_ok ? "ok" : "FOUT"}</p>`;
  if (r.namen?.length) {
    h += `<h3>Zoekindex</h3><table><tr><th>Naam</th><th>Tegel</th><th>Status</th><th>Stadslijst / reden</th></tr>`;
    for (const n of r.namen) h += `<tr><td>${esc(n.naam)}</td><td><code>${esc(n.tegel)}</code></td><td class="st ${esc(n.status)}">${esc(n.status)}</td><td>${esc(n.pagina || n.reden || "")}</td></tr>`;
    h += `</table>`;
  }
  if (r.overgeslagen?.length) {
    h += `<details><summary>${r.overgeslagen.length} overgeslagen componenten</summary><table><tr><th>#</th><th>Klasse</th><th>Lengte</th><th>Namen</th><th>Reden</th></tr>`;
    for (const o of r.overgeslagen) h += `<tr><td>${esc(o.component)}</td><td>${esc(o.klasse)}</td><td class="getal">${esc(Math.round(o.lengte))} m</td><td>${esc((o.namen || []).filter(Boolean).join(", "))}</td><td>${esc(o.reden)}</td></tr>`;
    h += `</table></details>`;
  }
  if (r.diff) {
    h += `<h3>Diff vóór/na <span class="klein">(ontwikkeling)</span></h3>`;
    for (const t of r.diff.tegels) {
      const tel = Object.entries(t.tellingen || {}).map(([k, v]) => `${v} ${k}`).join(", ");
      const sec = Object.entries(t.secties || {}).filter(([, v]) => v.voor !== v.na).map(([k, v]) => `${k} ${v.voor} → ${v.na}`).join(" · ");
      h += `<p><code>${esc(t.tegel)}</code>${t.nieuw_blok ? " → <code>" + esc(t.nieuw_blok) + "</code>" : ""}: ${esc(tel)};
        uitgepakt ${esc(t.bytes_uitgepakt.voor)} → ${esc(t.bytes_uitgepakt.na)} B<br><span class="klein">${esc(sec)}</span>
        ${t.namen_nieuw?.length ? "<br><span class='klein'>nieuwe namen: " + esc(t.namen_nieuw.join(", ")) + "</span>" : ""}</p>`;
    }
    h += `<p><button id="diffkaart">Diff op de kaart tonen</button>
      <label class="vink inline"><input type="checkbox" id="diffzelfde"> ook ongewijzigde segmenten</label>
      · <a href="/api/jobs/${esc(job)}/diff.json" download="diff_${esc(job)}.json">diff.json</a></p>`;
    const pg = r.diff.paginas || [];
    const groep = {};
    for (const p of pg) { const k = `${p.type} ${p.soort}: ${p.reden.startsWith("naam") ? "nieuwe naam" : p.reden}`; groep[k] = (groep[k] || 0) + 1; }
    h += `<details><summary>${pg.length} gewijzigde pagina's: ${esc(Object.entries(groep).map(([k, v]) => v + "× " + k).join("; "))}</summary>
      <table><tr><th>Blok</th><th>Type</th><th>Compressie</th><th>Blokken</th><th>Uitgepakt</th><th>Bytes anders</th><th>Eerste verschil</th><th>Reden</th></tr>`;
    for (const p of pg) h += `<tr><td><code>${esc(p.blok)}</code></td><td>${esc(p.type)} ${esc(p.soort)}</td><td>${esc(p.compressie.voor)} → ${esc(p.compressie.na)}</td>
      <td class="getal">${esc(p.blokken)}</td><td class="getal">${esc(p.uitgepakt.voor)} → ${esc(p.uitgepakt.na)}</td><td class="getal">${esc(p.bytes_anders)}</td>
      <td><code>${esc(p.eerste_verschil ?? "")}</code></td><td>${esc(p.reden)}</td></tr>`;
    h += `</table></details>`;
    if (r.diff.verhuisd?.length) h += `<p class="klein">Verhuisd: ${esc(r.diff.verhuisd.map((v) => `${v.van} → ${v.naar} (${v.type}, ${v.blokken} blokken)`).join("; "))}</p>`;
  }
  $("#rapport").innerHTML = h; $("#rapport").className = "";
  if (r.diff) $("#diffkaart").addEventListener("click", () => toonDiff(job, $("#diffzelfde").checked));
  // tegels op de kaart kleuren
  if (S.kaart && r.tegels) {
    S.resLaag.clearLayers();
    for (const t of r.tegels) {
      if (!t.bbox) continue;
      const [w, so, e, n] = t.bbox;
      const kleur = t.status === "OVERGESLAGEN" ? "#888" : t.status !== "OK" ? "#b00020" : t.verhuizen ? "#b35c00" : "#1b7f3b";
      L.rectangle([[so, w], [n, e]], { color: kleur, weight: 2, fillOpacity: 0.08 }).bindTooltip(`${t.blok}: ${t.status}${t.verhuizen ? " (verhuizen)" : ""}`).addTo(S.resLaag);
    }
  }
}

// ------------------------------------------------------------------ diff op de kaart
const DIFFKLEUR = { nieuw: "#1b7f3b", weg: "#b00020", gewijzigd: "#d97706", zelfde: "#8a94a3" };
async function toonDiff(job, metZelfde) {
  let d;
  try { d = await (await fetch(`/api/jobs/${encodeURIComponent(job)}/diff.json`)).json(); }
  catch (e) { alert("diff.json niet te laden: " + e.message); return; }
  toon("selectie");
  S.diffLaag.clearLayers();
  const feats = d.tegels.flatMap((t) => t.features).filter((f) => metZelfde || f.properties.status !== "zelfde");
  const laag = L.geoJSON({ type: "FeatureCollection", features: feats }, {
    style: (f) => ({ color: DIFFKLEUR[f.properties.status], weight: f.properties.status === "zelfde" ? 2 : 5,
                     opacity: f.properties.status === "zelfde" ? 0.6 : 0.9, dashArray: f.properties.status === "weg" ? "6 4" : null }),
    onEachFeature: (f, l) => {
      const p = f.properties;
      l.bindTooltip(`<b>${esc(p.status)}</b> ${esc(p.naam || "(naamloos)")}<br>tegel ${esc(p.tegel)} S4 ${esc(p.off)}${p.was_off && p.was_off !== p.off ? " (was " + esc(p.was_off) + ")" : ""}
        <br>klasse ${esc(p.klasse)}, ${esc(p.lengte_m)} m${p.was ? "<br>was: klasse " + esc(p.was.klasse) + ", " + esc(p.was.naam || "-") : ""}`, { sticky: true });
    },
  }).addTo(S.diffLaag);
  if (!S.diffLegenda) {
    S.diffLegenda = L.control({ position: "bottomleft" });
    S.diffLegenda.onAdd = () => {
      const div = L.DomUtil.create("div", "legenda");
      div.innerHTML = Object.entries(DIFFKLEUR).map(([k, c]) => `<span><i style="background:${c}"></i>${k}</span>`).join("") +
        `<button title="diff verbergen">×</button>`;
      div.querySelector("button").addEventListener("click", () => { S.diffLaag.clearLayers(); S.diffLegenda.remove(); S.diffLegenda = null; });
      return div;
    };
    S.diffLegenda.addTo(S.kaart);
  }
  const kern = L.geoJSON({ type: "FeatureCollection", features: feats.filter((f) => f.properties.status !== "zelfde") });
  const b = kern.getLayers().length ? kern.getBounds() : laag.getBounds();
  if (b.isValid()) S.kaart.fitBounds(b.pad(0.3));
}

// ------------------------------------------------------------------ start
(async function start() {
  try {
    S.info = await api("/api/info");
    $("#src").value = S.info.standaard_src || "";
    $("#firmware").value = S.info.standaard_firmware || "";
    $("#images").innerHTML = S.info.images.map((i) => `<option value="${esc(i.pad)}">`).join("");
    $("#osmlijst").innerHTML = S.info.osm.map((p) => `<option value="${esc(p)}">`).join("");
    controleerPad("#src", "#srcinfo", "NAV_DB_21734");
    controleerPad("#firmware", "#fwinfo");
    // een eventueel lopende job weer volgen
    const jobs = await api("/api/jobs");
    const loopt = jobs.find((j) => j.bezig);
    if (loopt) { S.job = loopt.id; S.vanaf = 0; S.jobParams = loopt.params; $("#stop").disabled = false; volg(); }
  } catch (e) { alert("Server niet bereikbaar: " + e.message); }
})();
