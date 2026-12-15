/* Sanjaya 3D view: the same live /api/state, drawn with vendored three.js (no CDN, works offline).
   World frame: local metres around the mission origin. x = east, y = up, z = south (three.js is right-handed, y-up). */
(function () {
  "use strict";
  const TRAIL_KEEP = 1500;
  const SV_COL = { CANDIDATE: "--s-cand", CONFIRMED: "--s-conf", ASSIGNED: "--s-asg", DELIVERED: "--s-del", REJECTED: "--s-rej" };
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim() || "#888";
  const R = 6371008.8, D2R = Math.PI / 180;

  let ok = false, visible = false, framed = false, el, renderer, scene, camera, origin = null, raf = 0;
  let groups = {}, drones = {}, trails = {}, labels = {}, sig = {}, followId = null, lastS = null, colorOf = {}, nameOf = {};
  // Orbit state (around `target`): distance, azimuth (around y), elevation (from horizon).
  const cam = { target: null, dist: 300, goal: 300, anchor: null, az: -0.6, el: 0.75 };
  let onFollowChange = null;
  // Offline basemap draped on the ground: same /tiles/{layer} the 2D map uses.
  let baseName = null, baseMeta = null, groundSize = 400, drapeKey = "", drapeSeq = 0;

  function enu(lat, lon, alt) {
    return new THREE.Vector3((lon - origin[1]) * D2R * R * Math.cos(origin[0] * D2R), alt || 0, -(lat - origin[0]) * D2R * R);
  }
  function setOrigin(S) {
    if (origin) return true;
    const b = S.mission && S.mission.boundary;
    if (b && b.length) {
      let la = 0, lo = 0; b.forEach((p) => { la += p[0]; lo += p[1]; });
      origin = [la / b.length, lo / b.length];
    } else {
      const d = (S.drones || []).find((x) => x.lat != null);
      if (d) origin = [d.lat, d.lon];
    }
    return !!origin;
  }

  function init(container) {
    el = container;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
    } catch (e) {
      el.innerHTML = '<div class="v3-fail">3D view needs WebGL, which this browser has disabled.<br><small>' + String(e) + "</small></div>";
      return false;
    }
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    el.appendChild(renderer.domElement);
    scene = new THREE.Scene();
    camera = new THREE.PerspectiveCamera(50, 1, 0.5, 20000);
    cam.target = new THREE.Vector3();
    scene.add(new THREE.HemisphereLight(0xcff7f3, 0x1a2230, 1.1));
    const sun = new THREE.DirectionalLight(0xffffff, 1.2); sun.position.set(200, 400, 150); scene.add(sun);
    ["base", "ground", "area", "plan", "cov", "trails", "surv", "targets", "drones"].forEach((k) => { groups[k] = new THREE.Group(); scene.add(groups[k]); });
    bindControls();
    new ResizeObserver(resize).observe(el);
    ok = true;
    return true;
  }

  function resize() {
    if (!ok) return;
    const w = el.clientWidth, h = el.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    renderer.domElement.style.width = w + "px"; renderer.domElement.style.height = h + "px";
    camera.aspect = w / h; camera.updateProjectionMatrix();
  }

  // ------------------------------------------------------------------ orbit / pan / zoom (mouse + touch-ish)
  function bindControls() {
    const cv = renderer.domElement;
    cv.style.touchAction = "none";
    const pts = new Map();  // active pointers (mouse, pen or fingers)
    let drag = null, pinch = null, padUntil = 0;
    cv.addEventListener("contextmenu", (e) => e.preventDefault());
    const right = () => new THREE.Vector3(Math.cos(cam.az), 0, -Math.sin(cam.az));
    const fwd = () => new THREE.Vector3(-Math.sin(cam.az), 0, -Math.cos(cam.az));
    function pan(dx, dy) {
      if (followId != null) setFollow(null);
      const k = cam.dist / el.clientHeight * 1.1;
      cam.target.addScaledVector(right(), -dx * k).addScaledVector(fwd(), dy * k);
      cam.anchor = null; cam.goal = cam.dist;
    }
    function pinchState() {
      const [a, b] = [...pts.values()];
      return { d: Math.hypot(a.x - b.x, a.y - b.y) || 1, mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2 };
    }
    cv.addEventListener("pointerdown", (e) => {
      cv.setPointerCapture(e.pointerId);
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pts.size === 2) { drag = null; pinch = pinchState(); }
      else if (pts.size === 1) drag = { x: e.clientX, y: e.clientY, pan: e.button === 2 || e.shiftKey };
    });
    cv.addEventListener("pointermove", (e) => {
      if (!pts.has(e.pointerId)) return;
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pinch && pts.size >= 2) {  // two fingers: pinch = zoom toward the midpoint, move = pan
        const p = pinchState();
        zoomTo(cam.dist * pinch.d / p.d, p.mx, p.my, true);
        pan(p.mx - pinch.mx, p.my - pinch.my);
        pinch = p;
        return;
      }
      if (!drag) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      drag.x = e.clientX; drag.y = e.clientY;
      if (drag.pan) pan(dx, dy);
      else {
        cam.az -= dx * 0.006;
        cam.el = Math.max(0.05, Math.min(1.5, cam.el + dy * 0.006));
      }
    });
    const end = (e) => {
      pts.delete(e.pointerId);
      if (pts.size < 2) pinch = null;
      if (pts.size === 1) { const p = [...pts.values()][0]; drag = { x: p.x, y: p.y, pan: false }; }
      if (!pts.size) drag = null;
    };
    cv.addEventListener("pointerup", end); cv.addEventListener("pointercancel", end);
    // Wheel: mouse notches zoom, ctrl+wheel (trackpad pinch in Chrome/Edge) zooms, two-finger trackpad scroll pans.
    cv.addEventListener("wheel", (e) => {
      e.preventDefault();
      const px = e.deltaMode === 1 ? 40 : e.deltaMode === 2 ? 800 : 1;
      const dx = e.deltaX * px, dy = e.deltaY * px, now = performance.now();
      if (e.ctrlKey) return zoomTo(cam.goal * Math.exp(dy * 0.01), e.clientX, e.clientY, true);
      const pad = e.deltaMode === 0 && (dx !== 0 || dy % 1 !== 0 || Math.abs(dy) < 50);
      if (pad || now < padUntil) { padUntil = now + 220; return pan(-dx, -dy); }
      zoomTo(cam.goal * Math.exp(Math.sign(dy) * Math.min(1, Math.abs(dy) / 100) * 0.35), e.clientX, e.clientY, false);
    }, { passive: false });
  }
  // Zoom toward the ground point under (cx, cy): the orbit target slides toward it as the camera closes in.
  const ray = new THREE.Raycaster(), ground = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
  function zoomTo(dist, cx, cy, now) {
    dist = Math.max(15, Math.min(8000, dist));
    let hit = null;
    if (followId == null) {
      const r = renderer.domElement.getBoundingClientRect();
      ray.setFromCamera(new THREE.Vector2((cx - r.left) / r.width * 2 - 1, -((cy - r.top) / r.height) * 2 + 1), camera);
      hit = ray.ray.intersectPlane(ground, new THREE.Vector3());
    }
    cam.anchor = hit; cam.goal = dist;
    if (now) applyZoom(1);
  }
  function applyZoom(k) {
    if (Math.abs(cam.goal - cam.dist) < 0.01) { cam.dist = cam.goal; return; }
    const nd = cam.dist + (cam.goal - cam.dist) * k;
    if (cam.anchor) cam.target.lerp(cam.anchor, 1 - nd / cam.dist);
    cam.dist = nd;
  }
  function placeCamera() {
    applyZoom(0.3);
    if (followId != null && drones[followId]) cam.target.lerp(drones[followId].root.position.clone().setY(drones[followId].root.position.y * 0.5), 0.15);
    const c = Math.cos(cam.el);
    camera.position.set(cam.target.x + cam.dist * c * Math.sin(cam.az), cam.target.y + cam.dist * Math.sin(cam.el), cam.target.z + cam.dist * c * Math.cos(cam.az));
    camera.lookAt(cam.target);
  }
  function resetView() {
    setFollow(null);
    const box = new THREE.Box3();
    [groups.area, groups.plan, groups.drones].forEach((g) => box.expandByObject(g));
    if (box.isEmpty()) { cam.target.set(0, 0, 0); cam.dist = 300; }
    else {
      box.getCenter(cam.target); cam.target.y = 0;
      const s = box.getSize(new THREE.Vector3());
      cam.dist = Math.max(80, Math.max(s.x, s.z) * 1.25);
    }
    cam.az = -0.6; cam.el = 0.75; cam.goal = cam.dist; cam.anchor = null;
  }
  function setFollow(id) {
    followId = id != null && drones[id] ? id : null;
    if (followId != null) { cam.dist = Math.min(cam.dist, 140); cam.goal = cam.dist; cam.anchor = null; }
    if (onFollowChange) onFollowChange(followId);
  }

  // ------------------------------------------------------------------ helpers
  function clear(g) {
    while (g.children.length) {
      const o = g.children.pop();
      o.traverse((x) => { if (x.geometry) x.geometry.dispose(); if (x.material) { if (x.material.map) x.material.map.dispose(); x.material.dispose(); } });
    }
  }
  function line(pts, color, opts) {
    const geo = new THREE.BufferGeometry().setFromPoints(pts);
    const mat = opts && opts.dashed ? new THREE.LineDashedMaterial({ color: color, dashSize: 4, gapSize: 3, transparent: true, opacity: 0.9 })
      : new THREE.LineBasicMaterial({ color: color, transparent: true, opacity: (opts && opts.opacity) || 1 });
    const l = new THREE.Line(geo, mat);
    if (opts && opts.dashed) l.computeLineDistances();
    return l;
  }
  // Flat ribbon on the ground following `pts` with full width `w` metres (sweep coverage footprint).
  function ribbon(pts, w, color, opacity) {
    const pos = [], idx = [];
    for (let i = 0; i < pts.length; i++) {
      const a = pts[Math.max(0, i - 1)], b = pts[Math.min(pts.length - 1, i + 1)];
      const dx = b.x - a.x, dz = b.z - a.z, n = Math.hypot(dx, dz) || 1;
      const nx = -dz / n * w / 2, nz = dx / n * w / 2;
      pos.push(pts[i].x + nx, 0.15, pts[i].z + nz, pts[i].x - nx, 0.15, pts[i].z - nz);
      if (i) { const k = 2 * i; idx.push(k - 2, k - 1, k, k - 1, k + 1, k); }
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); geo.setIndex(idx);
    return new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: color, transparent: true, opacity: opacity, depthWrite: false, side: THREE.DoubleSide }));
  }
  function label(text, color, scale) {
    const c = document.createElement("canvas"), g = c.getContext("2d"), fs = 44;
    g.font = "bold " + fs + "px ui-monospace, Consolas, monospace";
    const w = Math.ceil(g.measureText(text).width) + 28;
    c.width = w; c.height = fs + 22;
    g.font = "bold " + fs + "px ui-monospace, Consolas, monospace";
    g.fillStyle = color; g.beginPath();
    if (g.roundRect) g.roundRect(0, 0, w, c.height, 12); else g.rect(0, 0, w, c.height);
    g.fill();
    g.fillStyle = "#000"; g.textBaseline = "middle"; g.fillText(text, 14, c.height / 2 + 2);
    const tex = new THREE.CanvasTexture(c); tex.colorSpace = THREE.SRGBColorSpace;
    const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, depthTest: false, transparent: true }));
    sp.renderOrder = 10;
    const s = scale || 1;
    sp.scale.set(w / c.height * 5 * s, 5 * s, 1);
    sp.userData.text = text;
    return sp;
  }

  // ------------------------------------------------------------------ static-ish layers (rebuilt only when their data changes)
  function buildArea(S) {
    const b = S.mission && S.mission.boundary, key = JSON.stringify(b) + document.documentElement.dataset.theme;
    if (sig.area === key) return;
    sig.area = key; sig.areaB = JSON.stringify(b); clear(groups.area); clear(groups.ground);
    const fg = css("--fg"), gridCol = css("--line");
    let size = 400;
    if (b && b.length >= 3) {
      const pts = b.map((p) => enu(p[0], p[1], 0));
      const shape = new THREE.Shape(pts.map((p) => new THREE.Vector2(p.x, -p.z)));
      const fill = new THREE.Mesh(new THREE.ShapeGeometry(shape), new THREE.MeshBasicMaterial({ color: css("--acc"), transparent: true, opacity: 0.08, depthWrite: false, side: THREE.DoubleSide }));
      fill.rotation.x = -Math.PI / 2; fill.position.y = 0.05; groups.area.add(fill);
      const loop = pts.concat([pts[0]]);
      groups.area.add(line(loop.map((p) => p.clone().setY(0.3)), fg));
      // Walls make the area readable from a low camera angle.
      const wall = [], h = 6;
      for (let i = 0; i < pts.length; i++) {
        const a = pts[i], c = pts[(i + 1) % pts.length];
        wall.push(a.x, 0, a.z, c.x, 0, c.z, c.x, h, c.z, a.x, 0, a.z, c.x, h, c.z, a.x, h, a.z);
      }
      const wg = new THREE.BufferGeometry(); wg.setAttribute("position", new THREE.Float32BufferAttribute(wall, 3));
      groups.area.add(new THREE.Mesh(wg, new THREE.MeshBasicMaterial({ color: fg, transparent: true, opacity: 0.08, side: THREE.DoubleSide, depthWrite: false })));
      groups.area.add(line(loop.map((p) => p.clone().setY(h)), fg, { opacity: 0.35 }));
      const bx = new THREE.Box3().setFromPoints(pts), s = bx.getSize(new THREE.Vector3());
      size = Math.max(200, Math.ceil(Math.max(s.x, s.z) * 1.6 / 50) * 50);
    }
    groundSize = size; drape();
    const gh = new THREE.GridHelper(size, size / 10, gridCol, gridCol);
    gh.material.transparent = true; gh.material.opacity = baseName ? 0.12 : 0.35;
    groups.ground.add(gh);
    // North arrow on the ground.
    const n = new THREE.Mesh(new THREE.ConeGeometry(4, 12, 3), new THREE.MeshBasicMaterial({ color: css("--bad") }));
    n.rotation.x = -Math.PI / 2; n.position.set(-size / 2 + 10, 0.5, -size / 2 + 10); groups.ground.add(n);
    const nl = label("N", css("--acc"), 0.8); nl.position.set(-size / 2 + 10, 6, -size / 2 + 22); groups.ground.add(nl);
  }
  function buildPlan(S) {
    const key = JSON.stringify((S.plan || []).map((p) => [p.sysid, p.swath_m, p.path.length, p.path[0], p.path[p.path.length - 1]]));
    if (sig.plan === key) return;
    sig.plan = key; clear(groups.plan);
    (S.plan || []).forEach((pl) => {
      if (pl.path.length < 2) return;
      const col = colorOf[pl.sysid] || "#888", pts = pl.path.map((p) => enu(p[0], p[1], 0.4));
      groups.plan.add(line(pts, col, { dashed: true }));
      if (pl.swath_m) groups.plan.add(ribbon(pts, pl.swath_m, col, 0.07));
    });
  }

  // ------------------------------------------------------------------ live layers
  function droneObj(sysid, col) {
    const root = new THREE.Group();
    const body = new THREE.Group();
    const mat = new THREE.MeshStandardMaterial({ color: col, roughness: 0.5, metalness: 0.1, emissive: col, emissiveIntensity: 0.25 });
    const nose = new THREE.Mesh(new THREE.ConeGeometry(2.2, 6, 4), mat);
    nose.rotation.x = -Math.PI / 2; body.add(nose);           // points -z (north) at heading 0
    const arm = new THREE.Mesh(new THREE.BoxGeometry(9, 0.6, 0.9), new THREE.MeshStandardMaterial({ color: 0x2a3440, metalness: 0.4, roughness: 0.5 }));
    body.add(arm); const arm2 = arm.clone(); arm2.rotation.y = Math.PI / 2; body.add(arm2);
    root.add(body);
    const stalk = line([new THREE.Vector3(0, 0, 0), new THREE.Vector3(0, -1, 0)], col, { opacity: 0.6 });
    root.add(stalk);
    const shadow = new THREE.Mesh(new THREE.RingGeometry(2.5, 4, 24), new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 0.6, side: THREE.DoubleSide, depthWrite: false }));
    shadow.rotation.x = -Math.PI / 2;
    groups.drones.add(shadow);
    groups.drones.add(root);
    return { root: root, body: body, stalk: stalk, shadow: shadow, mat: mat, label: null };
  }
  function updateDrones(S) {
    (S.drones || []).forEach((d) => {
      if (d.lat == null || d.lon == null) return;
      const col = colorOf[d.sysid] || "#ffffff";
      const o = drones[d.sysid] || (drones[d.sysid] = droneObj(d.sysid, col));
      const alt = Math.max(0, d.alt_rel_m || 0), p = enu(d.lat, d.lon, alt);
      o.root.position.copy(p);
      o.body.rotation.y = -(d.heading_deg || 0) * D2R;
      const sp = o.stalk.geometry.attributes.position; sp.setY(1, -alt); sp.needsUpdate = true;
      o.shadow.position.set(p.x, 0.2, p.z);
      o.mat.opacity = d.link_ok === false ? 0.35 : 1; o.mat.transparent = d.link_ok === false;
      const txt = (nameOf[d.sysid] || d.name) + "  " + alt.toFixed(0) + " m" + (d.link_ok === false ? "  NO LINK" : "");
      if (!o.label || o.label.userData.text !== txt) {
        if (o.label) { o.root.remove(o.label); o.label.material.map.dispose(); o.label.material.dispose(); }
        o.label = label(txt, d.link_ok === false ? "#ff4d5e" : col, 0.9); o.label.position.set(0, 8, 0); o.root.add(o.label);
      }
      // 3D trail (keeps altitude) + ground coverage while searching.
      const t = trails[d.sysid] || (trails[d.sysid] = { pts: [], cov: [], line: null, ribbon: null, covN: 0 });
      const last = t.pts[t.pts.length - 1];
      if (!last || last.distanceTo(p) > 1) {
        t.pts.push(p.clone()); if (t.pts.length > TRAIL_KEEP) t.pts.shift();
        if (d.state === "SEARCH" && alt > 3) t.cov.push(p.clone().setY(0));
        if (t.line) { groups.trails.remove(t.line); t.line.geometry.dispose(); }
        if (t.pts.length > 1) { t.line = line(t.pts, col, { opacity: 0.9 }); groups.trails.add(t.line); }
      }
      const sw = ((S.plan || []).find((x) => x.sysid === d.sysid) || {}).swath_m;
      if (sw && t.cov.length > 1 && t.cov.length !== t.covN) {
        t.covN = t.cov.length;
        if (t.ribbon) { groups.cov.remove(t.ribbon); t.ribbon.geometry.dispose(); t.ribbon.material.dispose(); }
        t.ribbon = ribbon(t.cov, sw, col, 0.28); groups.cov.add(t.ribbon);
      }
    });
  }
  function updateSurvivors(S) {
    const tasks = S.tasks || [], sv = S.survivors || [];
    const key = JSON.stringify(sv.map((s) => [s.sid, s.status, s.lat.toFixed(6), s.lon.toFixed(6), Math.round(s.sigma_m)])) + "|" +
      JSON.stringify(tasks.map((t) => [t.tid, t.sid, t.sysid, t.state])) + document.documentElement.dataset.theme;
    if (sig.surv !== key) {
      sig.surv = key; clear(groups.surv);
      sv.forEach((s) => {
        if (s.status === "REJECTED") return;
        const col = css(SV_COL[s.status] || "--fg"), p = enu(s.lat, s.lon, 0);
        const hgt = s.status === "CANDIDATE" ? 4 : 8;
        const pin = new THREE.Mesh(new THREE.CylinderGeometry(0.9, 0.9, hgt, 12), new THREE.MeshStandardMaterial({ color: col, emissive: col, emissiveIntensity: 0.3 }));
        pin.position.set(p.x, hgt / 2, p.z); groups.surv.add(pin);
        const head = new THREE.Mesh(new THREE.SphereGeometry(2, 16, 12), new THREE.MeshStandardMaterial({ color: col, emissive: col, emissiveIntensity: 0.4 }));
        head.position.set(p.x, hgt + 1.5, p.z); groups.surv.add(head);
        const ring = new THREE.Mesh(new THREE.RingGeometry(Math.max(1, s.sigma_m) - 0.4, Math.max(1, s.sigma_m), 40),
          new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 0.7, side: THREE.DoubleSide, depthWrite: false }));
        ring.rotation.x = -Math.PI / 2; ring.position.set(p.x, 0.25, p.z); groups.surv.add(ring);
        const tag = { CANDIDATE: "detected", CONFIRMED: "confirmed", ASSIGNED: "kit en route", DELIVERED: "served" }[s.status] || s.status;
        const lb = label("#" + s.sid + " " + tag, col, 0.7); lb.position.set(p.x, hgt + 6, p.z); groups.surv.add(lb);
      });
    }
    // Delivery targets: open tasks draw a beam over the survivor and a dashed leg from the assigned drone.
    clear(groups.targets);
    const byId = {}; sv.forEach((s) => (byId[s.sid] = s));
    tasks.forEach((t) => {
      const s = byId[t.sid];
      if (!s || s.status === "DELIVERED" || s.status === "REJECTED" || /DONE|FAIL|CANCEL/i.test(t.state || "")) return;
      const p = enu(s.lat, s.lon, 0), col = colorOf[t.sysid] || css("--s-asg");
      const beam = new THREE.Mesh(new THREE.CylinderGeometry(3, 3, 40, 24, 1, true),
        new THREE.MeshBasicMaterial({ color: css("--s-asg"), transparent: true, opacity: 0.18, side: THREE.DoubleSide, depthWrite: false }));
      beam.position.set(p.x, 20, p.z); groups.targets.add(beam);
      const tg = new THREE.Mesh(new THREE.TorusGeometry(5, 0.5, 8, 40), new THREE.MeshBasicMaterial({ color: css("--s-asg") }));
      tg.rotation.x = Math.PI / 2; tg.position.set(p.x, 0.4, p.z); groups.targets.add(tg);
      const dr = drones[t.sysid];
      if (dr) groups.targets.add(line([dr.root.position.clone(), p.clone().setY(1)], col, { dashed: true }));
    });
  }

  // ------------------------------------------------------------------ satellite drape
  const lon2x = (lon, n) => (lon + 180) / 360 * n;
  const lat2y = (lat, n) => (1 - Math.asinh(Math.tan(lat * D2R)) / Math.PI) / 2 * n;
  const x2lon = (x, n) => x / n * 360 - 180;
  const y2lat = (y, n) => Math.atan(Math.sinh(Math.PI * (1 - 2 * y / n))) / D2R;
  function drape() {
    if (!ok || !origin) return;
    const key = baseName ? [baseName, origin.join(","), groundSize, document.documentElement.dataset.theme].join("|") : "";
    if (key === drapeKey) return;
    drapeKey = key; clear(groups.base);
    if (!baseName || !baseMeta) return;
    const seq = ++drapeSeq;
    // Ground square (+ margin) in lat/lon, then the deepest cached zoom whose tile mosaic stays <= 2048 px.
    const half = groundSize * 0.75, dLat = half / (R * D2R), dLon = half / (R * D2R * Math.cos(origin[0] * D2R));
    const n0 = origin[0] + dLat, s0 = origin[0] - dLat, w0 = origin[1] - dLon, e0 = origin[1] + dLon;
    let z = Math.min(baseMeta.maxzoom, 19), x0, x1, y0, y1;
    for (; z >= baseMeta.minzoom; z--) {
      const n = Math.pow(2, z);
      x0 = Math.floor(lon2x(w0, n)); x1 = Math.floor(lon2x(e0, n)); y0 = Math.floor(lat2y(n0, n)); y1 = Math.floor(lat2y(s0, n));
      if ((x1 - x0 + 1) <= 8 && (y1 - y0 + 1) <= 8) break;
    }
    if (z < baseMeta.minzoom) return;
    const nx = x1 - x0 + 1, ny = y1 - y0 + 1, T = 256;
    const cv = document.createElement("canvas"); cv.width = nx * T; cv.height = ny * T;
    const g = cv.getContext("2d");
    g.fillStyle = css("--map-bg"); g.fillRect(0, 0, cv.width, cv.height);
    const jobs = [];
    for (let x = x0; x <= x1; x++) for (let y = y0; y <= y1; y++) {
      jobs.push(new Promise((res) => {
        const im = new Image();
        im.onload = () => { g.drawImage(im, (x - x0) * T, (y - y0) * T, T, T); res(1); };
        im.onerror = () => res(0);  // 204 / missing tile: leave the background
        im.src = "/tiles/" + baseName + "/" + z + "/" + x + "/" + y;
      }));
    }
    Promise.all(jobs).then((got) => {
      if (seq !== drapeSeq || !got.some(Boolean)) return;
      const n = Math.pow(2, z);
      const nw = enu(y2lat(y0, n), x2lon(x0, n), 0), se = enu(y2lat(y1 + 1, n), x2lon(x1 + 1, n), 0);
      const tex = new THREE.CanvasTexture(cv);
      if ("colorSpace" in tex && THREE.SRGBColorSpace) tex.colorSpace = THREE.SRGBColorSpace;
      tex.anisotropy = renderer.capabilities.getMaxAnisotropy ? renderer.capabilities.getMaxAnisotropy() : 1;
      const sun = document.documentElement.dataset.theme === "sun";
      const mat = new THREE.MeshBasicMaterial({ map: tex, depthWrite: false, color: sun ? 0xffffff : 0xb8b8b8 });
      const plane = new THREE.Mesh(new THREE.PlaneGeometry(se.x - nw.x, se.z - nw.z), mat);
      plane.rotation.x = -Math.PI / 2;
      plane.position.set((nw.x + se.x) / 2, -0.05, (nw.z + se.z) / 2);
      plane.renderOrder = -1;
      plane.userData.drape = { layer: baseName, z: z, tiles: got.filter(Boolean).length + "/" + got.length };
      groups.base.add(plane);
    });
  }
  function basemap(name, meta) {
    baseName = name; baseMeta = meta;
    sig.area = "";  // rebuild grid opacity
    if (lastS && ok && origin) update(lastS, colorOf, nameOf); else drape();
  }

  // ------------------------------------------------------------------ public
  function update(S, colors, names) {
    lastS = S; colorOf = colors || {}; nameOf = names || {};
    if (!ok || !S || !setOrigin(S)) return;
    buildArea(S); buildPlan(S); updateDrones(S); updateSurvivors(S);
    if (!framed || (sig.framedArea !== sig.areaB && S.mission && S.mission.boundary)) { framed = true; sig.framedArea = sig.areaB; resetView(); }
  }
  function frame() {
    if (!visible) { raf = 0; return; }
    const t = performance.now() / 1000;
    groups.targets && groups.targets.children.forEach((o) => { if (o.geometry && o.geometry.type === "TorusGeometry") o.scale.setScalar(1 + 0.25 * Math.sin(t * 4)); });
    placeCamera();
    renderer.render(scene, camera);
    raf = requestAnimationFrame(frame);
  }
  function show(container) {
    if (!el && !init(container)) return false;
    if (!ok) return false;
    visible = true;
    scene.background = new THREE.Color(css("--map-bg"));
    sig.area = ""; sig.surv = "";  // re-theme on every show
    resize();
    if (lastS) update(lastS, colorOf, nameOf);
    if (!raf) raf = requestAnimationFrame(frame);
    return true;
  }
  function hide() { visible = false; }
  function retheme() {
    if (!ok) return;
    scene.background = new THREE.Color(css("--map-bg"));
    sig.area = ""; sig.surv = "";
    if (lastS && visible) update(lastS, colorOf, nameOf);
  }

  window.Sanjaya3D = {
    available: () => typeof THREE !== "undefined",
    init: (c) => (el ? ok : init(c)),
    show: show, hide: hide, update: update, resetView: () => ok && resetView(), retheme: retheme,
    follow: (id) => ok && setFollow(id), following: () => followId,
    onFollow: (fn) => (onFollowChange = fn), isVisible: () => visible, basemap: basemap,
    camState: () => ({ dist: cam.dist, goal: cam.goal, az: cam.az, el: cam.el, follow: followId, target: cam.target ? cam.target.toArray() : null }),
    drapeInfo: () => (groups.base && groups.base.children[0] ? groups.base.children[0].userData.drape : null),
  };
})();
