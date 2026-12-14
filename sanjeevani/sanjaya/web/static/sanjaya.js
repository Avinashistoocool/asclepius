/* Sanjaya web GCS. Polls /api/state; every asset and tile comes from this laptop (127.0.0.1). Vanilla JS + Leaflet. */
(function () {
  "use strict";
  const POLL_MS = 500, VIDEO_MS = 200, FRAME_W = 1280, FRAME_H = 720, SLOW_MS = 500, LOG_KEEP = 500;
  const MIN_BATT = 80, DEFAULT_SURVIVORS = 10;
  const COLORS = ["#4da3ff", "#2fd463", "#ffb020", "#c58cff", "#ff6f91", "#2fd0d6", "#ff8a3d", "#e6e14a"];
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
  const map = L.map("map", { zoomControl: true, attributionControl: false, maxZoom: 22 }).setView([28.5466, 77.193], 17);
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
  L.tileLayer("/tiles/{z}/{x}/{y}.png", { maxZoom: 22, maxNativeZoom: 20 }).addTo(map);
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

  // ------------------------------------------------------------------ video wall (every feed at once)
  function buildWall(fleet) {
    const wall = $("videos");
    wall.innerHTML = ""; tiles = {};
    const drones = fleet.drones.filter((d) => d.search).concat(fleet.drones.filter((d) => !d.search));
    wall.classList.toggle("solo", drones.length === 1);
    drones.forEach((d) => wall.appendChild(makeTile(d)));
  }
  function makeTile(d) {
    const t = document.createElement("div");
    t.className = "tile dead"; t.title = d.name + ": click to enlarge";
    t.innerHTML = '<img alt=""><canvas></canvas><div class="novideo">NO VIDEO<small></small></div>' +
      '<div class="cap"><span><b style="color:' + colorOf[d.sysid] + '">' + esc(d.name) + '</b><span class="role">' + esc(d.role) +
      '</span></span><span class="stats">-- fps · -- ms</span></div>';
    t.onclick = () => t.classList.toggle("big");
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
    if (!live && r.d.video_type !== "none") r.why.textContent = !v ? "no report from Garuda" : (!v.ok ? "link lost / capture missing" : "no frames yet");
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
      g.strokeStyle = d.purpose === "NADIR_RETAG" ? "#4da3ff" : "#ff4d4f";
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
  const ARROW = '<svg viewBox="0 0 34 34"><path d="M17 3 L28 29 L17 23 L6 29 Z" fill="FILL" stroke="#fff" stroke-width="2.2" stroke-linejoin="round"/></svg>';
  function renderMap() {
    const m = S.mission;
    lyr.boundary.clearLayers();
    if (m && m.boundary && m.boundary.length) {
      const poly = L.polygon(m.boundary, { color: css("--fg"), weight: 3, fill: true, fillOpacity: 0.04, fillColor: css("--fg") }).addTo(lyr.boundary);
      if (!fitted && !draft) { map.fitBounds(poly.getBounds().pad(0.12)); fitted = true; }
    }
    const lat0 = map.getCenter().lat, mpp = mPerPx(lat0);
    lyr.plan.clearLayers();
    (S.plan || []).forEach((pl) => {
      if (pl.path.length < 2) return;
      const col = colorOf[pl.sysid] || "#888";
      if (pl.swath_m) L.polyline(pl.path, { color: col, weight: Math.max(2, pl.swath_m / mpp), opacity: 0.1, lineCap: "butt", lineJoin: "round", interactive: false }).addTo(lyr.plan);
      L.polyline(pl.path, { color: col, weight: 2, opacity: 0.85, dashArray: "6 6" }).addTo(lyr.plan);
    });
    const swathOf = {}; (S.plan || []).forEach((pl) => (swathOf[pl.sysid] = pl.swath_m));
    lyr.surv.clearLayers();
    (S.survivors || []).forEach((s) => {
      const col = css(SV_COL[s.status] || "--fg");
      if (s.status !== "REJECTED") L.circle([s.lat, s.lon], { radius: Math.max(1, s.sigma_m), color: col, weight: 1, fillOpacity: 0.12, interactive: false }).addTo(lyr.surv);
      L.circleMarker([s.lat, s.lon], { radius: s.status === "REJECTED" ? 4 : 8, color: "#000", weight: 2, fillColor: col, fillOpacity: 1 })
        .bindTooltip("Survivor #" + s.sid + " · " + s.status + (s.found_by != null ? " · found by " + (nameOf[s.found_by] || s.found_by) : ""), { direction: "top" })
        .addTo(lyr.surv);
    });
    (S.drones || []).forEach((d) => {
      if (d.lat == null || d.lon == null) return;
      const ll = [d.lat, d.lon], col = colorOf[d.sysid] || "#fff";
      if (!tracks[d.sysid]) {
        tracks[d.sysid] = L.polyline([], { color: col, weight: 2, opacity: 0.8 }).addTo(lyr.trk);
        covTracks[d.sysid] = L.polyline([], { color: col, opacity: 0.22, lineCap: "round", lineJoin: "round", interactive: false, pane: "cov" }).addTo(lyr.cov);
      }
      const tr = tracks[d.sysid], pts = tr.getLatLngs(), last = pts[pts.length - 1];
      if (!last || map.distance(last, ll) > 1) {
        tr.addLatLng(ll); if (pts.length > 800) { pts.shift(); tr.setLatLngs(pts); }
        if (d.state === "SEARCH" && d.alt_rel_m > 3) covTracks[d.sysid].addLatLng(ll);
      }
      covTracks[d.sysid].setStyle({ weight: Math.max(2, (swathOf[d.sysid] || 0) / mpp) });
      if (!droneMk[d.sysid]) {
        droneMk[d.sysid] = L.marker(ll, { zIndexOffset: 1000, icon: L.divIcon({ className: "", iconSize: [34, 34], iconAnchor: [17, 17],
          html: '<div class="drone-mk"><div class="arrow">' + ARROW.replace("FILL", col) + '</div><div class="tag" style="background:' + col + '"></div></div>' }) })
          .addTo(lyr.drones);
      }
      const mk = droneMk[d.sysid].setLatLng(ll), el = mk.getElement();
      if (el) {
        el.querySelector(".arrow").style.transform = "rotate(" + (d.heading_deg || 0) + "deg)";
        el.querySelector(".tag").textContent = d.name + (d.alt_rel_m != null && d.alt_rel_m > 0.5 ? " " + fix(d.alt_rel_m, 0) + "m" : "");
        el.querySelector(".drone-mk").classList.toggle("lost", d.link_ok === false);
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

  // ------------------------------------------------------------------ drone strip
  function renderCards() {
    const byId = {}; (S.drones || []).forEach((d) => (byId[d.sysid] = d));
    const fd = S.fleet.drones.filter((f) => f.search).concat(S.fleet.drones.filter((f) => !f.search));
    $("cards").innerHTML = fd.map((f, i) => {
      const d = byId[f.sysid] || {}, v = (S.video || {})[f.sysid] || {};
      const b = d.battery_pct, bc = b == null ? "" : b < 30 ? " low" : b < MIN_BATT ? " mid" : "";
      const link = d.link_ok === true;
      return '<div class="dcard' + (d.link_ok === false && d.state !== undefined ? " lost" : "") + '" style="--c:' + colorOf[f.sysid] + '" data-sysid="' + f.sysid + '" title="Click or press ' + (i + 1) + ' to centre the map">' +
        '<div class="h"><span class="nm">' + esc(f.name) + "<small>" + esc(f.role) + "</small></span>" +
        (d.armed ? '<span class="badge armed">ARMED</span>' : '<span class="badge">SAFE</span>') + "</div>" +
        '<div class="h"><span class="badge mode">' + esc(d.mode || "NO MODE") + '</span><span class="badge">' + esc(d.state || "-") + "</span></div>" +
        '<div class="kv"><div><span>Alt</span><br><b>' + fix(d.alt_rel_m, 1) + '</b> m</div><div><span>Battery</span><br><b>' + fix(b, 0) + "</b>%</div></div>" +
        '<div class="batt' + bc + '"><div style="width:' + (b == null ? 0 : Math.max(0, Math.min(100, b))) + '%"></div></div>' +
        '<div class="foot"><span class="link' + (link ? "" : " bad") + '">' + (link ? "LINK" : "NO LINK") + "</span>" +
        "<span>" + (f.video_type === "none" ? "no cam" : v.ok ? fix(v.fps, 0) + " fps" : "NO VIDEO") + "</span>" +
        "<span>kits " + (d.kits_left != null ? d.kits_left : f.kits) + "/" + f.kits + "</span></div></div>";
    }).join("");
  }
  $("cards").onclick = (e) => { const c = e.target.closest(".dcard"); if (c) focusDrone(Number(c.dataset.sysid)); };
  function focusDrone(sysid) {
    if (view3d && V3) return V3.follow(sysid);
    const d = ((S && S.drones) || []).find((x) => x.sysid === sysid);
    if (d && d.lat != null) map.setView([d.lat, d.lon], Math.max(map.getZoom(), 18));
    else toast((nameOf[sysid] || "drone") + ": no position yet", true);
  }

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
  function renderTop() {
    const m = S.mission, ph = m ? m.phase : null;
    const label = !online ? "OFFLINE" : ph || "WAITING";
    $("phase-box").dataset.phase = online ? ph || "OFFLINE" : "OFFLINE";
    $("phase").textContent = label;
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
      buildWall(fleet);
    }
    renderTop();
    const pre = preStart();
    $("flow").classList.toggle("hidden", !pre);
    $("surv-card").classList.toggle("hidden", pre);
    ["t-draw", "t-kml"].forEach((id) => $(id).classList.toggle("off", !pre));
    if (!pre && (drawing || draft)) clearDraft();
    const ck = pre ? renderFlow() : null;
    if (!pre) renderSurvivors();
    const warns = ((S.mission && S.mission.warnings) || []).map(reasonText).concat(fleet.warnings || [])
      .filter((w, i, a) => a.indexOf(w) === i && !(ck && ck.used.has(w)));
    $("warn-card").classList.toggle("hidden", !warns.length);
    $("warnings").innerHTML = warns.map((w) => "<li>" + esc(w) + "</li>").join("");
    renderMap();
    render3d();
    renderCards();
    (S.events || []).forEach(addEvent);
    renderLog();
    Object.values(tiles).forEach(paintTile);
  }

  async function poll() {
    try {
      const r = await fetch("/api/state", { cache: "no-store" });
      S = await r.json(); online = true;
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
      const big = document.querySelector(".tile.big"); if (big) return big.classList.remove("big");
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
      default:
        if (k === "0" && view3d) return V3.follow(null);
        if (/^[1-9]$/.test(k) && S) {
          const fd = orderedFleet();
          if (fd[+k - 1]) { if (view3d) V3.follow(fd[+k - 1].sysid); else focusDrone(fd[+k - 1].sysid); }
        }
    }
  });

  setView(view3d);
  poll();
})();
