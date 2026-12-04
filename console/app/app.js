/* VEYRA operator console. Plays a gateway run's events.jsonl: saved runs, or live from console/serve.py. */
{
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const f1 = v => (v == null || !isFinite(v)) ? "–" : v.toFixed(1);
const pct = v => (v == null || !isFinite(v)) ? "–" : (v * 100).toFixed(v < 0.1 ? 1 : 0) + "%";
const nf = v => Math.round(Number(v || 0)).toLocaleString("en-US");
const setHtml = (el, h) => { if (el._h !== h) { el._h = h; el.innerHTML = h; } };
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const backOut = u => { const c = 1.7; return 1 + (c + 1) * (u - 1) ** 3 + c * (u - 1) ** 2; };
const ATTACK = {dos: "DoS flood", constPosOffset: "Fixed position offset", constSpeedOffset: "Fixed speed offset",
  randomPosOffset: "Random position", randomSpeedOffset: "Random speed", zeroSpeed: "Zero speed",
  suddenStop: "Sudden stop", feignedBraking: "Feigned braking", dataReplay: "Data replay", none: "honest"};
const GWS = ["GW-00", "GW-01", "GW-02"];
const VIEWS = {
  overview: ["Overview", "The whole system on one screen: readings from the cars, the gateway’s checks, the detector, the ledger and the agent."],
  network: ["Network map", "Cars at the positions they report, the three roadside units, and every reading on its way to a gateway."],
  detector: ["Detector", "LightGBM scores every accepted reading. A car is flagged when 4 of its last 6 readings are suspicious, and its readings are kept out."],
  ledger: ["DAG ledger", "Each gateway keeps its own copy of the DAG. A transaction is final once it has FT approvals and 3 gateways have signed it."],
  agent: ["RL agent", "Every 10 s the agent reads the alarm level and the backlog and sets the finalisation threshold (FT) for all three gateways."],
  compare: ["Compare systems", "The same recorded traffic through three versions of the system, played side by side."]};

/* ---------- colours, resolved from the CSS tokens ---------- */
let C = {};
const probe = document.createElement("i"); probe.style.display = "none"; document.body.appendChild(probe);
function readColours() {
  for (const k of ["bg", "side", "surface", "surface2", "border", "text", "muted", "faint", "blue", "amber", "red", "green", "mapbg", "bld", "road", "roadc"]) {
    probe.style.color = `var(--${k})`; C[k] = getComputedStyle(probe).color;
  }
  mapDirty = true;
}
const rgba = (c, a) => { const m = (c || "").match(/[\d.]+/g) || [0, 0, 0]; return `rgba(${m[0]},${m[1]},${m[2]},${a})`; };
function fit(cv) {
  const r = cv.getBoundingClientRect(), d = window.devicePixelRatio || 1;
  const W = Math.max(1, Math.round(r.width)), H = Math.max(1, Math.round(r.height));
  if (cv.width !== Math.round(W * d) || cv.height !== Math.round(H * d)) { cv.width = Math.round(W * d); cv.height = Math.round(H * d); }
  const x = cv.getContext("2d"); x.setTransform(d, 0, 0, d, 0, 0); return [x, W, H];
}

/* ---------- rolling numbers ---------- */
const NUMS = new Map();
function num(el, v, fmt = nf) {
  if (v == null || !isFinite(v)) { NUMS.delete(el); el.textContent = "–"; return; }
  let n = NUMS.get(el);
  if (!n || G.jump) { n = {cur: v, target: v, fmt}; NUMS.set(el, n); el.textContent = fmt(v); return; }
  n.target = v; n.fmt = fmt;
}
function tickNums() {
  for (const [el, n] of NUMS) {
    if (n.cur === n.target) continue;
    const d = n.target - n.cur;
    n.cur = Math.abs(d) < Math.max(.02, Math.abs(n.target) * .004) ? n.target : n.cur + d * .16;
    el.textContent = n.fmt(n.cur);
  }
}

/* ---------- state ---------- */
const G = {index: [], runs: {}, view: "overview", playing: true, speed: 5, truth: false, follow: true, maps: {},
  dagWin: 60, selCar: null, selTx: null, ruleCar: null, jump: false, dial: {a: null, v: 0}, hist: []};
let S = null, mapDirty = true, lastPanel = 0, lastReal = performance.now();

/* ---------- loading ---------- */
async function fetchText(url, onBytes) {
  const res = await fetch(url, {cache: "no-store"});
  if (!res.ok) throw new Error(`${url}: ${res.status}`);
  if (!res.body || !onBytes) return res.text();
  const rd = res.body.getReader(), parts = []; let n = 0;
  for (;;) { const {done, value} = await rd.read(); if (done) break; parts.push(value); n += value.length; onBytes(n); }
  return new TextDecoder().decode(await new Blob(parts).arrayBuffer());
}
function parseEvents(text) {
  const t = text.trim();
  if (t.startsWith("[")) return JSON.parse(t);
  return t.split("\n").filter(Boolean).map(l => { try { return JSON.parse(l); } catch { return null; } }).filter(Boolean);
}
function mapFor(meta) {
  const n = ((meta && meta.detector && meta.detector.site_name) || "").toLowerCase();
  return n.includes("vienna") ? "vienna" : n.includes("munich") ? "munich" : null;
}
async function loadMap(name) {
  if (!name) return null;
  if (!G.maps[name]) G.maps[name] = JSON.parse(await fetchText(`maps/${name}.json`));
  return G.maps[name];
}
async function loadRun(entry, progress) {
  if (G.runs[entry.id] && !entry.api) return G.runs[entry.id];
  let evs, next = 0;
  if (entry.api) { const j = JSON.parse(await fetchText(entry.events + "&from=0")); evs = parseEvents(j.text); next = j.next; }
  else evs = parseEvents(await fetchText(entry.events, progress));
  const run = {entry, evs, next};
  prepare(run);
  run.map = await loadMap(entry.map || mapFor(run.meta));
  G.runs[entry.id] = run;
  return run;
}

/* ---------- per-second series for the charts ---------- */
function prepare(run) {
  const evs = run.evs;
  evs.sort((a, b) => (a.t || 0) - (b.t || 0));
  run.meta = (evs.find(e => e.e === "meta") || {}).config || {};
  const T = Math.max(240, Math.ceil(evs.length ? evs[evs.length - 1].t : 0)), n = T + 1;
  const mk = v => new Array(n).fill(v);
  const ft = mk(null), alarm = mk(0), liesFin = mk(0), honFin = mk(0), honAcc = mk(0), med = mk(null), qCum = mk(0), backlog = mk(0);
  const sus10 = new Array(Math.ceil(n / 10)).fill(0), lastSeen = new Map(), flagAt = new Map(), flags = [], lieMarks = [], qs = new Set(), lats = [];
  let curFt = run.meta.FT ?? null, lf = 0, hf = 0, ha = 0, pubTx = 0, finTx = 0, sec = 0;
  const fill = upTo => {
    for (; sec <= Math.min(upTo, T); sec++) {
      ft[sec] = curFt; liesFin[sec] = lf; honFin[sec] = hf; honAcc[sec] = ha; qCum[sec] = qs.size; backlog[sec] = pubTx - finTx;
      med[sec] = lats.length ? lats[Math.floor((lats.length - 1) / 2)] : null;
      let act = 0, fl = 0;
      for (const [c, t] of lastSeen) if (t > sec - 10) { act++; if (flagAt.has(c) && flagAt.get(c) <= sec) fl++; }
      alarm[sec] = act ? fl / act : 0;
    }
  };
  for (const e of evs) {
    fill(Math.floor(e.t) - 1);
    if (e.e === "rd" && e.out !== "reject") { lastSeen.set(e.car, e.t); if (e.truth !== "malicious") ha++; if (e.sus) sus10[Math.floor(e.t / 10)]++; if (e.out === "quarantined") qs.add(e.rid); }
    else if (e.e === "q") qs.add(e.rid);
    else if (e.e === "flag") { flagAt.set(e.car, e.t); flags.push({t: e.t, car: e.car, truth: e.truth}); }
    else if (e.e === "ft") curFt = e.ft;
    else if (e.e === "tk" && e.ft != null) curFt = e.ft;
    else if (e.e === "pub") pubTx++;
    else if (e.e === "fin") {
      finTx++; lf += e.bad; hf += e.n - e.bad; if (e.bad) lieMarks.push({t: e.t, n: e.bad});
      let i = lats.length; lats.push(e.lat); while (i > 0 && lats[i - 1] > e.lat) { lats[i] = lats[i - 1]; i--; } lats[i] = e.lat;
    }
  }
  fill(T);
  run.scMax = Math.min(16, Math.max(6, Math.ceil(Math.max(-99, ...evs.filter(e => e.sc != null).map(e => e.sc)) + 1)));
  Object.assign(run, {T, ft, alarm, sus10, liesFin, honFin, honAcc, med, qCum, backlog, flags, lieMarks,
    hasRl: !!run.meta.rl, hasDet: !!run.meta.detector});
}

/* ---------- reducer: the gateway as of time t ---------- */
function fresh(run) {
  return {run, t: 0, i: 0, cars: new Map(), reads: new Map(), txs: new Map(), order: [], qset: new Set(), scores: [], decisions: [],
    c: {rd: 0, rej: 0, acc: 0, scored: 0, sus: 0, pubR: 0, pubTx: 0, finR: 0, finTx: 0, finBad: 0, finHon: 0, honAcc: 0, liesAcc: 0, flagged: 0, flaggedAtt: 0},
    gw: Object.fromEntries(GWS.map(g => [g, {rd: 0, hs: 0, held: 0}])), ft: run.meta.FT ?? null, ftEv: null, lats: [], flags: [],
    log: [], logN: 0, pulses: [], bursts: [], parts: new Map(), ended: false};
}
function car(id) {
  let c = S.cars.get(id);
  if (!c) { c = {id, pts: [], n: 0, lies: 0, sus: 0, q: 0, sc: [], flag: null, gw: null, last: 0, first: null, firstLie: null}; S.cars.set(id, c); }
  return c;
}
function rsuOf(gw) { const m = S.run.map; return m && m.rsus.find(r => r.id === gw); }
function log(t, kind, icon, title, sub) { S.log.unshift({id: ++S.logN, t, kind, icon, title, sub}); if (S.log.length > 60) S.log.pop(); }
function apply(e, fx) {
  const c = S.c, now = performance.now();
  switch (e.e) {
    case "meta": {
      const m = e.config || {};
      log(e.t, "green", "✓", `${(m.gateways || GWS).length} gateways online`, `${m.detector ? "Detector on" : "No detector"} · ${m.rl ? "RL agent sets FT" : `FT fixed at ${m.FT}`} · ${m.post_quantum ? "post-quantum crypto" : "classical crypto"}`);
      break;
    }
    case "hs": {
      const k = car(e.car); if (S.gw[e.gw]) S.gw[e.gw].hs++;
      if (!e.ok) log(e.t, "red", "×", `Handshake from ${e.car} refused`, "identity not registered on BC_ID");
      else if (e.ho) log(e.t, "grey", "↔", `${e.car} handed over to ${e.gw}`, "new ML-KEM session");
      k.gw = e.gw; break;
    }
    case "rd": {
      c.rd++;
      const k = car(e.car);
      if (e.out === "reject") { c.rej++; log(e.t, "red", "×", `Reading from ${e.car} rejected`, `${e.stage}: ${e.why || ""}`); break; }
      c.acc++; k.n++; k.gw = e.gw; k.last = e.t; if (k.first == null) k.first = e.t; if (S.gw[e.gw]) S.gw[e.gw].rd++;
      const mal = e.truth === "malicious";
      if (mal) { c.liesAcc++; k.lies++; if (k.firstLie == null) k.firstLie = e.t; } else c.honAcc++;
      if (e.x != null) { k.pts.push([e.t, e.x, e.y]); if (k.pts.length > 14) k.pts.shift(); }
      if (e.sc != null) { c.scored++; k.sc.push([e.t, e.sc, e.sus]); if (k.sc.length > 400) k.sc.shift(); S.scores.push([e.t, e.sc, e.sus, mal, fx ? now : 0]); }
      if (e.sus) { c.sus++; k.sus++; }
      if (k.flagPending) { k.flagWin = k.sc.slice(-6); k.flagPending = false; }
      S.reads.set(e.rid, {car: e.car, t: e.t, truth: e.truth, st: "held", tx: null});
      if (e.out === "quarantined") addQ(e.rid);
      if (fx) {
        if (e.x != null) { const r = rsuOf(e.gw); if (r) S.pulses.push({x0: e.x, y0: e.y, x1: r.x, y1: r.y, b: now, col: e.sus || e.out === "quarantined" ? "amber" : "blue", gw: e.gw}); }
        spawnPart(e.rid, !!e.sus, e.out === "quarantined", mal);
      }
      break;
    }
    case "q": addQ(e.rid); if (fx) partTo(e.rid, "q"); break;
    case "flag": {
      const k = car(e.car); k.flag = e.t; k.flagK = `${e.k} of last ${e.n}`; k.flagGw = e.gw; k.flagPending = true; c.flagged++;
      if (e.truth === "attacker") c.flaggedAtt++;
      S.flags.unshift({car: e.car, t: e.t, gw: e.gw});
      G.ruleCar = e.car;
      log(e.t, "amber", "!", `Car ${e.car} flagged by ${e.gw}`, `${e.k} of last ${e.n} readings suspicious · ${e.held_q} held readings quarantined`);
      if (fx) S.bursts.push({car: e.car, b: now});
      break;
    }
    case "pub": {
      const tx = {id: e.tx, gw: e.gw, t: e.t, par: e.par || [], rids: e.rids || [], n: e.n, bad: e.bad, w: 0, gsp: {}, sig: {}, fap: {}, fin: null, b: fx ? now : 0};
      tx.gsp[e.gw] = e.t; S.txs.set(e.tx, tx); S.order.push(tx);
      c.pubR += e.n; c.pubTx++;
      for (const r of tx.rids) { const rr = S.reads.get(r); if (rr) { rr.st = "pub"; rr.tx = e.tx; } if (fx) partTo(r, "dag"); }
      const seen = new Set(), stack = [...tx.par];
      while (stack.length) { const p = stack.pop(); if (seen.has(p)) continue; seen.add(p); const a = S.txs.get(p); if (!a) continue; a.w++; if (a.fin == null) stack.push(...a.par); }
      break;
    }
    case "gsp": { const tx = S.txs.get(e.tx); if (tx) tx.gsp[e.gw] = e.t; break; }
    case "sig": { const tx = S.txs.get(e.tx); if (tx) tx.sig[e.gw] = e.t; break; }
    case "fap": { const tx = S.txs.get(e.tx); if (tx) tx.fap[e.gw] = e.t; break; }
    case "fin": {
      const tx = S.txs.get(e.tx);
      if (tx) { tx.fin = e.t; tx.lat = e.lat; tx.ftAt = e.ft; tx.fb = fx ? now : 0; tx.fap[e.gw] = e.t; for (const g of e.signers || []) tx.sig[g] ??= e.t;
        for (const r of tx.rids) { const rr = S.reads.get(r); if (rr) rr.st = "fin"; if (fx) partTo(r, "fin"); } }
      c.finTx++; c.finR += e.n; c.finBad += e.bad; c.finHon += e.n - e.bad;
      let i = S.lats.length; S.lats.push(e.lat); while (i > 0 && S.lats[i - 1] > e.lat) { S.lats[i] = S.lats[i - 1]; i--; } S.lats[i] = e.lat;
      if (e.bad) log(e.t, "red", "!", `${e.tx} final with ${e.bad} lying reading${e.bad > 1 ? "s" : ""}`, "now permanent in the ledger");
      break;
    }
    case "ft": {
      S.ft = e.ft; S.ftEv = e; S.decisions.unshift({...e, b: fx ? now : 0});
      if (e.ft !== e.was) log(e.t, "blue", "FT", `FT ${e.was} → ${e.ft}`, `${(e.alarm * 100).toFixed(1)}% of ${e.active} cars flagged · backlog ${e.backlog}`);
      break;
    }
    case "tk": if (S.gw[e.gw]) S.gw[e.gw].held = e.held; if (e.ft != null && !S.run.hasRl) S.ft = e.ft; break;
    case "end": S.ended = true; log(e.t, "green", "✓", "Run finished", "the gateway wrote its summary"); break;
  }
}
function addQ(rid) {
  if (S.qset.has(rid)) return;
  S.qset.add(rid);
  const rr = S.reads.get(rid);
  if (rr) { rr.st = "q"; const k = S.cars.get(rr.car); if (k) k.q++; }
}
function advance(t, fx) {
  const evs = S.run.evs;
  while (S.i < evs.length && evs[S.i].t <= t) apply(evs[S.i++], fx);
  S.t = t;
}
function seek(t) {
  t = clamp(t, 0, S.run.T);
  if (t < S.t) S = fresh(S.run);
  advance(t, false);
  rebuildParts(); G.jump = true; mapDirty = true; G.dial.a = null;
  drawFrame(true); G.jump = false;
}

/* ---------- pipeline particles (overview) ---------- */
const FL = {veh: [.05, .5], radio: [.19, .5], alg3: [.33, .5], det: [.47, .5], hold: [.62, .5], dag: [.78, .5], fin: [.94, .5], q: [.55, .86]};
const ZONE = {hold: [.565, .36, .675, .64], dag: [.725, .36, .835, .64], fin: [.9, .4, .98, .6], q: [.47, .79, .63, .93]};
const inZone = z => { const r = ZONE[z]; return [r[0] + .01 + Math.random() * (r[2] - r[0] - .02), r[1] + .02 + Math.random() * (r[3] - r[1] - .04)]; };
function spawnPart(rid, sus, q, mal) {
  if (S.parts.size > 520 || G.view !== "overview") return;
  const y = .5 + (Math.random() - .5) * .14;
  S.parts.set(rid, {x: FL.veh[0], y, path: [[FL.radio[0], .5 + (Math.random() - .5) * .05], [FL.alg3[0], .5], [FL.det[0], .5], q ? inZone("q") : inZone("hold")],
    col: sus || q ? "amber" : "blue", mal, die: q, b: performance.now(), fade: 0});
}
function partTo(rid, where) {
  const p = S.parts.get(rid); if (!p) return;
  if (where === "q") { p.path = p.x < FL.det[0] - .001 ? [...p.path.filter(w => w[0] <= FL.det[0]), inZone("q")] : [inZone("q")]; p.col = "amber"; p.die = true; }
  else if (where === "dag") { p.path = [[ZONE.hold[2] + .005, p.y], inZone("dag")]; }
  else if (where === "fin") { p.path = [inZone("fin")]; p.col = p.mal ? "red" : "green"; p.die = true; }
}
function rebuildParts() {
  S.parts.clear();
  if (G.view !== "overview") return;
  let n = 0;
  for (const [rid, r] of S.reads) {
    if (r.st !== "held" && r.st !== "pub") continue;
    if (++n > 420) break;
    const [x, y] = inZone(r.st === "held" ? "hold" : "dag");
    S.parts.set(rid, {x, y, path: [], col: "blue", mal: r.truth === "malicious", die: false, b: 0, fade: 0});
  }
}
function drawFlow(dt) {
  const cv = $("flow"), [x, W, H] = fit(cv), m = S.run.meta;
  x.clearRect(0, 0, W, H);
  const P = ([u, v]) => [u * W, v * H];
  // zones
  const zone = (z, col, label) => { const r = ZONE[z]; x.fillStyle = rgba(col, .07); x.strokeStyle = rgba(col, .45); x.lineWidth = 1.2; x.setLineDash([4, 4]);
    x.beginPath(); x.roundRect(r[0] * W, r[1] * H, (r[2] - r[0]) * W, (r[3] - r[1]) * H, 12); x.fill(); x.stroke(); x.setLineDash([]);
    if (label) { x.fillStyle = rgba(col, .9); x.font = "600 11px Inter,system-ui"; x.textAlign = "center"; x.fillText(label, (r[0] + r[2]) / 2 * W, r[3] * H + 15); } };
  // rail
  x.lineCap = "round";
  const g = x.createLinearGradient(FL.veh[0] * W, 0, FL.fin[0] * W, 0); g.addColorStop(0, rgba(C.blue, .15)); g.addColorStop(.6, rgba(C.blue, .35)); g.addColorStop(1, rgba(C.green, .45));
  x.strokeStyle = g; x.lineWidth = 3; x.beginPath(); x.moveTo(...P(FL.veh)); x.lineTo(...P(FL.fin)); x.stroke();
  if (S.run.hasDet) { x.strokeStyle = rgba(C.amber, .35); x.lineWidth = 2; x.setLineDash([3, 5]); x.beginPath(); x.moveTo(...P(FL.det)); x.bezierCurveTo(FL.det[0] * W, .75 * H, FL.q[0] * W - 40, FL.q[1] * H, FL.q[0] * W - 30, FL.q[1] * H); x.stroke(); x.setLineDash([]); }
  zone("hold", C.blue, m.hold_s ? "held 10 s" : "buffer, published next tick");
  zone("dag", C.blue, "in the DAG, waiting for FT");
  zone("fin", C.green, "");
  if (S.run.hasDet) zone("q", C.amber, "");
  for (const k of ["veh", "radio", "alg3", "det"]) {
    const [px, py] = P(FL[k]), on = k !== "det" || S.run.hasDet;
    x.fillStyle = C.surface; x.strokeStyle = on ? C.blue : C.faint; x.lineWidth = 2.5; x.beginPath(); x.arc(px, py, 9, 0, 7); x.fill(); x.stroke();
    x.fillStyle = on ? C.blue : C.faint; x.beginPath(); x.arc(px, py, 3.5, 0, 7); x.fill();
  }
  // particles
  const now = performance.now(), sp = 520 * dt;
  for (const [rid, p] of S.parts) {
    let left = sp;
    while (left > 0 && p.path.length) {
      const [tx, ty] = p.path[0], dx = (tx - p.x) * W, dy = (ty - p.y) * H, d = Math.hypot(dx, dy);
      if (d <= left) { p.x = tx; p.y = ty; p.path.shift(); left -= d; } else { p.x += dx / d * left / W; p.y += dy / d * left / H; left = 0; }
    }
    if (!p.path.length && p.die) { p.fade += dt * 1.6; if (p.fade >= 1) { S.parts.delete(rid); continue; } }
    const a = 1 - p.fade, col = C[p.col];
    x.fillStyle = rgba(col, .9 * a); x.beginPath(); x.arc(p.x * W, p.y * H, 2.6, 0, 7); x.fill();
    if (p.path.length) { x.fillStyle = rgba(col, .18 * a); x.beginPath(); x.arc(p.x * W, p.y * H, 5.5, 0, 7); x.fill(); }
    if (G.truth && p.mal) { x.strokeStyle = rgba(C.red, a); x.lineWidth = 1.2; x.beginPath(); x.arc(p.x * W, p.y * H, 4.5, 0, 7); x.stroke(); }
  }
}
function flowLabels() {
  const c = S.c, run = S.run, m = run.meta, held = GWS.reduce((a, g) => a + (S.gw[g].held || 0), 0), carsSeen = [...S.cars.values()].filter(k => k.n).length;
  const st = [
    ["veh", "Vehicles", carsSeen, "on the road", ""], ["radio", "802.11p radio", c.rd, "readings in", ""],
    ["alg3", "PQ checks", c.acc, c.rej ? `passed · ${nf(c.rej)} rejected` : "passed Alg. 3", ""], ["det", "Detector", run.hasDet ? c.sus : null, run.hasDet ? "suspicious" : "off", ""],
    ["hold", m.hold_s ? "Hold 10 s" : "Buffer", held, "waiting now", ""], ["dag", "DAG", c.pubR, `in ${nf(c.pubTx)} tx`, ""],
    ["fin", "Final", c.finR, "3 of 3 signed", "f"]];
  if (run.hasDet) st.push(["q", "Quarantine", S.qset.size, `${c.flagged} car${c.flagged === 1 ? "" : "s"} flagged`, "q"]);
  const box = $("flowBox");
  if (box._n !== st.length) { box.querySelectorAll(".st").forEach(e => e.remove()); for (const s of st) { const d = document.createElement("div"); d.className = `st ${s[4]}`; d.dataset.k = s[0]; d.innerHTML = `<div class="a"></div><div class="n fig"></div><div class="t"></div>`; box.appendChild(d); } box._n = st.length; }
  for (const s of st) {
    const d = box.querySelector(`.st[data-k="${s[0]}"]`), [u, v] = FL[s[0]];
    d.style.left = (s[0] === "q" ? ZONE.q[2] * 100 + 6 : u * 100) + "%"; d.style.top = s[0] === "q" ? `calc(${ZONE.q[1] * 100}% - 4px)` : "4%";
    if (s[0] === "q") { d.style.transform = "none"; d.style.textAlign = "left"; }
    d.querySelector(".a").textContent = s[1]; num(d.querySelector(".n"), s[2]); d.querySelector(".t").textContent = s[3];
  }
}

/* ---------- overview ---------- */
function spark(id, arr, upto, col, opts = {}) {
  const [x, W, H] = fit($(id)); x.clearRect(0, 0, W, H);
  const n = arr.length, vals = arr.slice(0, upto + 1).map(v => v == null ? null : v);
  const mx = opts.max ?? Math.max(1e-9, ...arr.filter(v => v != null)), mn = opts.min ?? 0;
  const X = i => i / (n - 1) * W, Y = v => H - 2 - (v - mn) / (mx - mn || 1) * (H - 4);
  x.beginPath(); let st = false, lx = 0;
  vals.forEach((v, i) => { if (v == null) return; if (!st) { x.moveTo(X(i), Y(v)); st = true; } else x.lineTo(X(i), Y(v)); lx = X(i); });
  if (!st) return;
  x.strokeStyle = col; x.lineWidth = 1.6; x.stroke();
  x.lineTo(lx, H); x.lineTo(X(vals.findIndex(v => v != null)), H); x.closePath();
  const g = x.createLinearGradient(0, 0, 0, H); g.addColorStop(0, rgba(col, .25)); g.addColorStop(1, rgba(col, 0)); x.fillStyle = g; x.fill();
  x.fillStyle = col; const lv = vals[vals.length - 1]; if (lv != null) { x.beginPath(); x.arc(lx, Y(lv), 2.6, 0, 7); x.fill(); }
}
function panelsOverview() {
  const c = S.c, r = S.run, s = Math.floor(S.t);
  if (c.finBad > (G.lastBad ?? 0) && !G.jump) { const k = $("kc0"); k.classList.remove("flash"); void k.offsetWidth; k.classList.add("flash"); }
  G.lastBad = c.finBad;
  num($("k0"), c.finBad); $("k0d").textContent = `of ${nf(c.liesAcc)} lies received`;
  num($("k1"), S.qset.size); $("k1d").textContent = r.hasDet ? `${c.flagged} car${c.flagged === 1 ? "" : "s"} flagged` : "no detector in this run";
  num($("k2"), c.honAcc ? c.finHon / c.honAcc * 100 : null, v => v.toFixed(0) + "%"); $("k2d").textContent = `${nf(c.finHon)} of ${nf(c.honAcc)}`;
  const md = S.lats.length ? S.lats[Math.floor((S.lats.length - 1) / 2)] : null;
  num($("k3"), md, v => v.toFixed(1) + " s"); $("k3d").textContent = `${nf(c.finTx)} of ${nf(c.pubTx)} transactions final`;
  num($("k4"), S.ft); $("k4d").textContent = r.hasRl ? "set by the RL agent" : "fixed by network size";
  spark("sp0", r.liesFin, s, C.red); spark("sp1", r.qCum, s, C.amber);
  spark("sp2", r.honFin.map((v, i) => r.honAcc[i] ? v / r.honAcc[i] : null), s, C.green, {max: 1});
  spark("sp3", r.med, s, C.muted); spark("sp4", r.ft, s, C.blue, {max: 14});
  flowLabels();
  // feed
  const feed = $("feed"), top = feed.firstElementChild ? +feed.firstElementChild.dataset.id : -1;
  if (G.jump || (S.log[0] && S.log[0].id < top) || feed._run !== S) { feed.innerHTML = ""; feed._run = S; }
  const have = feed.firstElementChild ? +feed.firstElementChild.dataset.id : 0, fresh_ = S.log.filter(l => l.id > have).reverse();
  for (const l of fresh_) {
    const d = document.createElement("div"); d.className = "ev" + (G.jump || have === 0 && fresh_.length > 3 ? "" : " in"); d.dataset.id = l.id;
    d.innerHTML = `<span class="ic ${l.kind}">${esc(l.icon)}</span><span class="m">${esc(l.title)}<small>${esc(l.sub)}</small></span><span class="tm tnum">${l.t.toFixed(1)} s</span>`;
    feed.prepend(d);
  }
  while (feed.children.length > 14) feed.lastElementChild.remove();
  // minis
  const fe = S.ftEv;
  num($("mFt"), S.ft);
  setHtml($("mRl"), r.hasRl ? (fe ? `<span>Cars flagged</span><span>${(fe.alarm * 100).toFixed(1)}% of ${fe.active}</span><span>Backlog</span><span>${fe.backlog} transactions</span><span>Last decision</span><span>${fe.t.toFixed(0)} s</span>` : `<span>Waiting</span><span>first decision at 20 s</span>`)
    : `<span>Agent</span><span>off in this run</span><span>FT</span><span>fixed by network size</span>`);
  num($("mFl"), c.flagged);
  const lf = S.flags[0];
  setHtml($("mDet"), r.hasDet ? `<span>Last flag</span><span>${lf ? `${esc(lf.car)} at ${lf.t.toFixed(0)} s` : "none yet"}</span><span>Kept out</span><span>${nf(S.qset.size)} readings</span><span>Suspicious</span><span>${nf(c.sus)} of ${nf(c.scored)}</span>`
    : `<span>Detector</span><span>off in this run</span><span>Kept out</span><span>nothing</span>`);
}

/* ---------- network map ---------- */
const V = {zoom: 1, px: 0, py: 0};
let mapCache = null, mapKey = "";
function mapXf(W, H) {
  const m = S.run.map; if (!m) return null;
  const [x0, y0, x1, y1] = m.bbox, bw = x1 - x0, bh = y1 - y0, s = Math.min(W / bw, H / bh) * 1.0 * V.zoom;
  const ox = W / 2 - (x0 + bw / 2) * s + V.px, oy = H / 2 - (y0 + bh / 2) * s + V.py;
  return {s, X: x => ox + x * s, Y: y => oy + y * s};
}
function drawMapBase(W, H, f) {
  const d = window.devicePixelRatio || 1, cv = mapCache || document.createElement("canvas");
  cv.width = Math.round(W * d); cv.height = Math.round(H * d); mapCache = cv;
  const x = cv.getContext("2d"); x.setTransform(d, 0, 0, d, 0, 0);
  x.fillStyle = C.mapbg; x.fillRect(0, 0, W, H);
  const m = S.run.map;
  x.fillStyle = C.bld; x.beginPath();
  for (const b of m.buildings) { x.moveTo(f.X(b[0]), f.Y(b[1])); for (let i = 2; i < b.length; i += 2) x.lineTo(f.X(b[i]), f.Y(b[i + 1])); x.closePath(); }
  x.fill();
  x.lineCap = "round"; x.lineJoin = "round";
  for (const pass of [0, 1]) for (const r of m.roads) {
    const w = Math.max(1, r.w * 5.7 * f.s);
    x.strokeStyle = pass ? C.road : C.roadc; x.lineWidth = pass ? w : w + 2.5;
    x.beginPath(); x.moveTo(f.X(r.p[0]), f.Y(r.p[1])); for (let i = 2; i < r.p.length; i += 2) x.lineTo(f.X(r.p[i]), f.Y(r.p[i + 1])); x.stroke();
  }
  for (const r of m.rsus) {
    const g = x.createRadialGradient(f.X(r.x), f.Y(r.y), 0, f.X(r.x), f.Y(r.y), r.r * f.s);
    g.addColorStop(0, rgba(C.blue, .14)); g.addColorStop(1, rgba(C.blue, .02));
    x.fillStyle = g; x.strokeStyle = rgba(C.blue, .5); x.lineWidth = 1.2; x.setLineDash([6, 6]);
    x.beginPath(); x.arc(f.X(r.x), f.Y(r.y), r.r * f.s, 0, 7); x.fill(); x.stroke(); x.setLineDash([]);
  }
}
function carPos(k, t) {
  const p = k.pts; if (!p.length) return null;
  const td = t - 1;
  if (td <= p[0][0]) return [p[0][1], p[0][2]];
  for (let i = 1; i < p.length; i++) if (td <= p[i][0]) { const a = p[i - 1], b = p[i], u = (td - a[0]) / Math.max(1e-6, b[0] - a[0]); return [a[1] + (b[1] - a[1]) * u, a[2] + (b[2] - a[2]) * u]; }
  return [p[p.length - 1][1], p[p.length - 1][2]];
}
function drawMap() {
  const cv = $("map"), [x, W, H] = fit(cv), f = mapXf(W, H);
  x.clearRect(0, 0, W, H);
  if (!f) { x.fillStyle = C.muted; x.font = "14px Inter,system-ui"; x.fillText("No map for this site", 24, 80); return; }
  const key = `${W}x${H}:${V.zoom}:${V.px}:${V.py}`;
  if (mapDirty || key !== mapKey) { drawMapBase(W, H, f); mapKey = key; mapDirty = false; }
  x.drawImage(mapCache, 0, 0, W, H);
  const now = performance.now();
  S.pulses = S.pulses.filter(p => now - p.b < 700).slice(-90);
  const hit = {};
  for (const p of S.pulses) {
    const u = (now - p.b) / 700, col = C[p.col], e = 1 - (1 - u) ** 3;
    x.strokeStyle = rgba(col, .35 * (1 - u)); x.lineWidth = 1.2; x.beginPath(); x.moveTo(f.X(p.x0), f.Y(p.y0)); x.lineTo(f.X(p.x1), f.Y(p.y1)); x.stroke();
    x.fillStyle = rgba(col, 1 - u * .5); x.beginPath(); x.arc(f.X(p.x0 + (p.x1 - p.x0) * e), f.Y(p.y0 + (p.y1 - p.y0) * e), 2.6, 0, 7); x.fill();
    if (u > .8) hit[p.gw] = Math.max(hit[p.gw] || 0, 1);
  }
  for (const r of S.run.map.rsus) {
    const X = f.X(r.x), Y = f.Y(r.y), ph = (now / 1600) % 1;
    x.strokeStyle = rgba(C.blue, .5 * (1 - ph)); x.lineWidth = 1.5; x.beginPath(); x.arc(X, Y, 12 + ph * 22, 0, 7); x.stroke();
    x.fillStyle = C.blue; x.beginPath(); x.roundRect(X - 11, Y - 11, 22, 22, 6); x.fill();
    x.strokeStyle = "#fff"; x.lineWidth = 1.7; x.beginPath(); x.moveTo(X, Y + 6); x.lineTo(X, Y - 2); x.stroke();
    x.beginPath(); x.arc(X, Y - 2, 5.2, Math.PI * 1.15, Math.PI * 1.85); x.stroke(); x.beginPath(); x.arc(X, Y - 2, 2.4, Math.PI * 1.2, Math.PI * 1.8); x.stroke();
    x.font = "600 12px Inter,system-ui"; x.textAlign = "center"; x.textBaseline = "top";
    const label = r.id; x.lineWidth = 4; x.strokeStyle = C.mapbg; x.strokeText(label, X, Y + 15); x.fillStyle = C.text; x.fillText(label, X, Y + 15); x.textBaseline = "alphabetic";
  }
  S.bursts = S.bursts.filter(b => now - b.b < 1400);
  const live = [];
  for (const k of S.cars.values()) {
    const age = S.t - k.last; if (!k.pts.length || age > 6) continue;
    const pos = carPos(k, S.t); if (!pos) continue;
    const a = age > 3 ? 1 - (age - 3) / 3 : 1, X = f.X(pos[0]), Y = f.Y(pos[1]), att = G.truth && k.lies > 0;
    live.push({k, X, Y});
    const col = att ? C.red : k.flag != null ? C.amber : C.blue;
    // trail
    const tr = k.pts.filter(p => p[0] <= S.t - 1 && p[0] > S.t - 9);
    for (let i = 1; i < tr.length; i++) { x.strokeStyle = rgba(col, a * .45 * i / tr.length); x.lineWidth = 2.2; x.beginPath(); x.moveTo(f.X(tr[i - 1][1]), f.Y(tr[i - 1][2])); x.lineTo(f.X(tr[i][1]), f.Y(tr[i][2])); x.stroke(); }
    if (tr.length) { x.strokeStyle = rgba(col, a * .45); x.beginPath(); x.moveTo(f.X(tr[tr.length - 1][1]), f.Y(tr[tr.length - 1][2])); x.lineTo(X, Y); x.stroke(); }
    x.globalAlpha = a;
    if (k.flag != null) { x.strokeStyle = C.amber; x.lineWidth = 2.5; x.beginPath(); x.arc(X, Y, 10, 0, 7); x.stroke(); }
    x.fillStyle = col; x.strokeStyle = C.mapbg; x.lineWidth = 2;
    x.beginPath(); x.arc(X, Y, 5.5, 0, 7); x.fill(); x.stroke();
    if (k.flag != null || att || G.selCar === k.id) {
      const info = S.run.entry.cars && S.run.entry.cars[k.id];
      const t = att ? `${k.id} · ${ATTACK[info && info.attack] || "attacker"}` : k.id;
      x.font = "600 12px Inter,system-ui"; x.textAlign = "left"; x.lineWidth = 4; x.strokeStyle = C.mapbg; x.strokeText(t, X + 13, Y - 11);
      x.fillStyle = att ? C.red : k.flag != null ? C.amber : C.text; x.fillText(t, X + 13, Y - 11);
    }
    if (G.selCar === k.id) { const ph = (now / 900) % 1; x.strokeStyle = rgba(C.text, 1 - ph); x.lineWidth = 2; x.beginPath(); x.arc(X, Y, 12 + ph * 12, 0, 7); x.stroke(); }
    x.globalAlpha = 1;
  }
  for (const b of S.bursts) {
    const k = S.cars.get(b.car), p = k && carPos(k, S.t); if (!p) continue;
    const u = (now - b.b) / 1400;
    for (const off of [0, .25]) { const v = clamp(u - off, 0, 1); if (!v) continue; x.strokeStyle = rgba(C.amber, 1 - v); x.lineWidth = 3; x.beginPath(); x.arc(f.X(p[0]), f.Y(p[1]), 10 + (1 - (1 - v) ** 3) * 60, 0, 7); x.stroke(); }
  }
  G.liveCars = live;
}
{ const f = $("mapBox"); let drag = null, moved = false;
  const zoomBy = (k, mx = 0, my = 0) => { const z = clamp(V.zoom * k, .8, 8), r = z / V.zoom; V.px = mx - (mx - V.px) * r; V.py = my - (my - V.py) * r; V.zoom = z; };
  f.addEventListener("wheel", e => { e.preventDefault(); const r = f.getBoundingClientRect(); zoomBy(e.deltaY < 0 ? 1.15 : 1 / 1.15, e.clientX - r.left - r.width / 2, e.clientY - r.top - r.height / 2); }, {passive: false});
  f.addEventListener("pointerdown", e => { drag = [e.clientX, e.clientY, V.px, V.py]; moved = false; f.setPointerCapture(e.pointerId); f.style.cursor = "grabbing"; });
  f.addEventListener("pointermove", e => { if (!drag) return; const dx = e.clientX - drag[0], dy = e.clientY - drag[1]; if (Math.abs(dx) + Math.abs(dy) > 3) moved = true; V.px = drag[2] + dx; V.py = drag[3] + dy; });
  f.addEventListener("pointerup", e => { f.style.cursor = ""; const was = drag; drag = null; if (moved || !was) return;
    const r = f.getBoundingClientRect(), px = e.clientX - r.left, py = e.clientY - r.top;
    let best = null, bd = 18; for (const c of G.liveCars || []) { const d = Math.hypot(c.X - px, c.Y - py); if (d < bd) { bd = d; best = c.k.id; } }
    G.selCar = best; panels(true); });
  $("zIn").addEventListener("click", () => zoomBy(1.3)); $("zOut").addEventListener("click", () => zoomBy(1 / 1.3));
  $("zFit").addEventListener("click", () => { V.zoom = 1; V.px = V.py = 0; }); }
function panelsNetwork() {
  const run = S.run, m = run.map;
  $("mapName").textContent = m ? m.name.replace(/\s*\(.*\)/, "") : "Map";
  setHtml($("mapLegend"), `<span><i style="background:var(--blue)"></i>${G.truth ? "Honest car" : "Car"}</span>${G.truth ? `<span><i style="background:var(--red)"></i>Attacker</span>` : ""}<span><i class="r" style="border-color:var(--amber)"></i>Flagged</span><span><i class="l" style="background:var(--blue)"></i>Reading</span>`);
  const gws = $("gws");
  if (!gws.children.length) gws.innerHTML = GWS.map(g => `<div class="gw"><b>${g}</b><span class="fig" data-g="${g}">0</span> held<br><small data-r="${g}"></small></div>`).join("");
  for (const g of GWS) { num(gws.querySelector(`[data-g="${g}"]`), S.gw[g].held || 0); gws.querySelector(`[data-r="${g}"]`).textContent = `${nf(S.gw[g].rd)} readings · ${S.gw[g].hs} handshakes`; }
  const cars = [...S.cars.values()].filter(k => k.n);
  $("carCount").textContent = `${cars.filter(k => S.t - k.last < 6).length} on the road · ${cars.length} seen`;
  cars.sort((a, b) => ((b.flag != null) - (a.flag != null)) || ((S.t - a.last < 6 ? 0 : 1) - (S.t - b.last < 6 ? 0 : 1)) || a.id.localeCompare(b.id, undefined, {numeric: true}));
  setHtml($("carList"), cars.map(k => {
    const on = S.t - k.last < 6, info = run.entry.cars && run.entry.cars[k.id], att = G.truth && k.lies > 0;
    const dot = att ? "att" : k.flag != null ? "fl" : on ? "" : "off";
    const tag = G.truth ? (k.lies ? `<span class="tag att">${esc(ATTACK[info && info.attack] || "attacker")}</span>` : "") : k.flag != null ? `<span class="tag fl">flagged</span>` : "";
    return `<button class="row${G.selCar === k.id ? " sel" : ""}" data-car="${esc(k.id)}"><span class="dot ${dot}"></span><span><b>${esc(k.id)}</b> ${tag}<br><small>${on ? `talking to ${esc(k.gw)}` : "left the area"}</small></span><span class="r tnum">${nf(k.n)} readings${k.q ? `<br>${nf(k.q)} kept out` : ""}</span></button>`;
  }).join(""));
  const k = G.selCar && S.cars.get(G.selCar);
  if (!k) { setHtml($("carDetail"), ""); return; }
  let pub = 0, fin = 0; for (const r of S.reads.values()) if (r.car === k.id) { if (r.st === "pub" || r.st === "fin") pub++; if (r.st === "fin") fin++; }
  const info = run.entry.cars && run.entry.cars[k.id];
  setHtml($("carDetail"), `<div class="detail"><div style="display:flex;justify-content:space-between;align-items:center"><b class="fig" style="font-size:18px">${esc(k.id)}</b><button class="link" data-close="1">Close</button></div>
    <div class="kv tnum"><span>Talking to</span><span>${esc(k.gw || "–")}</span><span>Readings accepted</span><span>${nf(k.n)}</span><span>Scored suspicious</span><span>${run.hasDet ? nf(k.sus) : "detector off"}</span>
    <span>Flagged</span><span>${k.flag != null ? `${k.flag.toFixed(1)} s by ${esc(k.flagGw)}` : "no"}</span><span>Kept out</span><span>${nf(k.q)}</span><span>In the DAG / final</span><span>${nf(pub)} / ${nf(fin)}</span>
    ${G.truth ? `<span>Ground truth</span><span>${k.lies ? `${esc(ATTACK[info && info.attack] || "attacker")}, ${nf(k.lies)} lies` : "honest"}</span>${k.lies && k.flag != null && k.firstLie != null ? `<span>Time to flag</span><span>${(k.flag - k.firstLie).toFixed(1)} s after its first lie</span>` : ""}` : ""}</div></div>`);
}
$("carList").addEventListener("click", e => { const b = e.target.closest("[data-car]"); if (b) { G.selCar = b.dataset.car; panels(true); } });
$("carDetail").addEventListener("click", e => { if (e.target.closest("[data-close]")) { G.selCar = null; panels(true); } });

/* ---------- detector ---------- */
function drawScatter() {
  const cv = $("scat"), [x, W, H] = fit(cv), run = S.run, T = run.T, L = 44, R = 14, Tp = 10, B = 24, lo = -10, hi = run.scMax || 6;
  x.clearRect(0, 0, W, H);
  const X = t => L + t / T * (W - L - R), Y = v => Tp + (hi - clamp(v, lo, hi)) / (hi - lo) * (H - Tp - B);
  x.font = "11px Inter,system-ui"; x.fillStyle = C.faint; x.textAlign = "right"; x.textBaseline = "middle";
  for (const v of [-8, -4, 0, 4, 8, 12].filter(v => v < hi)) { x.strokeStyle = rgba(C.border, 1); x.lineWidth = 1; x.beginPath(); x.moveTo(L, Y(v)); x.lineTo(W - R, Y(v)); x.stroke(); x.fillText(v, L - 8, Y(v)); }
  x.textAlign = "center"; for (let s = 0; s <= T; s += 30) x.fillText(`${s} s`, X(s), H - 9);
  if (!run.hasDet) { x.fillStyle = C.muted; x.font = "14px Inter,system-ui"; x.fillText("No detector in this run", W / 2, H / 2); return; }
  const al = run.meta.detector.alarm_level;
  x.fillStyle = rgba(C.amber, .06); x.fillRect(L, Tp, W - L - R, Y(al) - Tp);
  x.strokeStyle = C.amber; x.setLineDash([5, 4]); x.lineWidth = 1.3; x.beginPath(); x.moveTo(L, Y(al)); x.lineTo(W - R, Y(al)); x.stroke(); x.setLineDash([]);
  x.fillStyle = C.amber; x.textAlign = "left"; x.font = "600 11px Inter,system-ui"; x.fillText(`alarm level ${al.toFixed(2)}`, L + 6, Y(al) - 9);
  const now = performance.now();
  for (const p of S.scores) {
    const age = p[4] ? (now - p[4]) / 700 : 1, u = clamp(age, 0, 1), r = 2.2 + (1 - u) * 4;
    x.fillStyle = rgba(p[2] ? C.amber : C.blue, .35 + .5 * u); x.beginPath(); x.arc(X(p[0]), Y(p[1]), r, 0, 7); x.fill();
    if (G.truth && p[3]) { x.strokeStyle = rgba(C.red, .8); x.lineWidth = 1; x.beginPath(); x.arc(X(p[0]), Y(p[1]), r + 1.6, 0, 7); x.stroke(); }
  }
  const px = X(S.t); x.fillStyle = rgba(C.surface, .6); x.fillRect(px, Tp, W - R - px, H - Tp - B);
  x.strokeStyle = rgba(C.text, .5); x.lineWidth = 1; x.beginPath(); x.moveTo(px, Tp); x.lineTo(px, H - B); x.stroke();
}
function panelsDetector() {
  const c = S.c, run = S.run;
  num($("d0"), c.scored); $("d0d").textContent = run.hasDet ? `of ${nf(c.acc)} accepted readings` : "detector off";
  num($("d1"), c.sus); $("d1d").textContent = c.scored ? `${(c.sus / c.scored * 100).toFixed(1)}% of scored readings` : "";
  num($("d2"), c.flagged); $("d2d").textContent = G.truth ? `${c.flaggedAtt} attackers · ${c.flagged - c.flaggedAtt} honest (false alarms)` : "by the 4-of-6 rule";
  num($("d3"), S.qset.size); $("d3d").textContent = "never reach the ledger";
  $("scLegT").hidden = !G.truth; $("thTruth").textContent = G.truth ? "Ground truth" : "Status";
  if (run.hasDet) $("flRule").textContent = `A car is flagged when ${run.meta.detector.car_rule} readings are suspicious`;
  setHtml($("flTable"), !run.hasDet ? `<tr><td colspan="5" class="empty">No detector in this run: the base paper checks identity and integrity only.</td></tr>` :
    !S.flags.length ? `<tr><td colspan="5" class="empty">No car flagged yet.</td></tr>` :
    S.flags.map(f => { const k = S.cars.get(f.car), info = run.entry.cars && run.entry.cars[f.car];
      const st = G.truth ? (k.lies ? `<span class="tag att">${esc(ATTACK[info && info.attack] || "attacker")}</span>${k.firstLie != null ? ` <span class="muted">${(f.t - k.firstLie).toFixed(1)} s after first lie</span>` : ""}` : `<span class="tag hon">honest · false alarm</span>`) : `<span class="tag fl">flagged</span>`;
      return `<tr data-car="${esc(f.car)}"><td><b>${esc(f.car)}</b></td><td>${esc(f.gw)}</td><td class="num">${f.t.toFixed(1)} s</td><td class="num">${nf(k.q)}</td><td>${st}</td></tr>`; }).join(""));
  const k = G.ruleCar && S.cars.get(G.ruleCar);
  if (!k || !k.flagWin) { $("ruleTitle").textContent = "Why a car gets flagged"; setHtml($("rule"), Array.from({length: 6}, (_, i) => `<div><b>–</b>reading ${i + 1}</div>`).join("")); return; }
  $("ruleTitle").textContent = `Why ${k.id} was flagged at ${k.flag.toFixed(1)} s`;
  const win = [...Array(Math.max(0, 6 - k.flagWin.length)).fill(null), ...k.flagWin];
  setHtml($("rule"), win.map(s => s ? `<div class="${s[2] ? "s" : ""}"><b>${s[1].toFixed(2)}</b>${s[2] ? "suspicious" : "normal"}</div>` : `<div><b>–</b>no reading</div>`).join(""));
}
$("flTable").addEventListener("click", e => { const r = e.target.closest("[data-car]"); if (r) { G.ruleCar = r.dataset.car; panels(true); } });

/* ---------- DAG ---------- */
function dagLayout(W, H) {
  const l = 92, r = 18, t = 8, b = 26, lh = (H - t - b) / 3, win = G.dagWin, t0 = S.t - win;
  return {l, r, t, b, lh, t0, X: tt => l + (tt - t0) / (win + 1.5) * (W - l - r),
    Y: tx => { const i = Math.max(0, GWS.indexOf(tx.gw)), n = parseInt(tx.id.slice(-5), 10) || 0, h = (n * .6180339887) % 1; return t + i * lh + lh * (.14 + .72 * h); }};
}
function drawDag() {
  const cv = $("dag"), [x, W, H] = fit(cv), L = dagLayout(W, H), now = performance.now(), ft = S.ft || 10, sc = clamp(60 / G.dagWin, .7, 1.4);
  x.clearRect(0, 0, W, H);
  GWS.forEach((g, i) => { x.fillStyle = i % 2 ? "transparent" : rgba(C.surface2, .7); x.fillRect(L.l - 8, L.t + i * L.lh, W - L.l - L.r + 8, L.lh);
    x.fillStyle = C.text; x.font = "600 12px Inter,system-ui"; x.textAlign = "left"; x.textBaseline = "middle"; x.fillText(g, 10, L.t + (i + .5) * L.lh - 7);
    x.fillStyle = C.faint; x.font = "11px Inter,system-ui"; x.fillText("created here", 10, L.t + (i + .5) * L.lh + 9); });
  x.textAlign = "center"; x.fillStyle = C.faint; x.font = "11px Inter,system-ui";
  const step = G.dagWin > 60 ? 20 : G.dagWin > 30 ? 10 : 5;
  for (let s = Math.ceil(Math.max(0, L.t0) / step) * step; s <= S.t; s += step) x.fillText(`${s} s`, L.X(s), H - 10);
  const vis = []; for (let i = S.order.length - 1; i >= 0; i--) { const tx = S.order[i]; if (tx.t < L.t0 - 40) break; vis.push(tx); }
  for (const tx of vis) {
    if (tx.t < L.t0) continue;
    const X = L.X(tx.t), Y = L.Y(tx), age = tx.b ? clamp((now - tx.b) / 500, 0, 1) : 1;
    for (const p of tx.par) {
      const a = S.txs.get(p); let px, py;
      if (a) { px = L.X(Math.max(a.t, L.t0 - .5)); py = L.Y(a); } else { px = L.l - 8; py = Y; }
      const ex = X + (px - X) * age, ey = Y + (py - Y) * age;
      x.strokeStyle = rgba(tx.bad && G.truth ? C.red : C.muted, tx.fin != null ? .16 : .38); x.lineWidth = 1; x.beginPath(); x.moveTo(X, Y); x.lineTo(ex, ey); x.stroke();
    }
  }
  G.dagHits = [];
  for (const tx of vis) {
    if (tx.t < L.t0) continue;
    const X = L.X(tx.t), Y = L.Y(tx), r = (4 + Math.min(3.2, Math.sqrt(tx.n) * .9)) * sc, grow = tx.b ? backOut(clamp((now - tx.b) / 450, 0, 1)) : 1, R = Math.max(.1, r * grow);
    G.dagHits.push({id: tx.id, X, Y, r: r + 5});
    const lie = tx.bad && G.truth;
    if (tx.fin != null) {
      const fu = tx.fb ? clamp((now - tx.fb) / 900, 0, 1) : 1;
      x.fillStyle = lie || (tx.bad && !G.truth && false) ? C.red : rgba(C.green, .55 + .45 * (1 - fu)); x.beginPath(); x.arc(X, Y, R, 0, 7); x.fill();
      if (fu < 1) { x.strokeStyle = rgba(lie ? C.red : C.green, 1 - fu); x.lineWidth = 2; x.beginPath(); x.arc(X, Y, R + 2 + (1 - (1 - fu) ** 2) * 18, 0, 7); x.stroke(); }
    } else {
      x.fillStyle = C.surface; x.strokeStyle = lie ? C.red : rgba(C.muted, .7); x.lineWidth = 1.5; x.beginPath(); x.arc(X, Y, R, 0, 7); x.fill(); x.stroke();
      const u = Math.min(1, tx.w / ft); if (u > 0) { x.strokeStyle = C.blue; x.lineWidth = 2.8; x.beginPath(); x.arc(X, Y, R + 2, -Math.PI / 2, -Math.PI / 2 + u * Math.PI * 2); x.stroke(); }
      if (lie) { x.fillStyle = C.red; x.beginPath(); x.arc(X, Y, R * .45, 0, 7); x.fill(); }
    }
    if (G.selTx === tx.id) { x.strokeStyle = C.text; x.lineWidth = 1.5; x.setLineDash([3, 3]); x.beginPath(); x.arc(X, Y, R + 7, 0, 7); x.stroke(); x.setLineDash([]); }
  }
  const nx = L.X(S.t); x.strokeStyle = rgba(C.text, .35); x.setLineDash([4, 4]); x.beginPath(); x.moveTo(nx, L.t); x.lineTo(nx, H - L.b); x.stroke(); x.setLineDash([]);
  x.fillStyle = C.muted; x.font = "600 11px Inter,system-ui"; x.textAlign = "right"; x.fillText("now", nx - 4, L.t + 8);
}
$("dag").addEventListener("click", e => {
  const r = $("dag").getBoundingClientRect(), px = e.clientX - r.left, py = e.clientY - r.top;
  let best = null, bd = 1e9; for (const h of G.dagHits || []) { const d = Math.hypot(h.X - px, h.Y - py); if (d < h.r && d < bd) { bd = d; best = h.id; } }
  G.selTx = best; panels(true);
});
$("dagWin").addEventListener("click", e => { const b = e.target.closest("button"); if (!b) return; G.dagWin = +b.dataset.w; for (const o of $("dagWin").children) o.setAttribute("aria-pressed", o === b); });
function drawHist() {
  const [x, W, H] = fit($("hist")), bins = 18, bw = 5, B = 20; x.clearRect(0, 0, W, H);
  const cnt = new Array(bins).fill(0); for (const l of S.lats) cnt[Math.min(bins - 1, Math.floor(l / bw))]++;
  const mx = Math.max(4, ...cnt), cw = W / bins;
  if (G.hist.length !== bins || G.jump) G.hist = cnt.slice();
  x.font = "11px Inter,system-ui"; x.fillStyle = C.faint; x.textAlign = "center";
  for (let i = 0; i < bins; i++) {
    G.hist[i] += (cnt[i] - G.hist[i]) * .2;
    const h = G.hist[i] / mx * (H - B - 6);
    x.fillStyle = rgba(C.green, .75); x.beginPath(); x.roundRect(i * cw + 2, H - B - h, cw - 4, h, [4, 4, 0, 0]); x.fill();
    if (i % 3 === 0) { x.fillStyle = C.faint; x.fillText(i === bins - 1 ? `${i * bw}+ s` : `${i * bw} s`, i * cw + cw / 2, H - 5); }
  }
  const md = S.lats.length ? S.lats[Math.floor((S.lats.length - 1) / 2)] : null;
  if (md != null) { const mxp = Math.min(md / bw, bins) * cw; x.strokeStyle = C.text; x.setLineDash([3, 3]); x.beginPath(); x.moveTo(mxp, 4); x.lineTo(mxp, H - B); x.stroke(); x.setLineDash([]);
    x.fillStyle = C.text; x.font = "600 11px Inter,system-ui"; x.textAlign = "left"; x.fillText(`median ${md.toFixed(1)} s`, mxp + 5, 12); }
}
function panelsLedger() {
  const ft = S.ft || 10, now = performance.now();
  const rows = S.order.slice(-10).reverse();
  setHtml($("txTable"), rows.length ? rows.map(tx => {
    const signed = GWS.filter(g => tx.sig[g] != null).length, fin = tx.fin != null, u = fin ? 1 : Math.min(1, tx.w / ft);
    return `<tr data-tx="${esc(tx.id)}"><td><b>${esc(tx.id)}</b></td><td>${esc(tx.gw)}</td><td class="num">${nf(tx.n)}${G.truth && tx.bad ? ` <span class="tag att">${tx.bad} lie${tx.bad > 1 ? "s" : ""}</span>` : ""}</td>
    <td><div style="display:flex;align-items:center;gap:8px"><div class="bar"><i style="width:${(u * 100).toFixed(0)}%;${fin ? "background:var(--green)" : ""}"></i></div><span class="muted">${fin ? "done" : `${tx.w}/${ft}`}</span></div></td>
    <td><span class="pips">${GWS.map(g => `<i class="${tx.sig[g] != null ? "on" : ""}"></i>`).join("")}</span></td>
    <td>${fin ? `<span class="tag ok">final</span>` : signed ? `<span class="tag fl">signing</span>` : `<span class="tag wait">pending</span>`}</td><td class="num">${fin ? `${tx.lat.toFixed(1)} s` : "–"}</td></tr>`; }).join("")
    : `<tr><td colspan="7" class="empty">No transactions yet: the first ones are published after the 10 s hold.</td></tr>`);
  const md = S.lats.length ? S.lats[Math.floor((S.lats.length - 1) / 2)] : null;
  $("finMed").textContent = `${nf(S.c.finTx)} transactions final${md != null ? ` · median ${md.toFixed(1)} s` : ""}`;
  const reps = $("reps");
  if (!reps.children.length) reps.innerHTML = GWS.map(g => `<div class="gw"><b>${g} copy</b><span class="fig" data-h="${g}">0</span> transactions<br><small data-s="${g}"></small></div>`).join("");
  for (const g of GWS) { let h = 0, s = 0, f = 0; for (const tx of S.order) { if (tx.gsp[g] != null) h++; if (tx.sig[g] != null) s++; if (tx.fap[g] != null) f++; }
    num(reps.querySelector(`[data-h="${g}"]`), h); reps.querySelector(`[data-s="${g}"]`).textContent = `${nf(s)} signed · ${nf(f)} certificates`; }
  const tx = G.selTx && S.txs.get(G.selTx);
  if (!tx) { setHtml($("txDetail"), `<p class="muted" style="margin:0;font-size:12.5px">Click a transaction in the DAG or the table to follow it through the three copies.</p>`); return; }
  const tt = v => v == null ? "–" : `${v.toFixed(1)} s`;
  setHtml($("txDetail"), `<div class="detail"><div style="display:flex;justify-content:space-between;align-items:center"><b class="fig" style="font-size:17px">${esc(tx.id)}</b><button class="link" data-close="1">Close</button></div>
    <div class="kv tnum"><span>Created by</span><span>${esc(tx.gw)} at ${tt(tx.t)}</span><span>Readings sealed</span><span>${nf(tx.n)}${G.truth && tx.bad ? `, ${tx.bad} lies` : ""}</span>
    <span>Approves</span><span>${tx.par.map(esc).join(", ")}</span><span>Approvals</span><span>${tx.w} (FT now ${ft})</span>
    ${GWS.map(g => `<span>${g}</span><span>copy ${tt(tx.gsp[g])} · signed ${tt(tx.sig[g])}</span>`).join("")}
    <span>Final</span><span>${tx.fin != null ? `${tt(tx.fin)}, ${tx.lat.toFixed(1)} s after creation (FT ${tx.ftAt})` : "not yet"}</span></div></div>`);
}
$("txTable").addEventListener("click", e => { const r = e.target.closest("[data-tx]"); if (r) { G.selTx = r.dataset.tx; panels(true); } });
$("txDetail").addEventListener("click", e => { if (e.target.closest("[data-close]")) { G.selTx = null; panels(true); } });

/* ---------- RL agent ---------- */
const ACT = [2, 3, 4, 5, 7, 10, 13];
function drawDial() {
  const cv = $("dial"), [x, W, H] = fit(cv), cx = W / 2, cy = Math.round(H * .6), R = Math.min(W / 2 - 40, cy - 26);
  x.clearRect(0, 0, W, H);
  const ang = v => Math.PI + clamp(v, 0, 14) / 14 * Math.PI, target = ang(S.ft ?? 10), d = G.dial;
  if (d.a == null) { d.a = target; d.v = 0; }
  d.v += (target - d.a) * .09; d.v *= .8; d.a += d.v;
  x.lineCap = "round";
  x.strokeStyle = C.surface2; x.lineWidth = 16; x.beginPath(); x.arc(cx, cy, R, Math.PI, 2 * Math.PI); x.stroke();
  const g = x.createLinearGradient(cx - R, 0, cx + R, 0); g.addColorStop(0, rgba(C.blue, .35)); g.addColorStop(1, C.blue);
  x.strokeStyle = S.run.hasRl ? g : C.faint; x.beginPath(); x.arc(cx, cy, R, Math.PI, Math.max(Math.PI + .01, d.a)); x.stroke();
  x.font = "600 12px Inter,system-ui"; x.textAlign = "center"; x.textBaseline = "middle";
  for (const v of ACT) { const a = ang(v), on = v === S.ft;
    x.strokeStyle = on ? C.text : C.faint; x.lineWidth = on ? 3 : 2; x.beginPath(); x.moveTo(cx + Math.cos(a) * (R - 14), cy + Math.sin(a) * (R - 14)); x.lineTo(cx + Math.cos(a) * (R - 24), cy + Math.sin(a) * (R - 24)); x.stroke();
    x.fillStyle = on ? C.text : C.muted; x.fillText(v, cx + Math.cos(a) * (R + 20), cy + Math.sin(a) * (R + 20)); }
  x.strokeStyle = C.text; x.lineWidth = 3; x.beginPath(); x.moveTo(cx, cy); x.lineTo(cx + Math.cos(d.a) * (R - 30), cy + Math.sin(d.a) * (R - 30)); x.stroke();
  x.fillStyle = C.text; x.beginPath(); x.arc(cx, cy, 7, 0, 7); x.fill();
  x.fillStyle = S.run.hasRl ? C.blue : C.muted; x.font = "700 44px 'Space Grotesk',system-ui"; x.fillText(S.ft ?? "–", cx, cy + 42);
  x.fillStyle = C.muted; x.font = "500 12px Inter,system-ui";
  const fe = S.ftEv; x.fillText(S.run.hasRl ? (fe ? `approvals needed · set at ${fe.t.toFixed(0)} s${fe.was !== fe.ft ? `, was ${fe.was}` : ""}` : "approvals needed") : "fixed by the network-size table", cx, cy + 76);
}
function meter(track, scale, val, max, ticks, col, fmt) {
  const tr = $(track);
  if (!tr.children.length) { tr.innerHTML = `<div class="fill"></div>` + ticks.map(t => `<span class="tick" style="left:${t / max * 100}%"></span>`).join("");
    $(scale).innerHTML = [0, ...ticks].map(t => `<span style="left:${t / max * 100}%">${fmt(t)}</span>`).join("") + `<span style="left:100%;transform:translateX(-100%)">${fmt(max)}</span>`; }
  const f = tr.firstElementChild; f.style.width = `${clamp(val / max, 0, 1) * 100}%`; f.style.background = col;
}
function drawAgChart() {
  const [x, W, H] = fit($("agChart")), run = S.run;
  timeChart(x, W, H, run, {l: 30, r: 10, t: 10, b: 22, labels: true});
  if (run.hasRl) { const X = t => 30 + t / run.T * (W - 40); x.fillStyle = C.blue; for (const d of S.decisions) { x.beginPath(); x.arc(X(d.t), 10 + (1 - d.ft / 14) * (H - 32) * .64, 2.6, 0, 7); x.fill(); } }
}
function panelsAgent() {
  const run = S.run, m = run.meta, tbl = (m.rl_table && m.rl_table.policy) || {}, fe = S.ftEv, s = Math.floor(S.t);
  $("agName").textContent = run.hasRl ? "Agent v3 · tabular Q-learning" : "Agent off in this run";
  const alarm = run.alarm[Math.min(s, run.T)] || 0, backlog = Math.max(0, S.c.pubTx - S.c.finTx);
  $("mA").textContent = `${(alarm * 100).toFixed(1)}%`; $("mB").textContent = `${backlog}`;
  meter("trA", "scA", alarm, .4, [.03, .08, .15], C.amber, v => `${Math.round(v * 100)}%`);
  meter("trB", "scB", backlog, 200, [40, 100], C.blue, v => `${v}`);
  const ab = ["< 3%", "3–8%", "8–15%", "> 15%"], bb = ["< 40", "40–100", "> 100"], cur = run.hasRl && fe ? `${fe.state[0]},${fe.state[1]}` : null;
  const heat = $("heat"); heat.className = "heat" + (run.hasRl ? "" : " off");
  if (!heat.children.length || heat._rl !== run.hasRl) {
    heat._rl = run.hasRl;
    heat.innerHTML = `<span class="h" style="font-size:11px">flagged ↓<br>backlog →</span>` + bb.map(b => `<span class="h">${b}</span>`).join("") +
      ab.map((a, i) => `<span class="h r">${a}</span>` + bb.map((_, j) => { const v = run.hasRl ? tbl[`${i},${j}`] : m.FT || 10, k = (v - 2) / 11;
        return `<div class="c" data-c="${i},${j}" style="background:${rgba(C.blue, .1 + k * .75)};color:${k > .45 ? "#fff" : "var(--text)"}">${esc(v)}<small>FT</small></div>`; }).join("")).join("");
  }
  for (const el of heat.querySelectorAll(".c")) el.classList.toggle("on", el.dataset.c === cur);
  $("agNote").textContent = run.hasRl ? (fe ? `Last decision at ${fe.t.toFixed(0)} s: ${(fe.alarm * 100).toFixed(1)}% of ${fe.active} cars flagged and ${fe.backlog} transactions not final, so FT ${fe.ft}.` : "The first decision comes 10 s after the first transaction.")
    : "This run uses the base paper’s fixed FT from the network size (43 nodes → FT 10). The agent’s table is shown for reference.";
  const now = performance.now();
  setHtml($("decTable"), run.hasRl ? (S.decisions.length ? S.decisions.map(d => `<tr class="${d.b && now - d.b < 900 ? "new" : ""}"><td>${d.t.toFixed(0)} s</td><td class="num">${(d.alarm * 100).toFixed(1)}% <span class="muted">of ${d.active}</span></td><td class="num">${d.backlog}</td><td class="num"><b style="color:${d.ft !== d.was ? "var(--blue)" : "inherit"}">${d.ft !== d.was ? `${d.was} → ` : ""}${d.ft}</b></td></tr>`).join("")
    : `<tr><td colspan="4" class="empty">No decision yet.</td></tr>`) : `<tr><td colspan="4" class="empty">The agent is off in this run.</td></tr>`);
}

/* ---------- time chart (transport and agent) ---------- */
function timeChart(x, W, H, run, o) {
  const T = run.T, iw = W - o.l - o.r, ih = H - o.t - o.b, X = t => o.l + t / T * iw;
  const ftH = ih * .64, ftY = v => o.t + ftH - v / 14 * ftH, aTop = o.t + ftH + 4, aH = ih - ftH - 4;
  x.clearRect(0, 0, W, H);
  x.font = "11px Inter,system-ui"; x.textBaseline = "middle";
  if (o.labels) for (const v of [2, 5, 10, 13]) { x.strokeStyle = rgba(C.border, 1); x.lineWidth = 1; x.beginPath(); x.moveTo(o.l, ftY(v)); x.lineTo(W - o.r, ftY(v)); x.stroke(); x.fillStyle = C.faint; x.textAlign = "right"; x.fillText(v, o.l - 6, ftY(v)); }
  const g = x.createLinearGradient(0, aTop, 0, aTop + aH); g.addColorStop(0, rgba(C.amber, .55)); g.addColorStop(1, rgba(C.amber, .08));
  x.fillStyle = g; x.beginPath(); x.moveTo(X(0), aTop + aH); run.alarm.forEach((a, s) => x.lineTo(X(s), aTop + aH - Math.min(a / .35, 1) * aH)); x.lineTo(X(T), aTop + aH); x.closePath(); x.fill();
  x.strokeStyle = C.blue; x.lineWidth = 2; x.lineJoin = "round"; x.beginPath(); let st = false, prev = null;
  run.ft.forEach((v, s) => { if (v == null) return; if (!st) { x.moveTo(X(s), ftY(v)); st = true; } else { if (v !== prev) x.lineTo(X(s), ftY(prev)); x.lineTo(X(s), ftY(v)); } prev = v; });
  x.stroke();
  for (const f of run.flags) { x.fillStyle = G.truth && f.truth === "honest" ? C.blue : C.amber; x.beginPath(); x.arc(X(f.t), aTop + 2, 3, 0, 7); x.fill(); }
  for (const m of run.lieMarks) { x.fillStyle = C.red; x.fillRect(X(m.t) - 1, o.t + ftH - 7, 2, 7); }
  if (o.labels) { x.textAlign = "center"; x.fillStyle = C.faint; for (let s = 0; s <= T; s += 30) x.fillText(`${s} s`, X(s), H - 8); }
  const px = X(S.t);
  x.fillStyle = rgba(C.side, .55); x.fillRect(px, 0, W - o.r - px + 2, H - (o.labels ? o.b : 0));
  x.strokeStyle = C.text; x.lineWidth = 1.5; x.beginPath(); x.moveTo(px, 2); x.lineTo(px, H - (o.labels ? o.b : 2)); x.stroke();
  if (!o.labels) { x.fillStyle = C.text; x.beginPath(); x.arc(px, H / 2, 5, 0, 7); x.fill(); x.strokeStyle = C.side; x.lineWidth = 2; x.stroke(); }
  return X;
}
function drawScrub() { const [x, W, H] = fit($("scrub")); timeChart(x, W, H, S.run, {l: 4, r: 4, t: 4, b: 2, labels: false}); }
{ const box = $("scrubBox"), tip = $("tip"); let drag = false;
  const tAt = e => { const r = box.getBoundingClientRect(); return clamp((e.clientX - r.left - 4) / (r.width - 8), 0, 1) * S.run.T; };
  box.addEventListener("pointerdown", e => { drag = true; box.setPointerCapture(e.pointerId); seek(tAt(e)); G.follow = false; liveUi(); });
  box.addEventListener("pointermove", e => { if (!S) return; const t = tAt(e), ft = S.run.ft[Math.floor(t)];
    tip.hidden = false; tip.style.left = e.clientX + "px"; tip.style.top = box.getBoundingClientRect().top + "px"; tip.textContent = `${t.toFixed(0)} s · FT ${ft ?? "–"} · ${(S.run.alarm[Math.floor(t)] * 100).toFixed(0)}% flagged`;
    if (drag) seek(t); });
  box.addEventListener("pointerup", () => drag = false);
  box.addEventListener("pointerleave", () => tip.hidden = true); }

/* ---------- compare ---------- */
const CMP = [["base", "Base paper", "Without our work", "red"], ["ft10", "Detector, fixed FT", "Contribution 1", "amber"], ["full", "Full system", "Contributions 1 + 2", "blue"]];
async function showCompare() {
  const ids = CMP.filter(c => G.index.some(r => r.id === c[0]));
  if (ids.length < 2) { $("cmpLead").textContent = "The comparison needs the saved runs base, ft10 and full (console/tools/add_run.py)."; return; }
  const runs = []; for (const c of ids) runs.push(await loadRun(G.index.find(r => r.id === c[0])));
  G.cmp = runs.map((r, i) => ({run: r, def: ids[i]}));
  const end = r => ({lies: r.liesFin[r.T], med: r.med[r.T]}), e = runs.map(end), rest = e.slice(1).map(v => v.lies), lo = Math.min(...rest), hi = Math.max(...rest);
  $("cmpLead").textContent = `The base paper made ${nf(e[0].lies)} lies permanent. The detector cuts that to ${lo === hi ? nf(lo) : `${nf(lo)}–${nf(hi)}`}, and the RL agent makes transactions final in ${f1(e[e.length - 1].med)} s instead of ${f1(e[1].med)} s.`;
  $("cmpSrc").textContent = runs[0].entry.source || "";
  $("cmpCols").innerHTML = G.cmp.map(({run, def}, i) => `<section class="card cmpcol${i === G.cmp.length - 1 ? " best" : ""}" data-i="${i}"><header><h2>${esc(run.entry.label)}</h2><span class="badge" style="${def[3] === "red" ? "color:var(--red);background:color-mix(in srgb,var(--red) 14%,transparent)" : def[3] === "amber" ? "color:var(--amber);background:color-mix(in srgb,var(--amber) 14%,transparent)" : ""}">${esc(def[2])}</span></header>
    <p class="muted" style="margin:0;font-size:12.5px;min-height:36px">${esc(run.entry.note)}</p>
    <div class="big"><div><span class="v fig" style="color:var(--red)" data-k="lies">0</span><br><span class="l">lies made permanent</span></div><div><span class="v fig" style="color:var(--green)" data-k="hon">–</span><br><span class="l">honest readings final</span></div>
    <div><span class="v fig" data-k="med">–</span><br><span class="l">time to finality, median</span></div><div><span class="v fig" style="color:var(--blue)" data-k="ft">–</span><br><span class="l">FT in force</span></div></div></section>`).join("");
  $("cmpLeg").innerHTML = G.cmp.map(({def}) => `<span><i class="l" style="background:var(--${def[3]})"></i>${esc(def[1])}</span>`).join("");
}
function panelsCompare() {
  if (!G.cmp) return;
  const s = Math.floor(S.t);
  G.cmp.forEach(({run}, i) => { const col = $("cmpCols").children[i]; if (!col) return; const t = Math.min(s, run.T);
    num(col.querySelector('[data-k="lies"]'), run.liesFin[t]);
    num(col.querySelector('[data-k="hon"]'), run.honAcc[t] ? run.honFin[t] / run.honAcc[t] * 100 : null, v => v.toFixed(0) + "%");
    num(col.querySelector('[data-k="med"]'), run.med[t], v => v.toFixed(1) + " s");
    num(col.querySelector('[data-k="ft"]'), run.ft[t]); });
}
function drawCompare() {
  if (!G.cmp) return;
  const [x, W, H] = fit($("cmpChart")), L = 44, R = 16, Tp = 12, B = 24, T = Math.max(...G.cmp.map(c => c.run.T)), s = Math.floor(S.t);
  const mx = Math.max(10, ...G.cmp.map(c => c.run.liesFin[c.run.T])), X = t => L + t / T * (W - L - R), Y = v => Tp + (1 - v / mx) * (H - Tp - B);
  x.clearRect(0, 0, W, H); x.font = "11px Inter,system-ui"; x.fillStyle = C.faint; x.textBaseline = "middle";
  for (let i = 0; i <= 4; i++) { const v = mx * i / 4; x.strokeStyle = rgba(C.border, 1); x.beginPath(); x.moveTo(L, Y(v)); x.lineTo(W - R, Y(v)); x.stroke(); x.textAlign = "right"; x.fillText(Math.round(v), L - 8, Y(v)); }
  x.textAlign = "center"; for (let q = 0; q <= T; q += 30) x.fillText(`${q} s`, X(q), H - 9);
  for (const {run, def} of G.cmp) {
    const col = C[def[3]], arr = run.liesFin, e = Math.min(s, run.T);
    x.strokeStyle = col; x.lineWidth = 2.4; x.beginPath(); for (let q = 0; q <= e; q++) q ? x.lineTo(X(q), Y(arr[q])) : x.moveTo(X(q), Y(arr[q])); x.stroke();
    x.fillStyle = col; x.beginPath(); x.arc(X(e), Y(arr[e]), 4, 0, 7); x.fill();
    x.font = "600 12px Inter,system-ui"; x.textAlign = "left"; x.fillText(nf(arr[e]), X(e) + 8, Y(arr[e]) - (def[0] === "full" ? 10 : 0));
  }
  const px = X(Math.min(S.t, T)); x.strokeStyle = rgba(C.text, .3); x.setLineDash([3, 3]); x.beginPath(); x.moveTo(px, Tp); x.lineTo(px, H - B); x.stroke(); x.setLineDash([]);
}

/* ---------- routing, controls, loop ---------- */
function route() {
  const v = (location.hash || "#overview").slice(1);
  G.view = VIEWS[v] ? v : "overview";
  for (const k of Object.keys(VIEWS)) $(`v-${k}`).classList.toggle("on", k === G.view);
  for (const a of document.querySelectorAll(".nav a")) a.setAttribute("aria-current", a.dataset.v === G.view ? "page" : "false");
  $("pgTitle").textContent = VIEWS[G.view][0]; $("pgSub").textContent = VIEWS[G.view][1];
  $("content").scrollTop = 0;
  if (S) { if (G.view === "overview") rebuildParts(); if (G.view === "compare") showCompare(); mapDirty = true; G.dial.a = null; G.jump = true; panels(true); G.jump = false; }
}
window.addEventListener("hashchange", route);
document.addEventListener("click", e => { const b = e.target.closest("[data-go]"); if (b) location.hash = b.dataset.go; });
function setPlaying(p) { G.playing = p; $("playIcon").innerHTML = p ? '<path d="M3 2h4v12H3zM9 2h4v12H9z"/>' : '<path d="M4 2l10 6-10 6z"/>'; $("bPlay").setAttribute("aria-label", p ? "Pause" : "Play"); }
$("bPlay").addEventListener("click", () => { if (!S) return; if (!G.playing && S.t >= S.run.T && !S.run.live) seek(0); setPlaying(!G.playing); });
$("bRestart").addEventListener("click", () => { seek(0); G.follow = false; setPlaying(true); liveUi(); });
$("speeds").addEventListener("click", e => { const b = e.target.closest("button"); if (!b || b.disabled) return; G.speed = +b.dataset.s; for (const o of $("speeds").children) o.setAttribute("aria-pressed", o === b); });
$("truthT").addEventListener("change", e => { G.truth = e.target.checked; for (const el of ["heat", "gws", "reps"]) $(el).innerHTML = ""; panels(true); });
$("bLive").addEventListener("click", () => { G.follow = true; liveUi(); });
document.addEventListener("keydown", e => {
  if (e.target.closest("select,input")) return;
  const keys = Object.keys(VIEWS);
  if (e.key >= "1" && e.key <= "6") location.hash = keys[+e.key - 1];
  else if (e.key === " ") { e.preventDefault(); $("bPlay").click(); }
  else if (e.key === "ArrowRight") { seek(S.t + 10); G.follow = false; liveUi(); }
  else if (e.key === "ArrowLeft") { seek(S.t - 10); G.follow = false; liveUi(); }
  else if (e.key === "Home") $("bRestart").click();
});
function liveUi() {
  const lv = S && S.run.live;
  $("bLive").hidden = !lv || G.follow;
  for (const b of $("speeds").children) b.disabled = !!(lv && G.follow);
  const chip = $("srcChip");
  if (lv) { chip.className = "chip live"; chip.textContent = S.ended ? "Live run ended" : G.follow ? "Live" : "Live · looking back"; }
  else { chip.className = "chip"; chip.textContent = S ? (S.run.entry.api ? "Saved gateway run" : "Recorded run, replayed") : ""; }
  if (S) { const e = S.run.entry, m = S.run.meta; $("scSite").textContent = (m.detector && m.detector.site_name) || e.site || (S.run.map && S.run.map.name) || "–"; $("scRun").textContent = e.note || e.label; }
}
function panels(force) {
  if (!S) return;
  const c = $("clock"); c.textContent = `${S.t.toFixed(1)} s`; $("clockSub").textContent = `of ${Math.round(S.run.T)} s`;
  ({overview: panelsOverview, network: panelsNetwork, detector: panelsDetector, ledger: panelsLedger, agent: panelsAgent, compare: panelsCompare})[G.view]();
}
function drawFrame(force, dt = 0) {
  if (!S) return;
  drawScrub();
  if (G.view === "overview") drawFlow(dt);
  else if (G.view === "network") drawMap();
  else if (G.view === "detector") drawScatter();
  else if (G.view === "ledger") { drawDag(); drawHist(); }
  else if (G.view === "agent") { drawDial(); drawAgChart(); }
  else if (G.view === "compare") drawCompare();
  if (force) panels(true);
}
function frame(now) {
  const dt = Math.min(.1, (now - lastReal) / 1000); lastReal = now;
  if (S) {
    if (S.run.live && G.follow) { const tEnd = S.run.evs.length ? S.run.evs[S.run.evs.length - 1].t : 0; advance(tEnd, true); }
    else if (G.playing) {
      const end = S.run.live ? S.run.evs[S.run.evs.length - 1].t : S.run.T;
      advance(Math.min(end, S.t + dt * G.speed), true);
      if (!S.run.live && S.t >= S.run.T) setPlaying(false);
    }
    drawFrame(false, dt);
    if (now - lastPanel > 140) { lastPanel = now; panels(); }
    tickNums();
  }
  requestAnimationFrame(frame);
}
async function selectRun(id) {
  const entry = G.index.find(r => r.id === id); if (!entry) return;
  if (G.live) { clearInterval(G.live); G.live = null; }
  $("runSel").value = id;
  const run = await loadRun(entry, n => { $("lbar").style.width = Math.min(100, n / 9200) + "%"; $("lmsg").textContent = `${Math.round(n / 1024)} KB`; });
  run.live = entry.status === "live";
  const keep = S ? S.t : 95;
  S = fresh(run); V.zoom = 1; V.px = V.py = 0; mapDirty = true; G.selCar = G.selTx = G.ruleCar = null; G.lastBad = 0;
  for (const el of ["heat", "gws", "reps"]) $(el).innerHTML = ""; $("flowBox")._n = 0;
  if (run.live) { G.follow = true; advance(run.evs.length ? run.evs[run.evs.length - 1].t : 0, false); G.live = setInterval(() => poll(run), 700); }
  else advance(Math.min(keep, run.T), false);
  rebuildParts(); liveUi(); G.jump = true; G.dial.a = null; drawFrame(true); G.jump = false;
  const ld = $("loading"); ld.style.opacity = 0; setTimeout(() => ld.style.display = "none", 400);
}
async function poll(run) {
  try {
    const j = JSON.parse(await fetchText(run.entry.events + `&from=${run.next}`));
    if (!j.text) return;
    const add = parseEvents(j.text); run.next = j.next;
    for (const e of add) run.evs.push(e);
    const keepI = S.i, keepT = S.t; prepare(run); S.i = keepI; S.t = keepT;
    if (!run.map) run.map = await loadMap(run.entry.map || mapFor(run.meta));
    if (add.some(e => e.e === "end")) { run.live = false; clearInterval(G.live); G.live = null; }
    liveUi();
  } catch { /* the gateway may be between writes; try again on the next tick */ }
}
$("runSel").addEventListener("change", e => selectRun(e.target.value));
async function watchRuns() {
  try {
    const j = JSON.parse(await fetchText("api/runs"));
    for (const r of j.runs || []) {
      const known = G.index.find(x => x.id === r.id);
      if (known) { known.status = r.status; continue; }
      G.index.push({...r, api: true});
      const sel = $("runSel"), og = [...sel.querySelectorAll("optgroup")].find(g => g.label === r.group) || sel.appendChild(Object.assign(document.createElement("optgroup"), {label: r.group}));
      const o = document.createElement("option"); o.value = r.id; o.textContent = `${r.label} · ${r.id.replace("run-", "")}${r.status === "live" ? " · LIVE" : ""}`; og.prepend(o);
      if (r.status === "live" && !(S && S.run.live)) selectRun(r.id);
    }
  } catch { /* server gone: keep playing what is loaded */ }
}
async function boot() {
  readColours();
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { readColours(); for (const el of ["heat"]) $(el).innerHTML = ""; });
  new MutationObserver(() => { readColours(); $("heat").innerHTML = ""; }).observe(document.documentElement, {attributes: true, attributeFilter: ["data-theme"]});
  try { G.index = (JSON.parse(await fetchText("runs/index.json")).runs || []); } catch { G.index = []; }
  try { const j = JSON.parse(await fetchText("api/runs")); G.server = true; for (const r of j.runs || []) G.index.push({...r, api: true}); } catch { /* no server: saved runs only */ }
  if (!G.index.length) { $("lmsg").textContent = "No runs found: add one with console/tools/add_run.py, or start console/serve.py during a live run."; return; }
  const groups = {}; for (const r of G.index) (groups[r.group || "Runs"] ||= []).push(r);
  $("runSel").innerHTML = Object.entries(groups).map(([g, rs]) => `<optgroup label="${esc(g)}">${rs.map(r => `<option value="${esc(r.id)}">${esc(r.label)}${r.api ? ` · ${esc(r.id.replace("run-", ""))}${r.status === "live" ? " · LIVE" : ""}` : ""}</option>`).join("")}</optgroup>`).join("");
  route();
  const liveRun = G.index.find(r => r.status === "live");
  await selectRun(liveRun ? liveRun.id : (G.index.find(r => r.id === "full") || G.index[0]).id);
  setPlaying(true); route();
  if (G.server) setInterval(watchRuns, 4000);
  new ResizeObserver(() => { mapDirty = true; }).observe(document.body);
  requestAnimationFrame(frame);
}
window.__veyra = {G, get S() { return S; }};
boot().catch(err => { $("lmsg").textContent = `Could not start: ${err.message}`; });
}
