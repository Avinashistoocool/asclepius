/* Sanjaya web GCS. Polls /api/state; every asset and tile comes from this laptop (127.0.0.1). Vanilla JS + Leaflet. */
(function () {
  "use strict";
  const POLL_MS = 500, VIDEO_MS = 200, FRAME_W = 1280, FRAME_H = 720, SLOW_MS = 500, LOG_KEEP = 500;
  const MIN_BATT = 80, DEFAULT_SURVIVORS = 10;
  const COLORS = ["#2fd6c9", "#6aa8ff", "#c79bff", "#7ee08a", "#ff8fb1", "#f2d36b", "#ff9f5a", "#9be7ff"];
  const ICON_SEARCH = '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/></svg>';
  const ICON_DELIVER = '<svg viewBox="0 0 24 24"><path d="M4 8l8-4 8 4v8l-8 4-8-4z"/><path d="M4 8l8 4 8-4M12 12v8"/></svg>';
  const PHASES = ["SETUP", "READY", "SEARCH", "DELIVER", "RECALL", "DONE"];
  const SV_COL = { CANDIDATE: "--s-cand", CONFIRMED: "--s-conf", ASSIGNED: "--s-asg", DELIVERED: "--s-del", REJECTED: "--s-rej" };
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fix = (v, n) => (v == null || isNaN(v) ? "-" : Number(v).toFixed(n));
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();

  let S = null, online = false, fleetKey = "", colorOf = {}, nameOf = {}, tiles = {};
  let draft = null, drawing = false, fitted = false, countTouched = false;

  // ------------------------------------------------------------------ theme
  const savedTheme = localStorage.getItem("sanjaya.theme");
  if (savedTheme) document.documentElement.dataset.theme = savedTheme;
  function toggleTheme() {
    const t = document.documentElement.dataset.theme === "sun" ? "dark" : "sun";
    document.documentElement.dataset.theme = t;
    localStorage.setItem("sanjaya.theme", t);
    grid.redraw();
    if (window.Sanjaya3D) Sanjaya3D.retheme();
    if (S) render();
  }

  // ------------------------------------------------------------------ map (offline tiles over a grid fallback)
  // zoomSnap 0 = continuous zoom, so wheel / pinch steps glide instead of jumping whole levels.
  const map = L.map("map", { zoomControl: true, attributionControl: false, maxZoom: 22, minZoom: 3, zoomSnap: 0, zoomDelta: 1,
    scrollWheelZoom: false, touchZoom: true, dragging: true, inertia: true }).setView([28.5466, 77.193], 17);
  // Wheel / trackpad, smooth and toward the cursor:
  //  * mouse wheel (line steps or >= 50 px notches) -> zoom
  //  * ctrl+wheel = Chrome/Edge trackpad pinch (and ctrl+mouse wheel) -> zoom; preventDefault stops page zoom
  //  * two-finger trackpad scroll (small / fractional / sideways deltas) -> pan
  const wheelNav = (function () {
    let goal = null, anchor = null, raf = 0, padUntil = 0;
    function step() {
      raf = 0;
      if (goal == null) return;
      const z = map.getZoom(), dz = goal - z;
      if (Math.abs(dz) < 0.004) { map.setZoomAround(anchor, goal, { animate: false }); goal = null; return; }
      map.setZoomAround(anchor, z + dz * 0.32, { animate: false });
      raf = requestAnimationFrame(step);
    }
    function zoomBy(dz, pt) {
      const base = goal == null ? map.getZoom() : goal;
      goal = Math.max(map.getMinZoom(), Math.min(map.getMaxZoom(), base + dz));
      anchor = pt;
      if (!raf) raf = requestAnimationFrame(step);
    }
    map.getContainer().addEventListener("wheel", (e) => {
      e.preventDefault();
      const px = e.deltaMode === 1 ? 40 : e.deltaMode === 2 ? 800 : 1;
      const dx = e.deltaX * px, dy = e.deltaY * px, now = performance.now();
      const pt = map.mouseEventToContainerPoint(e);
      if (e.ctrlKey) return zoomBy(-dy * 0.01, pt);
      const pad = e.deltaMode === 0 && (dx !== 0 || dy % 1 !== 0 || Math.abs(dy) < 50);
      if (pad || now < padUntil) {
        padUntil = now + 220;
        if (goal != null) { goal = null; }
        return map.panBy([dx, dy], { animate: false });
      }
      zoomBy(-Math.sign(dy) * Math.min(1, Math.abs(dy) / 100) * 0.5, pt);
    }, { passive: false });
    return { zoomBy: zoomBy };
  })();
  window.SanjayaMap = map;
  document.addEventListener("wheel", (e) => { if (e.ctrlKey) e.preventDefault(); }, { passive: false });
  const Grid = L.GridLayer.extend({
    createTile: function (c) {
      const t = document.createElement("canvas"), s = this.getTileSize();
      t.width = s.x; t.height = s.y;
      const g = t.getContext("2d");
      g.fillStyle = css("--map-bg"); g.fillRect(0, 0, s.x, s.y);
      g.strokeStyle = css("--grid"); g.strokeRect(0, 0, s.x, s.y);
      g.fillStyle = css("--grid-txt"); g.font = "10px sans-serif"; g.fillText(c.z + "/" + c.x + "/" + c.y, 4, 12);
      return t;
    },
  });
  const grid = new Grid({ maxZoom: 22 }).addTo(map);
  // Offline basemaps from data/tiles/*.mbtiles (scripts/fetch_tiles.py). Past the cached max zoom Leaflet scales the
  // deepest parent tile up (maxNativeZoom); a missing tile is an empty 204 and the grid shows through.
  let BASEMAPS = ["satellite", "streets", "none"];
  let tileIndex = {}, baseName = localStorage.getItem("sanjaya.basemap"), baseLayer = null;
  function setBasemap(name, quiet) {
    if (name !== "none" && !tileIndex[name]) name = "none";
    baseName = name;
    if (baseLayer) { map.removeLayer(baseLayer); baseLayer = null; }
    const m = tileIndex[name];
    if (m) {
      const opt = { maxZoom: 22, maxNativeZoom: m.maxzoom, minNativeZoom: m.minzoom, keepBuffer: 4, className: "base-tiles" };
      if (m.bounds) opt.bounds = L.latLngBounds([m.bounds[1], m.bounds[0]], [m.bounds[3], m.bounds[2]]);
      baseLayer = L.tileLayer("/tiles/" + name + "/{z}/{x}/{y}", opt).addTo(map);
      baseLayer.bringToBack(); grid.bringToBack();
    }
    document.querySelectorAll("#basemap button").forEach((b) => {
      const on = b.dataset.base === name;
      b.classList.toggle("on", on); b.setAttribute("aria-pressed", on ? "true" : "false");
    });
    document.body.dataset.basemap = name;
    if (window.Sanjaya3D) Sanjaya3D.basemap(m ? name : null, m || null);
    if (!quiet) toast("Map: " + name + (m ? " (offline z" + m.minzoom + "-" + m.maxzoom + ")" : ""));
  }
  function cycleBasemap() {
    const avail = BASEMAPS.filter((n) => n === "none" || tileIndex[n]);
    setBasemap(avail[(avail.indexOf(baseName) + 1) % avail.length]);
  }
  function loadTileIndex() {
    fetch("/tiles/index.json", { cache: "no-store" }).then((r) => r.json()).then((ix) => {
      tileIndex = {};
      (ix.layers || []).forEach((l) => (tileIndex[l.name] = l));
      // Extra cached layers (e.g. "ortho" from fetch_tiles.py --from-geotiff) get their own button before "None".
      const pill = document.getElementById("basemap"), none = pill.querySelector("[data-base=none]");
      Object.keys(tileIndex).forEach((n) => {
        if (pill.querySelector('[data-base="' + n + '"]')) return;
        const b = document.createElement("button");
        b.type = "button"; b.dataset.base = n; b.textContent = n.charAt(0).toUpperCase() + n.slice(1);
        b.onclick = () => { setBasemap(n); localStorage.setItem("sanjaya.basemap", baseName); };
        pill.insertBefore(b, none);
      });
      BASEMAPS = [...pill.querySelectorAll("button")].map((b) => b.dataset.base);
      document.querySelectorAll("#basemap button").forEach((b) => {
        const n = b.dataset.base, have = n === "none" || !!tileIndex[n];
        b.disabled = !have;
        b.title = have ? (n === "none" ? "No basemap, grid only (M)" : n + " tiles, cached z" + tileIndex[n].minzoom + "-" + tileIndex[n].maxzoom + " (M)")
          : n + " not cached: run scripts/fetch_tiles.py while online";
      });
      setBasemap(baseName && (baseName === "none" || tileIndex[baseName]) ? baseName : (ix.default || "none"), true);
    }).catch(() => setTimeout(loadTileIndex, 3000));
  }
  document.querySelectorAll("#basemap button").forEach((b) => {
    b.onclick = () => { setBasemap(b.dataset.base); localStorage.setItem("sanjaya.basemap", baseName); };
  });
  loadTileIndex();
  map.createPane("cov").style.zIndex = 390;
  const lyr = {
    cov: L.layerGroup().addTo(map), boundary: L.layerGroup().addTo(map), plan: L.layerGroup().addTo(map),
    trk: L.layerGroup().addTo(map), surv: L.layerGroup().addTo(map), drones: L.layerGroup().addTo(map),
    draw: L.layerGroup().addTo(map),
  };
  const tracks = {}, covTracks = {}, droneMk = {}, sweep = {};
  document.querySelectorAll(".legend input[data-layer]").forEach((cb) => {
    cb.onchange = () => (cb.checked ? map.addLayer(lyr[cb.dataset.layer]) : map.removeLayer(lyr[cb.dataset.layer]));
  });
  const mPerPx = (lat) => 40075016.686 * Math.cos(lat * Math.PI / 180) / Math.pow(2, map.getZoom() + 8);
  function fitMission() {
    const pts = (draft && draft.length ? draft : null) || (S && S.mission && S.mission.boundary) ||
      ((S && S.drones) || []).filter((d) => d.lat != null).map((d) => [d.lat, d.lon]);
    if (pts && pts.length) map.fitBounds(L.latLngBounds(pts).pad(0.12));
  }

  // ------------------------------------------------------------------ toast / modal
  function toast(text, bad) {
    const t = $("toast");
    t.textContent = text; t.className = "toast" + (bad ? " bad" : "");
    clearTimeout(toast.h); toast.h = setTimeout(() => t.classList.add("hidden"), 4500);
  }
  let modalDone = null;
  function confirmBox(title, html, okText, kind) {
    $("m-title").textContent = title; $("m-body").innerHTML = html;
    const ok = $("m-ok"); ok.textContent = okText; ok.className = "btn " + (kind || "");
    $("modal").classList.remove("hidden"); ok.focus();
    return new Promise((res) => { modalDone = (v) => { $("modal").classList.add("hidden"); modalDone = null; res(v); }; });
  }
  $("m-ok").onclick = () => modalDone && modalDone(true);
  $("m-cancel").onclick = () => modalDone && modalDone(false);
  $("modal").onclick = (e) => { if (e.target === $("modal") && modalDone) modalDone(false); };
  const help = (on) => $("help").classList.toggle("hidden", !on);
  $("b-help").onclick = () => help(true);
  $("h-close").onclick = () => help(false);
  $("help").onclick = (e) => { if (e.target === $("help")) help(false); };
  $("b-theme").onclick = toggleTheme;

  // ------------------------------------------------------------------ commands
  async function send(cmd, args) {
    try {
      const r = await fetch("/api/cmd", {
        method: "POST", headers: { "Content-Type": "application/json", "X-Sanjaya": "1" },
        body: JSON.stringify({ cmd: cmd, args: args || {} }),
      });
      const j = await r.json();
      const text = cmd + (j.ok ? " accepted" : " refused") + (j.detail ? ": " + j.detail : "");
      toast(text, !j.ok); localEvent(j.ok ? "INFO" : "ERROR", text);
      return j.ok;
    } catch (e) {
      const text = cmd + ": no answer from Sanjaya (" + e + ")";
      toast(text, true); localEvent("ERROR", text); return false;
    }
  }
  const phase = () => (S && S.mission ? S.mission.phase : null);
  const preStart = () => !S || !S.mission || phase() === "SETUP" || phase() === "READY";
  function survivorsArgs() {
    const n = Math.max(1, Math.min(99, parseInt($("survivors").value, 10) || DEFAULT_SURVIVORS));
    $("survivors").value = n;
    return { survivors_expected: n, count_uncertain: $("uncertain").checked };
  }
  async function doLoad() {
    if (!preStart()) { toast("LOAD is locked after START", true); return; }
    if (drawing) finishDrawing();
    if (!draft || draft.length < 3) { toast("Draw or import a search area first (at least 3 points)", true); startDrawing(); return; }
    const args = Object.assign({ boundary: draft }, survivorsArgs());
    if (await send("LOAD", args)) { clearDraft(); fitted = false; }
  }
  async function doStart() {
    if (phase() !== "READY") { toast("START is blocked: see the pre-flight checklist", true); return; }
    const m = S.mission, n = m.survivors_expected != null ? m.survivors_expected : $("survivors").value;
    const unc = m.count_uncertain != null ? m.count_uncertain : $("uncertain").checked;
    const ok = await confirmBox("Start the mission?",
      "<p><b>" + S.fleet.drones.length + " drones</b> will arm and take off. Expecting <b>" + esc(n) + " survivors</b>" +
      (unc ? " (count uncertain: full coverage)" : "") + ".</p><p>After START only <b>RECALL</b> and <b>ABORT</b> are available.</p>",
      "START", "go");
    if (ok) send("START");
  }
  async function doRecall() {
    if ($("b-recall").disabled) return;
    if (await confirmBox("Recall all drones?", "<p>Stops the mission. Every drone <b>returns to launch</b> and lands.</p>", "RECALL", "warn")) send("RECALL");
  }
  async function doAbort() {
    if ($("b-abort").disabled) return;
    if (await confirmBox("ABORT — land in place?", "<p>Every drone <b>LANDs where it is, now</b>. Use only for an emergency.</p>", "ABORT: LAND NOW", "danger")) send("ABORT");
  }
  $("b-load").onclick = doLoad;
  $("b-start").onclick = doStart;
  $("b-recall").onclick = doRecall;
  $("b-abort").onclick = doAbort;

  // ------------------------------------------------------------------ area drawing / KML import
  function startDrawing() {
    if (!preStart()) return;
    drawing = true; if (!draft) draft = [];
    $("map").classList.add("drawing"); $("draw-hint").classList.remove("hidden"); $("t-draw").classList.add("on");
    redrawDraft(); renderFlow();
  }
  function finishDrawing() {
    drawing = false;
    $("map").classList.remove("drawing"); $("draw-hint").classList.add("hidden"); $("t-draw").classList.remove("on");
    if (draft && !draft.length) draft = null;
    redrawDraft(); renderFlow();
  }
  function clearDraft() { draft = null; finishDrawing(); }
  function redrawDraft() {
    lyr.draw.clearLayers();
    $("draw-info").textContent = draft ? draft.length + " point" + (draft.length === 1 ? "" : "s") + (draft.length >= 3 ? " · " + areaHa(draft) + " ha" : "") : "";
    if (!draft || !draft.length) return;
    const acc = css("--acc");
    L.polygon(draft, { color: acc, weight: 3, dashArray: "8 6", fillColor: acc, fillOpacity: 0.12 }).addTo(lyr.draw);
    draft.forEach((p, i) => {
      const mk = L.marker(p, { draggable: true, icon: L.divIcon({ className: "", html: '<div class="vtx"></div>', iconSize: [0, 0] }) });
      mk.on("drag", (e) => { draft[i] = [e.latlng.lat, e.latlng.lng]; });
      mk.on("dragend", redrawDraft);
      mk.addTo(lyr.draw);
    });
  }
  function areaHa(pts) {
    const lat0 = pts[0][0] * Math.PI / 180, R = 6371008.8;
    let a = 0;
    for (let i = 0; i < pts.length; i++) {
      const p = pts[i], q = pts[(i + 1) % pts.length];
      const x1 = p[1] * Math.PI / 180 * R * Math.cos(lat0), y1 = p[0] * Math.PI / 180 * R;
      const x2 = q[1] * Math.PI / 180 * R * Math.cos(lat0), y2 = q[0] * Math.PI / 180 * R;
      a += x1 * y2 - x2 * y1;
    }
    return (Math.abs(a) / 2 / 10000).toFixed(1);
  }
  map.on("click", (e) => { if (drawing) { draft.push([e.latlng.lat, e.latlng.lng]); redrawDraft(); renderFlow(); } });
  $("t-draw").onclick = () => (drawing ? finishDrawing() : startDrawing());
  $("b-draw").onclick = startDrawing;
  $("b-clear").onclick = clearDraft;
  $("t-fit").onclick = fitMission;
  async function importKml(e) {
    const f = e.target.files[0]; e.target.value = "";
    if (!f || !preStart()) return;
    const doc = new DOMParser().parseFromString(await f.text(), "application/xml");
    const outer = doc.getElementsByTagName("outerBoundaryIs")[0];
    const c = (outer || doc).getElementsByTagName("coordinates")[0];
    if (!c) { toast("KML: no <coordinates> found", true); return; }
    let pts = c.textContent.trim().split(/\s+/).map((t) => t.split(",").map(Number))
      .filter((p) => p.length >= 2 && !isNaN(p[0]) && !isNaN(p[1])).map((p) => [p[1], p[0]]);
    if (pts.length > 1 && pts[0][0] === pts[pts.length - 1][0] && pts[0][1] === pts[pts.length - 1][1]) pts.pop();
    if (pts.length < 3) { toast("KML: polygon needs at least 3 points", true); return; }
    draft = pts; finishDrawing(); fitMission();
    toast("Imported " + f.name + ": " + pts.length + " points · " + areaHa(pts) + " ha. Press LOAD to send.");
  }
  $("kml").onchange = importKml;
  $("kml2").onchange = importKml;

  // ------------------------------------------------------------------ survivor count
  const bump = (d) => { countTouched = true; $("survivors").value = Math.max(1, Math.min(99, (parseInt($("survivors").value, 10) || DEFAULT_SURVIVORS) + d)); renderFlow(); };
  $("cnt-minus").onclick = () => bump(-1);
  $("cnt-plus").onclick = () => bump(1);
  $("survivors").oninput = () => { countTouched = true; renderFlow(); };
  $("uncertain").onchange = () => { countTouched = true; renderFlow(); };

  // ------------------------------------------------------------------ pre-flight checklist
  const CHECKS = [
    { k: "area", title: "Search area loaded", re: /boundary|mission area|polygon/i },
    { k: "link", title: "Telemetry from every drone", re: /telemetry|link|heartbeat/i },
    { k: "gps", title: "3D GPS fix", re: /gps|fix/i },
    { k: "batt", title: "Battery \u2265 " + MIN_BATT + "%", re: /batter/i },
    { k: "upload", title: "Missions planned & uploaded", re: /upload|planned|plan\b/i },
    { k: "params", title: "Failsafe params confirmed", re: /param/i },
  ];
  const reasonText = (r) => (typeof r === "string" ? r : (r && (r.text || r.reason || r.detail)) || JSON.stringify(r));
  function readiness() {
    const m = S && S.mission;
    if (!m) return { known: false, reasons: [] };
    if (Array.isArray(m.not_ready)) return { known: true, reasons: m.not_ready.map(reasonText), exact: true };
    // Older Brahma: the preflight reasons are mixed into mission.warnings during SETUP/READY.
    return { known: true, reasons: (m.warnings || []).map(reasonText).filter((w) => CHECKS.some((c) => c.re.test(w))) };
  }
  function renderChecklist() {
    const rd = readiness(), used = new Set();
    const items = CHECKS.map((c) => {
      const hits = rd.reasons.filter((r) => { if (!used.has(r) && c.re.test(r)) { used.add(r); return true; } return false; });
      let st = !rd.known ? "wait" : hits.length ? "fail" : "pass";
      if (c.k !== "area" && st === "pass" && rd.known && !(S.mission && S.mission.boundary) && c.k === "upload") st = "wait";
      return { title: c.title, st: st, hits: hits };
    });
    const other = rd.reasons.filter((r) => !used.has(r));
    if (other.length) items.push({ title: "Other", st: "fail", hits: other });
    $("checklist").innerHTML = items.map((it) => '<li class="' + it.st + '"><div><b>' + esc(it.title) + "</b>" +
      it.hits.slice(0, 6).map((h) => "<small>" + esc(h) + "</small>").join("") +
      (it.hits.length > 6 ? "<small>+" + (it.hits.length - 6) + " more</small>" : "") + "</div></li>").join("");
    return { failing: items.filter((i) => i.st === "fail").length, known: rd.known, used: used };
  }

  // ------------------------------------------------------------------ guided flow + rail
  function setStep(id, st) {
    const el = $(id);
    el.classList.toggle("ok", st === "ok"); el.classList.toggle("active", st === "active"); el.classList.toggle("locked", st === "locked");
  }
  function renderFlow() {
    const m = S && S.mission, pre = preStart(), loaded = !!(m && m.boundary && m.boundary.length);
    const hasDraft = !!(draft && draft.length >= 3);
    if (m && !countTouched) {
      if (m.survivors_expected != null) $("survivors").value = m.survivors_expected;
      if (m.count_uncertain != null) $("uncertain").checked = !!m.count_uncertain;
    }
    setStep("f-area", hasDraft || loaded ? "ok" : "active");
    $("area-text").innerHTML = drawing ? "Click the map to add corners. <b>Enter</b> when done." :
      hasDraft ? "New area: <b>" + draft.length + " points · " + areaHa(draft) + " ha</b> (not loaded yet)" :
        loaded ? "Loaded: <b>" + m.boundary.length + " points · " + areaHa(m.boundary) + " ha</b>" :
          "Draw the boundary on the map or import a KML.";
    $("b-clear").classList.toggle("hidden", !draft);
    $("b-draw").textContent = drawing ? "Drawing\u2026" : hasDraft || loaded ? "Redraw" : "Draw on map";
    setStep("f-count", hasDraft || loaded ? (hasDraft ? "active" : "ok") : "locked");
    $("count-note").textContent = $("uncertain").checked ? "Uncertain: full coverage is flown even after this many are found." :
      "Search may finish once this many survivors are confirmed.";
    const pending = loaded && m.survivors_expected != null && !hasDraft &&
      (Number($("survivors").value) !== m.survivors_expected || (m.count_uncertain != null && $("uncertain").checked !== !!m.count_uncertain));
    setStep("f-load", loaded && !hasDraft && !pending ? "ok" : hasDraft || pending ? "active" : "locked");
    $("b-load").disabled = !pre || !(hasDraft || (loaded && pending));
    if (pending && !draft) draft = null;
    $("load-text").innerHTML = hasDraft ? "Ready to send the new area to Brahma." :
      pending ? "Count changed: press LOAD to resend." :
        loaded ? "Brahma has the area: it plans sectors and uploads them." : "Sends the area to Brahma; it plans sectors and uploads them.";
    const ck = renderChecklist();
    const ready = phase() === "READY";
    setStep("f-start", ready ? "ok" : loaded ? "active" : "locked");
    const b = $("b-start");
    b.disabled = !ready;
    $("start-why").textContent = !online ? "Sanjaya offline" : !S.mission ? "Waiting for Brahma" : ready ? "All checks passed · press S" :
      !loaded ? "Load a search area first" : "Blocked: " + (ck.failing || "some") + " check" + (ck.failing === 1 ? "" : "s") + " failing";
    return ck;
  }
  function pendingLoad() { return $("b-load").disabled === false && !(draft && draft.length >= 3); }

  // ------------------------------------------------------------------ video tiles (one per drone card: every feed at once)
  let bigRec = null;
  function setBig(rec) {
    // The rail is a backdrop-filter container (it would trap position:fixed), so the enlarged tile moves to <body>.
    if (bigRec) { bigRec.el.classList.remove("big"); bigRec.home.insertBefore(bigRec.el, bigRec.home.firstChild); }
    bigRec = rec && rec !== bigRec ? rec : null;
    if (bigRec) { document.body.appendChild(bigRec.el); bigRec.el.classList.add("big"); }
  }
  function makeTile(d) {
    const t = document.createElement("div");
    t.className = "tile dead"; t.title = d.name + ": click to enlarge";
    t.innerHTML = '<img alt=""><canvas></canvas><div class="novideo">NO SIGNAL<small></small></div><span class="live">LIVE</span>' +
      '<div class="cap"><span><b style="color:' + colorOf[d.sysid] + '">' + esc(d.name) + '</b><span class="role">' + esc(d.role) +
      '</span></span><span class="stats">-- fps · -- ms</span></div>';
    t.onclick = (e) => { e.stopPropagation(); setBig(tiles[d.sysid]); };
    const rec = { el: t, img: t.querySelector("img"), cv: t.querySelector("canvas"), stats: t.querySelector(".stats"),
      why: t.querySelector(".novideo small"), d: d, url: null, busy: false, ageMs: null };
    if (d.video_type === "none") rec.why.textContent = "video: none in fleet YAML (Rule 8.14)";
    tiles[d.sysid] = rec;
    return t;
  }
  async function pullFrame(sysid) {
    const r = tiles[sysid];
    if (!r || r.busy || r.d.video_type === "none") return;
    r.busy = true;
    try {
      const resp = await fetch("/video/" + sysid + ".jpg", { cache: "no-store" });
      if (resp.status === 200) {
        r.ageMs = Number(resp.headers.get("X-Frame-Age-Ms"));
        const u = URL.createObjectURL(await resp.blob());
        r.img.onload = () => { if (r.url) URL.revokeObjectURL(r.url); r.url = u; };
        r.img.src = u;
        r.gotFrame = true;
      } else { r.gotFrame = false; }
    } catch (e) { r.gotFrame = false; }
    r.busy = false;
  }
  setInterval(() => Object.keys(tiles).forEach(pullFrame), VIDEO_MS);
  function paintTile(r) {
    const v = S && S.video ? S.video[r.d.sysid] : null;
    const lat = r.ageMs != null && !isNaN(r.ageMs) ? r.ageMs : (v && v.age_s != null ? v.age_s * 1000 : null);
    const live = r.d.video_type !== "none" && v && v.ok && r.gotFrame;
    r.el.classList.toggle("dead", !live);
    r.el.classList.toggle("slow", !!live && lat != null && lat > SLOW_MS);
    if (!live && r.d.video_type !== "none") r.why.textContent = !v ? "no report from Garuda" : (!v.ok ? (v.age_s == null ? "capture card not found" : "video link lost") : "no frames yet");
    r.stats.textContent = (live ? fix(v.fps, 1) : "0") + " fps · " + (live && lat != null ? fix(lat, 0) : "--") + " ms";
    const cv = r.cv, w = cv.clientWidth, h = cv.clientHeight;
    if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
    const g = cv.getContext("2d");
    g.clearRect(0, 0, w, h);
    const dets = (S && S.dets && S.dets[r.d.sysid]) || [];
    if (!live || !dets.length) return;
    const s = Math.min(w / FRAME_W, h / FRAME_H), ox = (w - FRAME_W * s) / 2, oy = (h - FRAME_H * s) / 2;
    g.lineWidth = 2; g.font = "bold 11px sans-serif";
    dets.forEach((d) => {
      const b = d.bbox;
      g.strokeStyle = d.purpose === "NADIR_RETAG" ? "#2fd6c9" : "#ff4d5e";
      g.strokeRect(ox + b[0] * s, oy + b[1] * s, (b[2] - b[0]) * s, (b[3] - b[1]) * s);
      g.fillStyle = g.strokeStyle;
      g.fillText(d.cls + " " + fix(d.conf, 2), ox + b[0] * s, oy + b[1] * s - 3);
      if (d.purpose === "NADIR_RETAG") {
        const cx = ox + (b[0] + b[2]) / 2 * s, cy = oy + (b[1] + b[3]) / 2 * s;
        g.beginPath(); g.moveTo(cx - 10, cy); g.lineTo(cx + 10, cy); g.moveTo(cx, cy - 10); g.lineTo(cx, cy + 10); g.stroke();
      }
    });
  }

  // ------------------------------------------------------------------ map layers
  const ARROW = '<svg viewBox="0 0 34 34"><path d="M17 3 L28 29 L17 23 L6 29 Z" fill="FILL" stroke="#0b0f14" stroke-width="2" stroke-linejoin="round"/></svg>';
  function renderMap() {
    const m = S.mission;
    lyr.boundary.clearLayers();
    if (m && m.boundary && m.boundary.length) {
      const poly = L.polygon(m.boundary, { color: css("--acc"), weight: 2, fill: true, fillOpacity: 0.03, fillColor: css("--acc") }).addTo(lyr.boundary);
      if (!fitted && !draft) { map.fitBounds(poly.getBounds().pad(0.12)); fitted = true; }
    }
    const lat0 = map.getCenter().lat, mpp = mPerPx(lat0);
    lyr.plan.clearLayers();
    (S.plan || []).forEach((pl) => {
      if (pl.path.length < 2) return;
      const col = colorOf[pl.sysid] || "#888";
      if (pl.swath_m) L.polyline(pl.path, { color: col, weight: Math.max(2, pl.swath_m / mpp), opacity: 0.06, lineCap: "butt", lineJoin: "round", interactive: false }).addTo(lyr.plan);
      L.polyline(pl.path, { color: col, weight: 1, opacity: 0.35, dashArray: "4 6", interactive: false }).addTo(lyr.plan);
    });
    const swathOf = {}; (S.plan || []).forEach((pl) => (swathOf[pl.sysid] = pl.swath_m));
    lyr.surv.clearLayers();
    (S.survivors || []).forEach((s) => {
      const col = css(SV_COL[s.status] || "--fg");
      if (s.status !== "REJECTED") L.circle([s.lat, s.lon], { radius: Math.max(1, s.sigma_m), color: col, weight: 1, fillOpacity: 0.08, opacity: 0.5, dashArray: "3 4", interactive: false }).addTo(lyr.surv);
      L.marker([s.lat, s.lon], { zIndexOffset: 500, icon: L.divIcon({ className: "", iconSize: [22, 22], iconAnchor: [11, 11],
        html: '<div class="sv-mk' + (s.status === "REJECTED" ? " rej" : s.status === "CANDIDATE" || s.status === "CONFIRMED" ? " pulse" : "") + '" style="--sc:' + col + '"><i></i><b>#' + s.sid + "</b></div>" }) })
        .bindTooltip("Survivor #" + s.sid + " · " + s.status + (s.found_by != null ? " · found by " + (nameOf[s.found_by] || s.found_by) : ""), { direction: "top" })
        .addTo(lyr.surv);
    });
    (S.drones || []).forEach((d) => {
      if (d.lat == null || d.lon == null) return;
      const ll = [d.lat, d.lon], col = colorOf[d.sysid] || "#fff";
      if (!tracks[d.sysid]) {
        tracks[d.sysid] = L.polyline([], { color: col, weight: 1.5, opacity: 0.7 }).addTo(lyr.trk);
        covTracks[d.sysid] = L.polyline([], { color: col, opacity: 0.18, lineCap: "round", lineJoin: "round", interactive: false, pane: "cov" }).addTo(lyr.cov);
      }
      const tr = tracks[d.sysid], pts = tr.getLatLngs(), last = pts[pts.length - 1];
      if (!last || map.distance(last, ll) > 1) {
        tr.addLatLng(ll); if (pts.length > 800) { pts.shift(); tr.setLatLngs(pts); }
        if (d.state === "SEARCH" && d.alt_rel_m > 3) covTracks[d.sysid].addLatLng(ll);
      }
      covTracks[d.sysid].setStyle({ weight: Math.max(2, (swathOf[d.sysid] || 0) / mpp) });
      if (!droneMk[d.sysid]) {
        droneMk[d.sysid] = L.marker(ll, { zIndexOffset: 1000, icon: L.divIcon({ className: "", iconSize: [34, 34], iconAnchor: [17, 17],
          html: '<div class="drone-mk"><div class="arrow">' + ARROW.replace("FILL", col) + '</div><div class="tag" style="--c:' + col + '"></div></div>' }) })
          .addTo(lyr.drones);
      }
      const mk = droneMk[d.sysid].setLatLng(ll), el = mk.getElement();
      if (el) {
        el.querySelector(".arrow").style.transform = "rotate(" + (d.heading_deg || 0) + "deg)";
        el.querySelector(".tag").textContent = d.name + (d.alt_rel_m != null && d.alt_rel_m > 0.5 ? " " + fix(d.alt_rel_m, 0) + "m" : "");
        el.querySelector(".drone-mk").classList.toggle("lost", d.link_ok === false);
        el.querySelector(".drone-mk").classList.toggle("sel", d.sysid === sel);
      }
      updateSweep(d);
    });
  }
  // Sweep progress: how far along its planned path each searcher has got (vertex reached within 15 m).
  function updateSweep(d) {
    const pl = (S.plan || []).find((p) => p.sysid === d.sysid);
    if (!pl || pl.path.length < 2) { delete sweep[d.sysid]; return; }
    const key = pl.path.length + ":" + pl.path[0] + ":" + pl.path[pl.path.length - 1];
    let sw = sweep[d.sysid];
    if (!sw || sw.key !== key) {
      const cum = [0];
      for (let i = 1; i < pl.path.length; i++) cum.push(cum[i - 1] + map.distance(pl.path[i - 1], pl.path[i]));
      sw = sweep[d.sysid] = { key: key, cum: cum, idx: -1 };
    }
    if (phase() === "SETUP" || phase() === "READY") { sw.idx = -1; return; }
    for (let j = sw.idx + 1; j < Math.min(pl.path.length, sw.idx + 4); j++) {
      if (map.distance(pl.path[j], [d.lat, d.lon]) < 15) sw.idx = j;
    }
  }
  function sweepPct() {
    let done = 0, tot = 0;
    Object.values(sweep).forEach((sw) => { tot += sw.cum[sw.cum.length - 1]; done += sw.idx >= 0 ? sw.cum[sw.idx] : 0; });
    return tot ? Math.round(100 * done / tot) : null;
  }
  map.on("zoomend", () => { if (S) renderMap(); });

  // ------------------------------------------------------------------ 3D view (same state, vendored three.js)
  const V3 = window.Sanjaya3D && Sanjaya3D.available() ? Sanjaya3D : null;
  let view3d = localStorage.getItem("sanjaya.view") === "3d";
  let followKey = "";
  function setView(is3d) {
    if (is3d && !V3) { toast("3D view unavailable: three.js failed to load", true); is3d = false; }
    if (is3d && drawing) finishDrawing();
    view3d = is3d; localStorage.setItem("sanjaya.view", is3d ? "3d" : "2d");
    $("map-wrap").classList.toggle("is3d", is3d);
    $("view3d").classList.toggle("hidden", !is3d);
    $("tools3d").classList.toggle("hidden", !is3d);
    $("tab-2d").classList.toggle("on", !is3d); $("tab-3d").classList.toggle("on", is3d);
    $("tab-2d").setAttribute("aria-selected", String(!is3d)); $("tab-3d").setAttribute("aria-selected", String(is3d));
    if (is3d) { if (!V3.show($("view3d"))) { $("view3d").classList.remove("hidden"); } if (S) V3.update(S, colorOf, nameOf); }
    else { if (V3) V3.hide(); map.invalidateSize(); }
  }
  $("tab-2d").onclick = () => setView(false);
  $("tab-3d").onclick = () => setView(true);
  $("t3-reset").onclick = () => V3 && V3.resetView();
  $("t3-follow").onchange = (e) => V3 && V3.follow(e.target.value ? Number(e.target.value) : null);
  if (V3) V3.onFollow((id) => { $("t3-follow").value = id == null ? "" : String(id); });
  function render3d() {
    if (!V3) return;
    const fd = orderedFleet(), k = fd.map((f) => f.sysid + f.name).join();
    if (k !== followKey) {
      followKey = k;
      $("t3-follow").innerHTML = '<option value="">none</option>' + fd.map((f, i) => '<option value="' + f.sysid + '">' + (i + 1) + " · " + esc(f.name) + "</option>").join("");
      const cur = V3.following(); $("t3-follow").value = cur == null ? "" : String(cur);
    }
    V3.update(S, colorOf, nameOf);
  }
  const orderedFleet = () => S.fleet.drones.filter((f) => f.search).concat(S.fleet.drones.filter((f) => !f.search));

  // ------------------------------------------------------------------ drone rail (cards with live thumbnails) + selection
  let sel = null, cardEl = {};
  const kin = {};
  const roleIcon = (f) => (f.search ? ICON_SEARCH : ICON_DELIVER);
  function buildCards() {
    const box = $("cards");
    box.innerHTML = ""; tiles = {}; cardEl = {}; setBig(null);
    orderedFleet().forEach((f, i) => {
      const c = document.createElement("div");
      c.className = "dcard"; c.dataset.sysid = f.sysid; c.style.setProperty("--c", colorOf[f.sysid]);
      c.title = "Click or press " + (i + 1) + " to select " + f.name;
      const t = makeTile(f); c.appendChild(t); tiles[f.sysid].home = c;
      const info = document.createElement("div"); info.className = "info"; c.appendChild(info);
      box.appendChild(c); cardEl[f.sysid] = { el: c, info: info };
    });
    if (sel == null || !cardEl[sel]) sel = orderedFleet().length ? orderedFleet()[0].sysid : null;
  }
  // /api/state carries no speed, roll, pitch or RSSI: estimate speed from successive fixes and bank from turn rate.
  function updateKin() {
    const now = performance.now() / 1000;
    (S.drones || []).forEach((d) => {
      if (d.lat == null) return;
      const k = kin[d.sysid];
      if (!k) { kin[d.sysid] = { t: now, lat: d.lat, lon: d.lon, hdg: d.heading_deg || 0, spd: 0, bank: 0, vs: 0, alt: d.alt_rel_m || 0 }; return; }
      const dt = now - k.t;
      if (dt < 0.3) return;
      const dist = map.distance([k.lat, k.lon], [d.lat, d.lon]);
      const spd = dist / dt;
      let dh = ((d.heading_deg || 0) - k.hdg + 540) % 360 - 180;
      const rate = dh / dt * Math.PI / 180;
      const bank = Math.max(-35, Math.min(35, Math.atan(spd * rate / 9.81) * 180 / Math.PI));
      k.spd = k.spd * 0.5 + spd * 0.5; k.bank = k.bank * 0.5 + bank * 0.5;
      k.vs = k.vs * 0.5 + (((d.alt_rel_m || 0) - k.alt) / dt) * 0.5;
      k.t = now; k.lat = d.lat; k.lon = d.lon; k.hdg = d.heading_deg || 0; k.alt = d.alt_rel_m || 0;
    });
  }
  // Link quality indicator from what we do know: telemetry link plus the health of the video feed.
  function linkBars(d, f, v) {
    if (d.link_ok !== true) return 0;
    if (f.video_type === "none") return 3;
    if (!v || !v.ok) return 2;
    return v.fps >= 8 && (v.age_s == null || v.age_s < 0.5) ? 4 : 3;
  }
  function renderCards() {
    const byId = {}; (S.drones || []).forEach((d) => (byId[d.sysid] = d));
    orderedFleet().forEach((f) => {
      const ce = cardEl[f.sysid]; if (!ce) return;
      const d = byId[f.sysid] || {}, v = (S.video || {})[f.sysid] || {}, k = kin[f.sysid] || {};
      const b = d.battery_pct, bc = b == null ? "" : b < 30 ? " low" : b < MIN_BATT ? " mid" : "";
      const bars = linkBars(d, f, v), lost = d.link_ok === false;
      const dot = lost ? "bad" : d.link_ok !== true ? "" : bars < 3 || (b != null && b < MIN_BATT) ? "warn" : "ok";
      ce.el.classList.toggle("sel", f.sysid === sel);
      ce.el.classList.toggle("lost", lost);
      ce.info.innerHTML =
        '<div class="h"><span class="role-ic">' + roleIcon(f) + '</span><span class="nm">' + esc(f.name) + "<small>" + esc(f.role) + '</small></span><i class="sdot ' + dot + '"></i></div>' +
        '<div class="modeline"><span class="badge mode">' + esc(d.mode || "NO MODE") + "</span>" +
        (d.armed ? '<span class="badge armed">ARMED</span>' : '<span class="badge">SAFE</span>') + "</div>" +
        '<div class="kv"><span><b>' + fix(d.alt_rel_m, 0) + "</b> m</span><span><b>" + fix(k.spd, 1) + "</b> m/s</span></div>" +
        '<div class="batt' + bc + '"><div class="bb"><div style="width:' + (b == null ? 0 : Math.max(0, Math.min(100, b))) + '%"></div></div>' + fix(b, 0) + "%</div>" +
        '<div class="foot"><span class="rssi' + (bars === 0 ? " none" : bars < 3 ? " weak" : "") + '" title="Link: telemetry + video health">' +
        [1, 2, 3, 4].map((n) => "<i" + (n <= bars ? ' class="on"' : "") + "></i>").join("") + "</span>" +
        "<span>" + (lost ? "NO LINK" : f.video_type === "none" ? "no cam" : v.ok ? fix(v.fps, 0) + " fps" : "no video") + "</span>" +
        "<span>kits " + (d.kits_left != null ? d.kits_left : f.kits) + "/" + f.kits + "</span></div>";
    });
  }
  $("cards").onclick = (e) => { const c = e.target.closest(".dcard"); if (c) selectDrone(Number(c.dataset.sysid), true); };
  function selectDrone(sysid, focus) {
    sel = sysid;
    if (!preStart() || tab !== "setup") setTab("drone");
    if (S) { renderCards(); renderHud(); renderMap(); }
    if (focus) focusDrone(sysid);
  }
  function focusDrone(sysid) {
    if (view3d && V3) return V3.follow(sysid);
    const d = ((S && S.drones) || []).find((x) => x.sysid === sysid);
    if (d && d.lat != null) map.setView([d.lat, d.lon], Math.max(map.getZoom(), 18));
    else toast((nameOf[sysid] || "drone") + ": no position yet", true);
  }

  // ------------------------------------------------------------------ right panel tabs
  let tab = "setup", lastPre = null;
  function setTab(t) {
    tab = t;
    document.querySelectorAll("#ptabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === t));
    document.querySelectorAll("#side .pane").forEach((p) => p.classList.toggle("hidden", p.dataset.pane !== t));
    if (t === "drone" && S) renderHud();
  }
  $("ptabs").onclick = (e) => { const b = e.target.closest("button"); if (b) setTab(b.dataset.tab); };

  // ------------------------------------------------------------------ HUD for the selected drone
  function renderHud() {
    if (tab !== "drone" || !S) return;
    const f = S.fleet.drones.find((x) => x.sysid === sel);
    if (!f) return;
    const d = (S.drones || []).find((x) => x.sysid === sel) || {}, k = kin[sel] || {};
    $("hud-icon").innerHTML = roleIcon(f); $("hud-icon").style.setProperty("--c", colorOf[sel]);
    $("hud-name").textContent = f.name; $("hud-role").textContent = f.role + " · sysid " + f.sysid;
    $("hud-armed").textContent = d.armed ? "ARMED" : "SAFE"; $("hud-armed").className = "badge" + (d.armed ? " armed" : "");
    $("hud-mode").textContent = d.mode || "—"; $("hud-state").textContent = d.state || "—";
    $("hud-batt").textContent = d.battery_pct != null ? fix(d.battery_pct, 0) + "%" : "-";
    $("hud-batt").style.color = d.battery_pct == null ? "" : d.battery_pct < 30 ? "var(--bad)" : d.battery_pct < MIN_BATT ? "var(--warn)" : "";
    $("hud-kits").textContent = (d.kits_left != null ? d.kits_left : f.kits) + "/" + f.kits;
    $("hud-sector").textContent = d.sector_id != null ? d.sector_id : "-";
    $("hud-task").textContent = d.task_tid != null ? d.task_tid : "-";
    drawHud($("hud-cv"), d, k);
  }
  function drawHud(cv, d, k) {
    const dpr = window.devicePixelRatio || 1, W = 320, H = 230;
    if (cv.width !== W * dpr) { cv.width = W * dpr; cv.height = H * dpr; }
    const g = cv.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    const acc = css("--acc") || "#2fd6c9", warn = css("--warn") || "#f5a524", sky = "#0f2a3d", gnd = "#2a2016";
    const mono = "11px " + (css("--mono") || "monospace");
    g.clearRect(0, 0, W, H); g.fillStyle = "#070a0e"; g.fillRect(0, 0, W, H);
    // attitude indicator
    const cx = W / 2, cy = 128, r = 78, bank = (k.bank || 0) * Math.PI / 180;
    const pitch = d.alt_rel_m > 1 ? -Math.min(8, (k.spd || 0) * 0.5) : 0, ppd = 3;
    g.save(); g.beginPath(); g.arc(cx, cy, r, 0, Math.PI * 2); g.clip();
    g.translate(cx, cy); g.rotate(-bank); g.translate(0, pitch * ppd);
    g.fillStyle = sky; g.fillRect(-200, -200, 400, 200); g.fillStyle = gnd; g.fillRect(-200, 0, 400, 200);
    g.strokeStyle = "rgba(255,255,255,0.85)"; g.lineWidth = 1.5; g.beginPath(); g.moveTo(-200, 0); g.lineTo(200, 0); g.stroke();
    g.font = "9px monospace"; g.fillStyle = "rgba(255,255,255,0.7)"; g.lineWidth = 1;
    for (let p = -20; p <= 20; p += 5) {
      if (!p) continue;
      const y = -p * ppd, w = p % 10 ? 10 : 22;
      g.beginPath(); g.moveTo(-w, y); g.lineTo(w, y); g.stroke();
      if (!(p % 10)) g.fillText(String(Math.abs(p)), w + 3, y + 3);
    }
    g.restore();
    g.strokeStyle = "rgba(255,255,255,0.18)"; g.lineWidth = 1; g.beginPath(); g.arc(cx, cy, r, 0, Math.PI * 2); g.stroke();
    // bank scale + pointer
    g.save(); g.translate(cx, cy); g.strokeStyle = "rgba(255,255,255,0.6)";
    [-45, -30, -20, -10, 0, 10, 20, 30, 45].forEach((a) => {
      const t = (a - 90) * Math.PI / 180, l = a % 30 ? 5 : 9;
      g.beginPath(); g.moveTo(Math.cos(t) * r, Math.sin(t) * r); g.lineTo(Math.cos(t) * (r - l), Math.sin(t) * (r - l)); g.stroke();
    });
    g.rotate(-bank); g.fillStyle = acc; g.beginPath(); g.moveTo(0, -r + 10); g.lineTo(-5, -r + 18); g.lineTo(5, -r + 18); g.closePath(); g.fill();
    g.restore();
    // aircraft symbol
    g.strokeStyle = warn; g.lineWidth = 3; g.lineCap = "round";
    g.beginPath(); g.moveTo(cx - 40, cy); g.lineTo(cx - 14, cy); g.lineTo(cx - 8, cy + 7); g.moveTo(cx + 40, cy); g.lineTo(cx + 14, cy); g.lineTo(cx + 8, cy + 7); g.stroke();
    g.fillStyle = warn; g.beginPath(); g.arc(cx, cy, 2.5, 0, Math.PI * 2); g.fill();
    // heading tape
    const hdg = d.heading_deg || 0, tx0 = 56, tx1 = W - 56, tw = tx1 - tx0, pxd = 2.2;
    g.save(); g.beginPath(); g.rect(tx0, 4, tw, 26); g.clip();
    g.fillStyle = "rgba(255,255,255,0.04)"; g.fillRect(tx0, 4, tw, 26);
    g.strokeStyle = "rgba(255,255,255,0.55)"; g.fillStyle = "rgba(255,255,255,0.8)"; g.lineWidth = 1; g.font = mono; g.textAlign = "center";
    for (let a = Math.floor((hdg - 60) / 5) * 5; a <= hdg + 60; a += 5) {
      const x = W / 2 + (a - hdg) * pxd, n = ((a % 360) + 360) % 360;
      g.beginPath(); g.moveTo(x, 30); g.lineTo(x, n % 15 ? 26 : 22); g.stroke();
      if (!(n % 30)) g.fillText({ 0: "N", 90: "E", 180: "S", 270: "W" }[n] || String(n / 10), x, 17);
    }
    g.restore();
    g.fillStyle = "#070a0e"; g.strokeStyle = acc; g.lineWidth = 1;
    roundBox(g, W / 2 - 22, 30, 44, 17); g.fill(); g.stroke();
    g.fillStyle = acc; g.font = "bold " + mono; g.textAlign = "center"; g.fillText(String(Math.round(((hdg % 360) + 360) % 360)).padStart(3, "0") + "\u00b0", W / 2, 42);
    // speed (left) and altitude (right) tapes
    tape(g, 4, 50, 46, 160, k.spd || 0, 1, 2, "m/s", acc, false);
    tape(g, W - 50, 50, 46, 160, d.alt_rel_m || 0, 5, 1.6, "m", acc, true);
    g.textAlign = "start";
  }
  function roundBox(g, x, y, w, h) { g.beginPath(); if (g.roundRect) g.roundRect(x, y, w, h, 4); else g.rect(x, y, w, h); }
  function tape(g, x, y, w, h, val, step, pxu, unit, acc, right) {
    const mid = y + h / 2;
    g.save(); g.beginPath(); g.rect(x, y, w, h); g.clip();
    g.fillStyle = "rgba(255,255,255,0.04)"; g.fillRect(x, y, w, h);
    g.strokeStyle = "rgba(255,255,255,0.5)"; g.fillStyle = "rgba(255,255,255,0.75)"; g.font = "10px monospace"; g.lineWidth = 1;
    g.textAlign = right ? "left" : "right";
    const span = h / 2 / (pxu * (step < 5 ? 10 : 2));
    const u = step < 5 ? 10 : 2;
    for (let v = Math.floor((val - span) / step) * step; v <= val + span; v += step) {
      if (v < 0) continue;
      const yy = mid - (v - val) * pxu * u;
      const tx = right ? x : x + w;
      g.beginPath(); g.moveTo(tx, yy); g.lineTo(right ? x + 6 : x + w - 6, yy); g.stroke();
      if (!(Math.round(v / step) % 2)) g.fillText(String(v), right ? x + 9 : x + w - 9, yy + 3);
    }
    g.restore();
    g.fillStyle = "#070a0e"; g.strokeStyle = acc; roundBox(g, x, mid - 10, w, 20); g.fill(); g.stroke();
    g.fillStyle = acc; g.font = "bold 12px monospace"; g.textAlign = "center"; g.fillText(val.toFixed(step < 5 ? 1 : 0), x + w / 2, mid + 4);
    g.fillStyle = "rgba(255,255,255,0.55)"; g.font = "9px monospace"; g.fillText(unit.toUpperCase(), x + w / 2, y + h + 11);
  }
  // Enlarged camera thumbnail of the selected drone, copied from its card tile.
  function paintHudCam() {
    if (tab !== "drone") return;
    const r = tiles[sel], cv = $("hud-cam"), msg = $("hud-cam-msg");
    const live = r && !r.el.classList.contains("dead") && r.img.naturalWidth;
    msg.classList.toggle("hidden", !!live);
    if (r && r.d.video_type === "none") msg.textContent = "NO CAMERA"; else msg.textContent = "NO SIGNAL";
    $("hud-cam-cap").textContent = r ? r.stats.textContent : "";
    if (!live) return;
    const g = cv.getContext("2d"), W = cv.width, H = cv.height;
    g.fillStyle = "#000"; g.fillRect(0, 0, W, H);
    const s = Math.min(W / r.img.naturalWidth, H / r.img.naturalHeight), iw = r.img.naturalWidth * s, ih = r.img.naturalHeight * s;
    g.drawImage(r.img, (W - iw) / 2, (H - ih) / 2, iw, ih);
    const dets = (S && S.dets && S.dets[sel]) || [], fs = Math.min(W / FRAME_W, H / FRAME_H), ox = (W - FRAME_W * fs) / 2, oy = (H - FRAME_H * fs) / 2;
    g.lineWidth = 2;
    dets.forEach((dt) => { const b = dt.bbox; g.strokeStyle = dt.purpose === "NADIR_RETAG" ? "#2fd6c9" : "#ff4d5e"; g.strokeRect(ox + b[0] * fs, oy + b[1] * fs, (b[2] - b[0]) * fs, (b[3] - b[1]) * fs); });
  }
  setInterval(paintHudCam, VIDEO_MS);
  $("hud-centre").onclick = () => { if (view3d) setView(false); focusDrone(sel); };
  $("hud-follow").onclick = () => { if (!view3d) setView(true); if (V3) V3.follow(sel); };
  $("hud-video").onclick = () => tiles[sel] && setBig(tiles[sel]);

  // ------------------------------------------------------------------ survivors list
  function renderSurvivors() {
    const sv = (S.survivors || []).filter((s) => s.status !== "REJECTED").sort((a, b) => a.sid - b.sid);
    const exp = S.mission && S.mission.survivors_expected;
    $("surv-count").textContent = sv.length + (exp != null ? " of " + exp + " expected" + (S.mission.count_uncertain ? " (uncertain)" : "") : "");
    $("surv-list").innerHTML = sv.length ? sv.map((s) => '<div class="sv" data-lat="' + s.lat + '" data-lon="' + s.lon + '" style="--sc:var(' + (SV_COL[s.status] || "--fg") + ')">' +
      '<span class="id">#' + s.sid + '</span><span class="meta">' + fix(s.lat, 6) + ", " + fix(s.lon, 6) + " · \u00b1" + fix(s.sigma_m, 1) + " m · " + s.n_hits + " hits<br>" +
      "found by " + esc(nameOf[s.found_by] || "-") + (s.delivered_by != null ? " · kit by " + esc(nameOf[s.delivered_by] || s.delivered_by) : "") +
      '</span><span class="st">' + esc(s.status) + "</span></div>").join("") : '<div class="empty">No survivors detected yet.</div>';
  }
  $("surv-list").onclick = (e) => { const r = e.target.closest(".sv"); if (r) map.setView([+r.dataset.lat, +r.dataset.lon], Math.max(map.getZoom(), 19)); };

  // ------------------------------------------------------------------ event log (accumulated, filterable)
  let events = [], evKeys = new Set(), logFilter = "ALL", logQ = "", logSig = "";
  const lvOf = (l) => { l = String(l || "INFO").toUpperCase(); return l === "WARNING" ? "WARN" : l === "CRITICAL" ? "ERROR" : l === "DEBUG" ? "INFO" : l; };
  function addEvent(e) {
    const k = e.t + "|" + e.src + "|" + e.text;
    if (evKeys.has(k)) return;
    evKeys.add(k); events.push(e);
    if (events.length > LOG_KEEP) evKeys.delete((() => { const x = events.shift(); return x.t + "|" + x.src + "|" + x.text; })());
  }
  function localEvent(level, text) { addEvent({ t: Date.now() / 1000, level: level, src: "operator", text: text }); renderLog(); }
  function renderLog() {
    const counts = { ALL: events.length, INFO: 0, WARN: 0, ERROR: 0 };
    events.forEach((e) => { counts[lvOf(e.level)] = (counts[lvOf(e.level)] || 0) + 1; });
    $("n-all").textContent = counts.ALL; $("n-info").textContent = counts.INFO; $("n-warn").textContent = counts.WARN; $("n-err").textContent = counts.ERROR;
    const q = logQ.toLowerCase();
    const shown = events.filter((e) => (logFilter === "ALL" || lvOf(e.level) === logFilter) &&
      (!q || (e.text + " " + e.src).toLowerCase().includes(q)));
    const sig = shown.length + "|" + logFilter + "|" + q + "|" + (shown.length ? shown[shown.length - 1].text : "");
    if (sig === logSig) return;
    logSig = sig;
    const el = $("log"), atBottom = el.scrollTop + el.clientHeight >= el.scrollHeight - 6;
    el.innerHTML = shown.map((e) => {
      const t = e.t ? new Date(e.t * 1000).toLocaleTimeString([], { hour12: false }) : "";
      return '<div class="ev ' + esc(lvOf(e.level)) + '"><span class="t">' + esc(t) + '</span><span class="src" title="' + esc(e.src) + '">' + esc(e.src || "") +
        '</span><span class="tx">' + esc(e.text) + "</span></div>";
    }).join("") || '<div class="empty" style="padding:6px 10px">No events' + (q || logFilter !== "ALL" ? " match the filter" : " yet") + ".</div>";
    if (atBottom) el.scrollTop = el.scrollHeight; else $("log-jump").classList.remove("hidden");
  }
  $("log").onscroll = () => { const el = $("log"); if (el.scrollTop + el.clientHeight >= el.scrollHeight - 6) $("log-jump").classList.add("hidden"); };
  $("log-jump").onclick = () => { $("log").scrollTop = $("log").scrollHeight; $("log-jump").classList.add("hidden"); };
  $("log-filters").onclick = (e) => {
    const b = e.target.closest("button"); if (!b) return;
    logFilter = b.dataset.lv;
    document.querySelectorAll("#log-filters button").forEach((x) => x.classList.toggle("on", x === b));
    renderLog();
  };
  $("log-q").oninput = (e) => { logQ = e.target.value; renderLog(); };

  // ------------------------------------------------------------------ top bar
  function clock(m) {
    if (!m || m.clock_s == null) return "--:--";
    const s = Math.max(0, Math.floor(m.clock_s));
    return "T+" + String(Math.floor(s / 60)).padStart(2, "0") + ":" + String(s % 60).padStart(2, "0");
  }
  const SEARCH_END = { target: "search done: survivor count reached", coverage: "search done: full area covered" };
  let lastWhy;
  function renderTop() {
    const m = S.mission, ph = m ? m.phase : null;
    const label = !online ? "OFFLINE" : ph || "WAITING";
    $("phase-box").dataset.phase = online ? ph || "OFFLINE" : "OFFLINE";
    $("phase").textContent = label;
    const why = m && m.search_end_reason, whyTxt = why ? (SEARCH_END[why] || "search ended: " + why) : "";
    $("phase-why").textContent = whyTxt;
    $("phase-why").classList.toggle("hidden", !whyTxt || !(ph === "DELIVER" || ph === "RECALL" || ph === "DONE"));
    if (why && why !== lastWhy) { if (lastWhy !== undefined) toast(whyTxt.charAt(0).toUpperCase() + whyTxt.slice(1)); }
    lastWhy = why;
    $("preset").textContent = S.fleet.preset + " · " + S.fleet.drones.length + " drones";
    const pi = PHASES.indexOf(ph);
    document.querySelectorAll("#stepper li").forEach((li) => {
      const i = PHASES.indexOf(li.dataset.ph);
      li.classList.toggle("now", i === pi); li.classList.toggle("done", pi >= 0 && i < pi && !(ph === "RECALL" && li.dataset.ph === "DONE"));
    });
    $("clock").textContent = clock(m);
    const p = (m && m.progress) || {};
    $("st-found").textContent = p.survivors || 0;
    const exp = m && m.survivors_expected != null ? m.survivors_expected : null;
    $("st-expected").textContent = exp != null ? " / " + exp + (m.count_uncertain ? "?" : "") : "";
    $("st-conf").textContent = p.confirmed || 0;
    $("st-del").textContent = p.delivered || 0;
    $("st-kits").textContent = p.kits_left != null ? p.kits_left + "/" + (p.kits_total || "-") : "-";
    $("st-air").textContent = p.airborne || 0;
    const sp = sweepPct();
    $("st-cov").textContent = sp == null ? "-" : sp + "%";
    $("cov-bar").style.width = (sp || 0) + "%";
    const found = p.survivors || 0, served = p.delivered || 0, den = Math.max(found, exp || 0);
    $("srv-bar").style.width = (den ? Math.min(100, 100 * served / den) : 0) + "%";
    $("srv-txt").textContent = served + " / " + (den || "-");
    $("surv-badge").textContent = found ? String(found) : "";
    const dr = S.drones || [], n = S.fleet.drones.length;
    const chip = (id, txt, cls) => { const c = $(id); c.querySelector("b").textContent = txt; c.classList.remove("ok", "mid", "bad"); if (cls) c.classList.add(cls); };
    const nl = dr.filter((d) => d.link_ok === true).length;
    chip("chip-link", nl + "/" + n, !online ? "bad" : nl === n ? "ok" : nl ? "mid" : "bad");
    const gpsWarn = ((m && (m.not_ready || m.warnings)) || []).some((w) => /gps/i.test(String(w)));
    const ng = dr.filter((d) => d.lat != null).length;
    chip("chip-gps", ng + "/" + n, ng === n && !gpsWarn ? "ok" : ng ? "mid" : "bad");
    const bs = dr.map((d) => d.battery_pct).filter((b) => b != null), bmin = bs.length ? Math.min.apply(null, bs) : null;
    chip("chip-batt", bmin == null ? "-" : Math.round(bmin) + "%", bmin == null ? "" : bmin < 30 ? "bad" : bmin < MIN_BATT ? "mid" : "ok");
    const inFlight = ph === "SEARCH" || ph === "DELIVER";
    $("b-recall").disabled = !inFlight;
    $("b-abort").disabled = !online || ph === "DONE";
    const h = S.health || [], down = h.filter((x) => !x.alive);
    const hb = $("health");
    hb.textContent = h.length ? (down.length ? down.length + " process" + (down.length > 1 ? "es" : "") + " down" : "All " + h.length + " processes OK") : "health: -";
    hb.className = "chip " + (h.length ? (down.length ? "bad" : "ok") : "");
    hb.title = h.map((x) => (x.alive ? "\u2713 " : "\u2715 ") + x.proc + " (restarts " + x.restarts + ")").join("\n");
  }
  $("health").onclick = () => {
    const h = (S && S.health) || [];
    toast(h.length ? h.map((x) => (x.alive ? "\u2713" : "\u2715") + " " + x.proc).join("   ") : "No health report from Vishnu yet", h.some((x) => !x.alive));
  };

  // ------------------------------------------------------------------ render
  function render() {
    const fleet = S.fleet;
    const key = JSON.stringify(fleet.drones.map((d) => [d.sysid, d.name, d.role, d.video_type, d.search]));
    if (key !== fleetKey) {
      fleetKey = key; colorOf = {}; nameOf = {};
      fleet.drones.forEach((d, i) => { colorOf[d.sysid] = COLORS[i % COLORS.length]; nameOf[d.sysid] = d.name; });
      buildCards();
    }
    renderTop();
    const pre = preStart();
    if (lastPre !== pre) { lastPre = pre; setTab(pre ? "setup" : "drone"); }
    ["t-draw", "t-kml"].forEach((id) => $(id).classList.toggle("off", !pre));
    if (!pre && (drawing || draft)) clearDraft();
    const ck = pre ? renderFlow() : null;
    renderSurvivors();
    updateKin();
    const warns = ((S.mission && S.mission.warnings) || []).map(reasonText).concat(fleet.warnings || [])
      .filter((w, i, a) => a.indexOf(w) === i && !(ck && ck.used.has(w)));
    $("warn-card").classList.toggle("hidden", !warns.length);
    $("warnings").innerHTML = warns.map((w) => "<li>" + esc(w) + "</li>").join("");
    renderMap();
    render3d();
    renderCards();
    renderHud();
    (S.events || []).forEach(addEvent);
    renderLog();
    Object.values(tiles).forEach(paintTile);
  }

  async function poll() {
    try {
      const r = await fetch("/api/state", { cache: "no-store" });
      S = await r.json(); online = true;
      const mp = S.mission && S.mission.progress;
      if (mp) ["survivors_expected", "count_uncertain", "search_end_reason"].forEach((k) => {
        if (S.mission[k] == null && mp[k] != null) S.mission[k] = mp[k];
      });
      $("offline").classList.add("hidden");
      render();
    } catch (e) {
      online = false;
      $("offline").classList.remove("hidden");
      $("phase-box").dataset.phase = "OFFLINE"; $("phase").textContent = "OFFLINE";
      if (S) renderFlow();
    }
    setTimeout(poll, POLL_MS);
  }

  // ------------------------------------------------------------------ keyboard
  document.addEventListener("keydown", (e) => {
    const typing = /INPUT|TEXTAREA|SELECT/.test(e.target.tagName) && e.target.type !== "checkbox";
    if (e.key === "Escape") {
      if (modalDone) return modalDone(false);
      if (!$("help").classList.contains("hidden")) return help(false);
      if (bigRec) return setBig(null);
      if (drawing) { if (draft && draft.length) finishDrawing(); else clearDraft(); return; }
      if (typing) e.target.blur();
      return;
    }
    if (modalDone) { if (e.key === "Enter") { e.preventDefault(); modalDone(true); } return; }
    if (typing || e.ctrlKey || e.metaKey || e.altKey) return;
    if (drawing && e.key === "Enter") { e.preventDefault(); return finishDrawing(); }
    if (drawing && e.key === "Backspace") { e.preventDefault(); draft.pop(); redrawDraft(); renderFlow(); return; }
    const k = e.key;
    if (k === "?") return help(true);
    if (k === "/") { e.preventDefault(); return $("log-q").focus(); }
    if (k === "A" && e.shiftKey) return doAbort();
    switch (k.toLowerCase()) {
      case "d": if (view3d) setView(false); return drawing ? finishDrawing() : startDrawing();
      case "k": return preStart() && $("kml").click();
      case "l": return $("b-load").disabled ? (draft ? doLoad() : toast("Draw or import an area first (D / K)", true)) : doLoad();
      case "s": return doStart();
      case "r": return doRecall();
      case "f": return view3d ? V3.resetView() : fitMission();
      case "v": return setView(!view3d);
      case "t": return toggleTheme();
      case "m": cycleBasemap(); localStorage.setItem("sanjaya.basemap", baseName); return;
      default:
        if (k === "0" && view3d) return V3.follow(null);
        if (/^[1-9]$/.test(k) && S) {
          const fd = orderedFleet();
          if (fd[+k - 1]) selectDrone(fd[+k - 1].sysid, true);
        }
    }
  });

  setView(view3d);
  poll();
})();
