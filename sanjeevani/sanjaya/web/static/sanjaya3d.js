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
  const cam = { target: null, dist: 300, az: -0.6, el: 0.75 };
  let onFollowChange = null;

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
    ["ground", "area", "plan", "cov", "trails", "surv", "targets", "drones"].forEach((k) => { groups[k] = new THREE.Group(); scene.add(groups[k]); });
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
    let drag = null;
    cv.addEventListener("contextmenu", (e) => e.preventDefault());
    cv.addEventListener("pointerdown", (e) => {
      drag = { x: e.clientX, y: e.clientY, pan: e.button === 2 || e.shiftKey };
      cv.setPointerCapture(e.pointerId);
    });
    cv.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      drag.x = e.clientX; drag.y = e.clientY;
      if (drag.pan) {
        if (followId != null) setFollow(null);
        const k = cam.dist / el.clientHeight * 1.1;
        const right = new THREE.Vector3(Math.cos(cam.az), 0, -Math.sin(cam.az));
        const fwd = new THREE.Vector3(-Math.sin(cam.az), 0, -Math.cos(cam.az));
        cam.target.addScaledVector(right, -dx * k).addScaledVector(fwd, dy * k);
      } else {
        cam.az -= dx * 0.006;
        cam.el = Math.max(0.05, Math.min(1.5, cam.el + dy * 0.006));
      }
    });
    const end = () => (drag = null);
    cv.addEventListener("pointerup", end); cv.addEventListener("pointercancel", end);
    cv.addEventListener("wheel", (e) => {
      e.preventDefault();
      cam.dist = Math.max(15, Math.min(8000, cam.dist * Math.exp(e.deltaY * 0.0012)));
    }, { passive: false });
  }
  function placeCamera() {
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
    cam.az = -0.6; cam.el = 0.75;
  }
  function setFollow(id) {
    followId = id != null && drones[id] ? id : null;
    if (followId != null) cam.dist = Math.min(cam.dist, 140);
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
    const gh = new THREE.GridHelper(size, size / 10, gridCol, gridCol);
    gh.material.transparent = true; gh.material.opacity = 0.35;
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
    onFollow: (fn) => (onFollowChange = fn), isVisible: () => visible,
  };
})();
