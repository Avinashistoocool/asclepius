/* Sanjaya web UI. Polls /api/state; all assets and tiles come from this laptop (127.0.0.1). */
(function () {
  "use strict";
  const POLL_MS = 500, VIDEO_MS = 200, FRAME_W = 1280, FRAME_H = 720, SLOW_MS = 500, MIN_TILES = 5;
  const COLORS = ["#58a6ff", "#3fb950", "#d29922", "#bc8cff", "#ff7b72", "#39c5cf", "#f778ba", "#e3b341"];
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fix = (v, n) => (v == null || isNaN(v) ? "-" : Number(v).toFixed(n));

  let S = null, fleetKey = "", colorOf = {}, tiles = {}, drawing = null;

  // ------------------------------------------------------------------ map (offline tiles + grid fallback)
  const map = L.map("map", { zoomControl: true, attributionControl: false, maxZoom: 22 }).setView([28.5466, 77.193], 17);
  const Grid = L.GridLayer.extend({
    createTile: function (c) {
      const t = document.createElement("canvas"), s = this.getTileSize();
      t.width = s.x; t.height = s.y;
      const g = t.getContext("2d");
      g.fillStyle = "#1b1f24"; g.fillRect(0, 0, s.x, s.y);
      g.strokeStyle = "#30363d"; g.strokeRect(0, 0, s.x, s.y);
      g.fillStyle = "#484f58"; g.font = "10px sans-serif"; g.fillText(c.z + "/" + c.x + "/" + c.y, 4, 12);
      return t;
    },
  });
  new Grid({ maxZoom: 22 }).addTo(map);
  L.tileLayer("/tiles/{z}/{x}/{y}.png", { maxZoom: 22, maxNativeZoom: 20 }).addTo(map);
  const lyr = {
    boundary: L.layerGroup().addTo(map), plan: L.layerGroup().addTo(map), surv: L.layerGroup().addTo(map),
    drones: L.layerGroup().addTo(map), draw: L.layerGroup().addTo(map),
  };
  const tracks = {}, droneMk = {};
  let fitted = false;

  // ------------------------------------------------------------------ commands
  function toast(text, bad) {
    const t = $("toast");
    t.textContent = text; t.className = bad ? "bad" : "";
    clearTimeout(toast.h); toast.h = setTimeout(() => t.classList.add("hidden"), 4000);
  }
  async function send(cmd, args) {
    try {
      const r = await fetch("/api/cmd", {
        method: "POST", headers: { "Content-Type": "application/json", "X-Sanjaya": "1" },
        body: JSON.stringify({ cmd: cmd, args: args || {} }),
      });
      const j = await r.json();
      toast(cmd + ": " + (j.ok ? "accepted" : "refused") + (j.detail ? " - " + j.detail : ""), !j.ok);
      return j.ok;
    } catch (e) { toast(cmd + ": no answer from Sanjaya (" + e + ")", true); return false; }
  }
  function startDrawing() {
    drawing = [];
    lyr.draw.clearLayers();
    $("load-hint").classList.remove("hidden");
    $("b-load").classList.add("armed");
  }
  function stopDrawing() {
    drawing = null; lyr.draw.clearLayers();
    $("load-hint").classList.add("hidden"); $("b-load").classList.remove("armed");
  }
  function redrawDraft() {
    lyr.draw.clearLayers();
    if (!drawing || !drawing.length) return;
    L.polygon(drawing, { color: "#58a6ff", dashArray: "4 4", fill: false }).addTo(lyr.draw);
    drawing.forEach((p) => L.circleMarker(p, { radius: 3, color: "#58a6ff" }).addTo(lyr.draw));
  }
  map.on("click", (e) => { if (drawing) { drawing.push([e.latlng.lat, e.latlng.lng]); redrawDraft(); } });
  $("load-cancel").onclick = stopDrawing;
  $("kml").onchange = async (e) => {
    const f = e.target.files[0]; if (!f) return;
    const doc = new DOMParser().parseFromString(await f.text(), "application/xml");
    const c = doc.getElementsByTagName("coordinates")[0];
    if (!c) { toast("KML: no <coordinates> found", true); return; }
    drawing = c.textContent.trim().split(/\s+/).map((t) => t.split(",").map(Number)).filter((p) => p.length >= 2 && !isNaN(p[0]) && !isNaN(p[1])).map((p) => [p[1], p[0]]);
    if (drawing.length > 1 && drawing[0][0] === drawing[drawing.length - 1][0] && drawing[0][1] === drawing[drawing.length - 1][1]) drawing.pop();
    redrawDraft();
    if (drawing.length) map.fitBounds(L.latLngBounds(drawing));
    e.target.value = "";
  };
  document.querySelectorAll(".cmds button").forEach((b) => {
    b.onclick = async () => {
      const cmd = b.dataset.cmd;
      if (cmd === "LOAD") {
        if (!drawing) { startDrawing(); return; }
        if (drawing.length < 3) { toast("LOAD needs at least 3 boundary points", true); return; }
        if (await send("LOAD", { boundary: drawing })) { stopDrawing(); fitted = false; }
        return;
      }
      const ask = { START: "START the mission? After START only RECALL and ABORT are available.",
        RECALL: "RECALL all drones (stop the mission, return to launch)?", ABORT: "ABORT: every drone LANDs in place now?" }[cmd];
      if (ask && !window.confirm(ask)) return;
      send(cmd);
    };
  });
  function lockButtons(phase) {
    const pre = phase === "SETUP" || phase === "READY";
    $("b-load").disabled = !pre;
    $("b-start").disabled = phase !== "READY";
    $("b-recall").disabled = !(phase === "SEARCH" || phase === "DELIVER");
    $("b-abort").disabled = phase === "DONE" || !S;
    if (!pre && drawing) stopDrawing();
  }

  // ------------------------------------------------------------------ video wall (every feed at once)
  function buildWall(fleet) {
    const wall = $("videos");
    wall.innerHTML = ""; tiles = {};
    const drones = fleet.drones.slice();
    const groups = [drones.filter((d) => d.search), drones.filter((d) => !d.search)].filter((g) => g.length);
    // Pad to at least MIN_TILES so the wall layout never collapses below five tiles.
    let total = drones.length;
    groups.forEach((g, gi) => {
      const cols = Math.max(1, Math.ceil(g.length / 2));
      const el = document.createElement("div");
      el.className = "vgroup";
      el.style.flex = String(cols);
      el.style.gridTemplateColumns = "repeat(" + cols + ", minmax(0, 1fr))";
      el.setAttribute("aria-label", gi === 0 && g[0].search ? "searchers" : "deliverers");
      g.forEach((d) => el.appendChild(makeTile(d)));
      if (gi === groups.length - 1) while (total < MIN_TILES) { el.appendChild(makeTile(null)); total++; }
      wall.appendChild(el);
    });
  }
  function makeTile(d) {
    const t = document.createElement("div");
    t.className = "tile dead";
    const name = d ? d.name : "-", role = d ? d.role : "spare slot";
    t.innerHTML = '<img alt=""><canvas></canvas><div class="novideo">NO VIDEO<small></small></div>' +
      '<div class="cap"><span><b style="color:' + (d ? colorOf[d.sysid] : "#8b949e") + '">' + esc(name) + "</b>" + esc(role) +
      '</span><span class="stats">-- fps · -- ms</span></div>';
    if (!d) { t.querySelector(".novideo small").textContent = "not in fleet YAML"; return t; }
    const rec = { el: t, img: t.querySelector("img"), cv: t.querySelector("canvas"), stats: t.querySelector(".stats"),
      why: t.querySelector(".novideo small"), d: d, url: null, busy: false, ageMs: null, ok: false };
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
    const fps = v ? v.fps : null;
    const lat = r.ageMs != null && !isNaN(r.ageMs) ? r.ageMs : (v && v.age_s != null ? v.age_s * 1000 : null);
    const live = r.d.video_type !== "none" && v && v.ok && r.gotFrame;
    r.el.classList.toggle("dead", !live);
    r.el.classList.toggle("slow", !!live && lat != null && lat > SLOW_MS);
    if (!live && r.d.video_type !== "none") r.why.textContent = !v ? "no report from Garuda" : (!v.ok ? "link lost / capture missing" : "no frames in ring");
    r.stats.textContent = (live ? fix(fps, 1) : "0") + " fps · " + (live && lat != null ? fix(lat, 0) : "--") + " ms";
    // detection boxes (Garuda) over the letter-boxed frame
    const cv = r.cv, w = cv.clientWidth, h = cv.clientHeight;
    if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
    const g = cv.getContext("2d");
    g.clearRect(0, 0, w, h);
    const dets = (S && S.dets && S.dets[r.d.sysid]) || [];
    if (!live || !dets.length) return;
    const s = Math.min(w / FRAME_W, h / FRAME_H), ox = (w - FRAME_W * s) / 2, oy = (h - FRAME_H * s) / 2;
    g.lineWidth = 2; g.font = "11px sans-serif";
    dets.forEach((d) => {
      const b = d.bbox;
      g.strokeStyle = d.purpose === "NADIR_RETAG" ? "#58a6ff" : "#f85149";
      g.strokeRect(ox + b[0] * s, oy + b[1] * s, (b[2] - b[0]) * s, (b[3] - b[1]) * s);
      g.fillStyle = g.strokeStyle;
      g.fillText(d.cls + " " + fix(d.conf, 2), ox + b[0] * s, oy + b[1] * s - 3);
      if (d.purpose === "NADIR_RETAG") {
        const cx = ox + (b[0] + b[2]) / 2 * s, cy = oy + (b[1] + b[3]) / 2 * s;
        g.beginPath(); g.moveTo(cx - 10, cy); g.lineTo(cx + 10, cy); g.moveTo(cx, cy - 10); g.lineTo(cx, cy + 10); g.stroke();
      }
    });
  }

  // ------------------------------------------------------------------ render state
  function clock(m) {
    if (!m || m.clock_s == null) return "--:--";
    const s = Math.max(0, Math.floor(m.clock_s));
    return "T+" + String(Math.floor(s / 60)).padStart(2, "0") + ":" + String(s % 60).padStart(2, "0");
  }
  function render() {
    const m = S.mission, fleet = S.fleet;
    const key = JSON.stringify(fleet.drones.map((d) => [d.sysid, d.name, d.role, d.video_type, d.search]));
    if (key !== fleetKey) {
      fleetKey = key; colorOf = {};
      fleet.drones.forEach((d, i) => (colorOf[d.sysid] = COLORS[i % COLORS.length]));
      buildWall(fleet);
    }
    $("preset").textContent = fleet.preset + " · " + fleet.drones.length + " drones";
    const phase = m ? m.phase : "SETUP";
    $("phase").textContent = m ? phase : "waiting for Brahma";
    $("clock").textContent = clock(m);
    lockButtons(m ? phase : null);
    const p = (m && m.progress) || {};
    $("progress").textContent = "survivors " + (p.survivors || 0) + " · confirmed " + (p.confirmed || 0) +
      " · delivered " + (p.delivered || 0) + " · kits " + (p.kits_left != null ? p.kits_left : "-") + "/" + (p.kits_total || "-") +
      " · airborne " + (p.airborne || 0);
    $("bar-del").style.width = (p.kits_total ? 100 * (p.delivered || 0) / Math.max(1, Math.min(p.kits_total, Math.max(p.survivors || 0, 1))) : 0) + "%";
    const warns = ((m && m.warnings) || []).concat(fleet.warnings || []);
    $("warnings").textContent = warns.join("  ·  ");
    $("health").innerHTML = (S.health || []).map((h) => '<span class="pill ' + (h.alive ? "ok" : "bad") + '" title="restarts ' + esc(h.restarts) + '">' + esc(h.proc) + "</span>").join("");

    // map
    lyr.boundary.clearLayers();
    if (m && m.boundary && m.boundary.length) {
      const poly = L.polygon(m.boundary, { color: "#e6edf3", weight: 2, fill: false }).addTo(lyr.boundary);
      if (!fitted) { map.fitBounds(poly.getBounds().pad(0.1)); fitted = true; }
    }
    lyr.plan.clearLayers();
    (S.plan || []).forEach((pl) => { if (pl.path.length > 1) L.polyline(pl.path, { color: colorOf[pl.sysid] || "#888", weight: 1, opacity: 0.6, dashArray: "3 5" }).addTo(lyr.plan); });
    lyr.surv.clearLayers();
    (S.survivors || []).forEach((s) => {
      const col = { CANDIDATE: "#8b949e", CONFIRMED: "#f85149", ASSIGNED: "#d29922", DELIVERED: "#3fb950", REJECTED: "#484f58" }[s.status] || "#fff";
      L.circle([s.lat, s.lon], { radius: Math.max(1, s.sigma_m), color: col, weight: 1, fillOpacity: 0.15 }).addTo(lyr.surv);
      L.circleMarker([s.lat, s.lon], { radius: 6, color: "#000", weight: 1, fillColor: col, fillOpacity: 1 })
        .bindTooltip("#" + s.sid + " " + s.status).addTo(lyr.surv);
    });
    const byId = {};
    (S.drones || []).forEach((d) => {
      byId[d.sysid] = d;
      if (d.lat == null || d.lon == null) return;
      const ll = [d.lat, d.lon], col = colorOf[d.sysid] || "#fff";
      if (!tracks[d.sysid]) tracks[d.sysid] = L.polyline([], { color: col, weight: 2, opacity: 0.7 }).addTo(lyr.drones);
      const tr = tracks[d.sysid], pts = tr.getLatLngs(), last = pts[pts.length - 1];
      if (!last || map.distance(last, ll) > 1) { tr.addLatLng(ll); if (pts.length > 600) { pts.shift(); tr.setLatLngs(pts); } }
      const icon = L.divIcon({ className: "", html: '<div class="drone-icon" style="background:' + col + ';width:26px;height:26px">' + esc(d.name) + "</div>", iconSize: [26, 26] });
      if (!droneMk[d.sysid]) droneMk[d.sysid] = L.marker(ll, { icon: icon }).addTo(lyr.drones);
      droneMk[d.sysid].setLatLng(ll).setIcon(icon);
    });

    // drone cards: searchers left, deliverers right
    const fd = fleet.drones;
    const card = (f) => {
      const d = byId[f.sysid] || {}, v = (S.video || {})[f.sysid] || {}, k = (S.delay || {})[f.sysid] || {};
      return '<div class="card' + (d.link_ok === false ? " lost" : "") + '" style="--c:' + colorOf[f.sysid] + '">' +
        '<div class="h"><span>' + esc(f.name) + " <span class=r>#" + f.sysid + "</span></span><span>" + esc(d.state || "-") + "</span></div>" +
        '<div class="r">' + esc(f.role) + " · " + esc(d.mode || "-") + (d.armed ? " · ARMED" : "") + "</div>" +
        "<div>bat " + fix(d.battery_pct, 0) + "% · alt " + fix(d.alt_rel_m, 1) + " m</div>" +
        "<div>link " + (d.link_ok ? "OK" : "LOST") + " · vid " + (v.ok ? fix(v.fps, 0) + " fps" : "NO") + "</div>" +
        "<div>kits " + (d.kits_left != null ? d.kits_left : f.kits) + "/" + f.kits + " · task " + (d.task_tid != null ? "#" + d.task_tid : "-") + "</div>" +
        '<div class="r">sector ' + (d.sector_id != null ? d.sector_id : "-") + " · Kala " + fix(k.delay_ms, 0) + " ms " + esc(k.source || "") + "</div></div>";
    };
    $("cards").innerHTML = [fd.filter((f) => f.search), fd.filter((f) => !f.search)].filter((g) => g.length)
      .map((g) => '<div class="cgroup">' + g.map(card).join("") + "</div>").join("");

    const nameOf = {}; fd.forEach((f) => (nameOf[f.sysid] = f.name));
    $("surv").tBodies[0].innerHTML = (S.survivors || []).map((s) =>
      "<tr><td>" + s.sid + "</td><td>" + fix(s.lat, 6) + "</td><td>" + fix(s.lon, 6) + "</td><td>" + fix(s.sigma_m, 1) + "</td><td>" + s.n_hits +
      '</td><td class="' + esc(s.status) + '">' + esc(s.status) + "</td><td>" + esc(nameOf[s.found_by] || "-") + "</td><td>" + esc(nameOf[s.delivered_by] || "-") + "</td></tr>").join("");

    const logEl = $("log"), atBottom = logEl.scrollTop + logEl.clientHeight >= logEl.scrollHeight - 4;
    logEl.innerHTML = (S.events || []).map((e) => {
      const t = e.t ? new Date(e.t * 1000).toLocaleTimeString() : "";
      return '<div class="' + esc(e.level) + '">' + esc(t) + " " + esc(e.src || "") + ": " + esc(e.text) + "</div>";
    }).join("");
    if (atBottom) logEl.scrollTop = logEl.scrollHeight;
    Object.values(tiles).forEach(paintTile);
  }

  async function poll() {
    try {
      const r = await fetch("/api/state", { cache: "no-store" });
      S = await r.json();
      render();
    } catch (e) {
      $("phase").textContent = "Sanjaya offline";
    }
    setTimeout(poll, POLL_MS);
  }
  poll();
})();
