// The globe / flat map. Canvas + d3-geo, everything served from Fly (no tiles, no third-party map service).
// createGlobe(el, opts) -> { update(data), select(kind, id), setMode(m), destroy() }
//   data: { nodes:[{id, code, label, lat, lon, visits, country, name, first, last, planned_only}],
//           edges:[{a, b, count, km, years, planned_only}], countries:{FI:'visited'|'repeat'|'transit'|'home'}, schengen:[codes] }
//   opts.onSelect({kind:'airport'|'route'|'country', id, data}) ; opts.compact (overview) ; opts.mode 'globe'|'flat'
import { BASE, h, script } from './util.js';

let worldPromise = null;
async function loadWorld() {
  if (!worldPromise) {
    worldPromise = (async () => {
      await script('/static/vendor/d3-array.min.js');
      await script('/static/vendor/d3-geo.min.js');
      await script('/static/vendor/topojson-client.min.js');
      const topo = await fetch(BASE + '/static/vendor/world-50m.json', { credentials: 'same-origin' }).then((r) => r.json());
      const countries = window.topojson.feature(topo, topo.objects.countries).features;
      const borders = window.topojson.mesh(topo, topo.objects.countries, (a, b) => a !== b);
      return { countries, borders };
    })();
  }
  return worldPromise;
}

const C = {
  ocean: '#08101b', sphereEdge: 'rgba(255,255,255,.08)', grat: 'rgba(255,255,255,.035)',
  land: '#121c29', border: 'rgba(255,255,255,.07)', visited: '#22344b', repeat: '#2f4a6b', home: '#232d39',
  transit: '#1a2737', sch: 'rgba(74,143,240,.55)', route: '#c8792a', routeHi: '#f2b35a', planned: 'rgba(200,121,42,.55)',
  node: '#e8edf3', nodeRing: '#c8792a', sel: '#f2b35a', label: '#aab5c3',
};

export function createGlobe(el, opts = {}) {
  const wrap = h('div.globe-wrap');
  const canvas = h('canvas', { role: 'img', 'aria-label': 'Map of your travel: airports and routes' });
  const tip = h('div.globe-tip', { hidden: true });
  const hud = h('div.globe-hud', h('p.kicker', opts.title || 'Your world'), h('p.coord'));
  wrap.append(canvas, tip, hud);
  el.append(wrap);
  const ctx = canvas.getContext('2d');
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  let d3, world, proj, path, W = 0, H = 0, dpr = 1;
  let mode = opts.mode || 'globe';
  let rot = [-10, -38, 0];
  let scaleK = 1;
  let data = { nodes: [], edges: [], countries: {}, schengen: [] };
  let nodeById = new Map();
  let selected = null;        // {kind, id}
  let hover = null;
  let spinning = !!opts.spin && !reduce;
  let raf = 0, alive = true, lastT = 0, dirty = true, showSchengen = opts.schengen !== false;
  let pan = [0, 0];

  const ro = new ResizeObserver(() => { size(); dirty = true; });
  ro.observe(wrap);

  function size() {
    const r = wrap.getBoundingClientRect();
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    W = Math.max(200, r.width); H = Math.max(200, r.height);
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
    if (proj) fit();
  }

  function fit() {
    if (mode === 'globe') {
      proj = d3.geoOrthographic().clipAngle(90).precision(0.6);
      const r = Math.min(W, H) / 2 - (opts.compact ? 18 : 28);
      proj.scale(r * scaleK).translate([W / 2 + (opts.offsetX || 0), H / 2]).rotate(rot);
    } else {
      proj = d3.geoEqualEarth().precision(0.6);
      proj.fitExtent([[12, 12], [W - 12, H - 12]], { type: 'Sphere' });
      const s = proj.scale();
      proj.scale(s * scaleK).rotate([rot[0], 0, 0]);
      const t = proj.translate();
      proj.translate([t[0] + pan[0], t[1] + pan[1]]);
    }
    path = d3.geoPath(proj, ctx);
  }

  function arcLine(e) {
    const a = nodeById.get(e.a), b = nodeById.get(e.b);
    if (!a || !b) return null;
    return { type: 'LineString', coordinates: interpolate([a.lon, a.lat], [b.lon, b.lat]) };
  }
  function interpolate(p, q) {
    const f = d3.geoInterpolate(p, q), out = [];
    const n = Math.max(8, Math.ceil(d3.geoDistance(p, q) * 40));
    for (let i = 0; i <= n; i++) out.push(f(i / n));
    return out;
  }

  function visible(lon, lat) {
    if (mode !== 'globe') return true;
    const c = [-rot[0], -rot[1]];
    return d3.geoDistance([lon, lat], c) < Math.PI / 2 - 0.02;
  }

  function draw() {
    if (!proj) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    // Sphere
    ctx.beginPath(); path({ type: 'Sphere' });
    ctx.fillStyle = C.ocean; ctx.fill();
    ctx.lineWidth = 1; ctx.strokeStyle = C.sphereEdge; ctx.stroke();
    ctx.beginPath(); path(d3.geoGraticule10()); ctx.strokeStyle = C.grat; ctx.lineWidth = 0.7; ctx.stroke();
    // Countries
    const states = data.countries || {};
    for (const f of world.countries) {
      const code = f.properties.code;
      const st = states[code];
      ctx.beginPath(); path(f);
      ctx.fillStyle = st === 'repeat' ? C.repeat : st === 'visited' ? C.visited : st === 'home' ? C.home : st === 'transit' ? C.transit : C.land;
      ctx.fill();
      if (st === 'transit') { ctx.save(); ctx.clip(); hatch(); ctx.restore(); }
    }
    ctx.beginPath(); path(world.borders); ctx.strokeStyle = C.border; ctx.lineWidth = 0.6; ctx.stroke();
    if (showSchengen && data.schengen?.length) {
      const sch = new Set(data.schengen);
      ctx.beginPath();
      for (const f of world.countries) if (sch.has(f.properties.code)) path(f);
      ctx.strokeStyle = C.sch; ctx.lineWidth = 0.9; ctx.stroke();
    }
    if (selected?.kind === 'country') {
      const f = world.countries.find((x) => x.properties.code === selected.id);
      if (f) { ctx.beginPath(); path(f); ctx.strokeStyle = C.sel; ctx.lineWidth = 1.6; ctx.stroke(); }
    }
    // Routes
    const maxC = Math.max(1, ...data.edges.map((e) => e.count));
    const selNode = selected?.kind === 'airport' ? selected.id : null;
    for (const e of data.edges) {
      const g = e._g || (e._g = arcLine(e));
      if (!g) continue;
      const isSel = selected?.kind === 'route' && selected.id === e._key;
      const touches = selNode && (e.a === selNode || e.b === selNode);
      const isHover = hover?.kind === 'route' && hover.id === e._key;
      ctx.beginPath(); path(g);
      ctx.lineWidth = (isSel || isHover ? 2.6 : 1.1 + 1.6 * Math.sqrt(e.count / maxC)) * (opts.compact ? 0.9 : 1);
      ctx.strokeStyle = isSel || isHover || touches ? C.routeHi : e.planned_only ? C.planned : C.route;
      ctx.globalAlpha = selNode && !touches ? 0.28 : 0.92;
      if (e.planned_only) ctx.setLineDash([4, 4]);
      ctx.stroke(); ctx.setLineDash([]); ctx.globalAlpha = 1;
    }
    // Airports
    const maxV = Math.max(1, ...data.nodes.map((x) => x.visits));
    const labelled = [];
    for (const nd of data.nodes) {
      if (!visible(nd.lon, nd.lat)) continue;
      const p = proj([nd.lon, nd.lat]);
      if (!p) continue;
      nd._p = p;
      const r = (opts.compact ? 1.8 : 2.3) + 3.2 * Math.sqrt(nd.visits / maxV);
      nd._r = r;
      const isSel = selected?.kind === 'airport' && selected.id === nd.id;
      const isHover = hover?.kind === 'airport' && hover.id === nd.id;
      ctx.beginPath(); ctx.arc(p[0], p[1], r + 2, 0, Math.PI * 2);
      ctx.fillStyle = 'rgba(7,11,18,.9)'; ctx.fill();
      ctx.beginPath(); ctx.arc(p[0], p[1], r, 0, Math.PI * 2);
      ctx.fillStyle = nd.planned_only ? 'transparent' : (isSel || isHover ? C.sel : C.node);
      ctx.fill();
      ctx.lineWidth = 1.4; ctx.strokeStyle = isSel || isHover ? C.sel : C.nodeRing; ctx.stroke();
      if (isSel || isHover || (!opts.compact && nd.visits >= maxV * 0.34)) labelled.push(nd);
    }
    ctx.font = '600 11px ui-monospace, SF Mono, Menlo, monospace';
    ctx.textBaseline = 'middle';
    const boxes = [];
    for (const nd of labelled.sort((a, b) => b.visits - a.visits)) {
      const t = nd.code || nd.label, w = ctx.measureText(t).width;
      const x = nd._p[0] + nd._r + 5, y = nd._p[1];
      const box = [x - 2, y - 8, x + w + 2, y + 8];
      if (boxes.some((b) => !(box[2] < b[0] || box[0] > b[2] || box[3] < b[1] || box[1] > b[3]))) continue;
      boxes.push(box);
      ctx.fillStyle = 'rgba(7,11,18,.75)'; ctx.fillRect(box[0], box[1], box[2] - box[0], 16);
      ctx.fillStyle = C.label; ctx.fillText(t, x, y);
    }
    const c = mode === 'globe' ? [-rot[0], -rot[1]] : proj.invert([W / 2, H / 2]);
    if (c) hud.querySelector('.coord').textContent = `${fmtLat(c[1])} · ${fmtLon(c[0])}`;
  }

  function hatch() {
    ctx.strokeStyle = 'rgba(74,143,240,.18)'; ctx.lineWidth = 1;
    ctx.beginPath();
    for (let x = -H; x < W; x += 5) { ctx.moveTo(x, 0); ctx.lineTo(x + H, H); }
    ctx.stroke();
  }

  function frame(t) {
    if (!alive) return;
    const dt = lastT ? Math.min(64, t - lastT) : 16;
    lastT = t;
    if (spinning && mode === 'globe' && !drag) { rot[0] += dt * 0.004; proj.rotate(rot); dirty = true; }
    if (dirty) { draw(); dirty = false; }
    raf = requestAnimationFrame(frame);
  }

  // ------------------------------------------------------------ interaction
  let drag = null;
  const pointers = new Map();
  canvas.addEventListener('pointerdown', (e) => {
    canvas.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId, [e.offsetX, e.offsetY]);
    if (pointers.size === 1) drag = { x: e.offsetX, y: e.offsetY, rot: [...rot], pan: [...pan], moved: false };
    else if (pointers.size === 2) { const [a, b] = [...pointers.values()]; drag = { pinch: Math.hypot(a[0] - b[0], a[1] - b[1]), k: scaleK, moved: true }; }
    spinning = false;
  });
  canvas.addEventListener('pointermove', (e) => {
    if (pointers.has(e.pointerId)) pointers.set(e.pointerId, [e.offsetX, e.offsetY]);
    if (drag && drag.pinch && pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      scaleK = clamp(drag.k * Math.hypot(a[0] - b[0], a[1] - b[1]) / drag.pinch, 0.7, 12);
      fit(); dirty = true; return;
    }
    if (drag && pointers.size === 1) {
      const dx = e.offsetX - drag.x, dy = e.offsetY - drag.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) { drag.moved = true; canvas.classList.add('dragging'); }
      if (mode === 'globe') {
        const k = 0.28 / scaleK;
        rot = [drag.rot[0] + dx * k, clamp(drag.rot[1] - dy * k, -85, 85), 0];
        proj.rotate(rot);
      } else {
        pan = [drag.pan[0] + dx, drag.pan[1] + dy]; fit();
      }
      dirty = true; tip.hidden = true; return;
    }
    const hit = pick(e.offsetX, e.offsetY);
    const key = hit ? hit.kind + hit.id : '';
    if (key !== (hover ? hover.kind + hover.id : '')) { hover = hit; dirty = true; }
    canvas.classList.toggle('pointer', !!hit && hit.kind !== 'country');
    showTip(hit, e.offsetX, e.offsetY);
  });
  const end = (e) => {
    pointers.delete(e.pointerId);
    canvas.classList.remove('dragging');
    if (drag && !drag.moved && pointers.size === 0) {
      const hit = pick(e.offsetX, e.offsetY);
      if (hit) { selected = { kind: hit.kind, id: hit.id }; dirty = true; opts.onSelect?.(hit); }
    }
    if (pointers.size === 0) drag = null;
  };
  canvas.addEventListener('pointerup', end);
  canvas.addEventListener('pointercancel', end);
  canvas.addEventListener('pointerleave', () => { tip.hidden = true; if (hover) { hover = null; dirty = true; } });
  canvas.addEventListener('wheel', (e) => {
    if (opts.compact && !e.ctrlKey) return;     // let the overview page scroll
    e.preventDefault();
    scaleK = clamp(scaleK * Math.exp(-e.deltaY * 0.0015), 0.7, 12);
    fit(); dirty = true; spinning = false;
  }, { passive: false });
  canvas.tabIndex = 0;
  canvas.addEventListener('keydown', (e) => {
    const step = 8 / scaleK;
    if (e.key === 'ArrowLeft') rot[0] += step; else if (e.key === 'ArrowRight') rot[0] -= step;
    else if (e.key === 'ArrowUp') rot[1] = clamp(rot[1] - step, -85, 85); else if (e.key === 'ArrowDown') rot[1] = clamp(rot[1] + step, -85, 85);
    else if (e.key === '+' || e.key === '=') scaleK = clamp(scaleK * 1.25, 0.7, 12); else if (e.key === '-') scaleK = clamp(scaleK / 1.25, 0.7, 12);
    else return;
    e.preventDefault(); spinning = false; fit(); dirty = true;
  });

  function pick(x, y) {
    let best = null, bd = 14;
    for (const nd of data.nodes) {
      if (!nd._p || !visible(nd.lon, nd.lat)) continue;
      const dd = Math.hypot(nd._p[0] - x, nd._p[1] - y);
      if (dd < Math.max(bd, nd._r + 6) && (!best || dd < best.d)) best = { kind: 'airport', id: nd.id, data: nd, d: dd };
    }
    if (best) return best;
    let be = null, ebd = 7;
    for (const e of data.edges) {
      if (!e._g) continue;
      const pts = e._g.coordinates;
      for (let i = 1; i < pts.length; i++) {
        if (!visible(pts[i][0], pts[i][1]) || !visible(pts[i - 1][0], pts[i - 1][1])) continue;
        const p = proj(pts[i - 1]), q = proj(pts[i]);
        if (!p || !q) continue;
        const dd = segDist(x, y, p, q);
        if (dd < ebd) { ebd = dd; be = { kind: 'route', id: e._key, data: e }; }
      }
    }
    if (be) return be;
    const ll = proj.invert([x, y]);
    if (!ll || (mode === 'globe' && d3.geoDistance(ll, [-rot[0], -rot[1]]) > Math.PI / 2)) return null;
    const f = world.countries.find((c) => d3.geoContains(c, ll));
    if (f && f.properties.code) return { kind: 'country', id: f.properties.code, data: { name: f.properties.name, state: data.countries?.[f.properties.code] } };
    return null;
  }

  function showTip(hit, x, y) {
    if (!hit) { tip.hidden = true; return; }
    tip.hidden = false;
    tip.replaceChildren();
    if (hit.kind === 'airport') tip.append(h('b', hit.data.code || hit.data.label), ' ', hit.data.name || '', h('br'), h('span.muted', `${hit.data.visits} visit${hit.data.visits === 1 ? '' : 's'} · ${hit.data.first.slice(0, 4)}${hit.data.last.slice(0, 4) !== hit.data.first.slice(0, 4) ? '–' + hit.data.last.slice(0, 4) : ''}`));
    else if (hit.kind === 'route') {
      const a = nodeById.get(hit.data.a), b = nodeById.get(hit.data.b);
      tip.append(h('b', `${a?.code || a?.label} ↔ ${b?.code || b?.label}`), h('br'), h('span.muted', `${hit.data.count}× · ${hit.data.km ? hit.data.km.toLocaleString('en-GB') + ' km' : ''}`));
    } else {
      const st = { visited: 'Visited', repeat: 'Visited repeatedly', transit: 'Transit only', home: 'Home' }[hit.data.state] || 'Not visited';
      tip.append(h('b', hit.data.name), h('br'), h('span.muted', st));
    }
    const r = wrap.getBoundingClientRect();
    tip.style.left = `${Math.min(x, r.width - 220)}px`;
    tip.style.top = `${Math.min(y, r.height - 60)}px`;
  }

  // ------------------------------------------------------------ public
  function update(next) {
    data = { nodes: next.nodes || [], edges: (next.edges || []).map((e) => ({ ...e, _key: [e.a, e.b].sort().join('|') })),
             countries: next.countries || {}, schengen: next.schengen || [] };
    nodeById = new Map(data.nodes.map((x) => [x.id, x]));
    if (opts.autoCenter !== false && data.nodes.length && mode === 'globe' && !selected) {
      const c = centroid(data.nodes);
      rot = [-c[0], clamp(-c[1], -60, 60), 0];
      if (proj) proj.rotate(rot);
    }
    dirty = true;
  }
  function select(kind, id, { fly = true } = {}) {
    selected = kind ? { kind, id } : null;
    if (fly && kind === 'airport') { const nd = nodeById.get(id); if (nd) flyTo(nd.lon, nd.lat); }
    if (fly && kind === 'country' && world) {
      const f = world.countries.find((x) => x.properties.code === id);
      if (f) { const c = d3.geoCentroid(f); flyTo(c[0], c[1]); }
    }
    if (fly && kind === 'route') {
      const e = data.edges.find((x) => x._key === id);
      const a = e && nodeById.get(e.a), b = e && nodeById.get(e.b);
      if (a && b) { const m = d3.geoInterpolate([a.lon, a.lat], [b.lon, b.lat])(0.5); flyTo(m[0], m[1]); }
    }
    dirty = true;
  }
  function flyTo(lon, lat) {
    spinning = false;
    if (mode !== 'globe') { dirty = true; return; }
    const from = [...rot], to = [-lon, clamp(-lat, -80, 80), 0];
    if (reduce) { rot = to; proj.rotate(rot); dirty = true; return; }
    const t0 = performance.now(), T = 700;
    const step = (t) => {
      const k = Math.min(1, (t - t0) / T), e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
      let dl = to[0] - from[0]; dl = ((dl + 540) % 360) - 180;
      rot = [from[0] + dl * e, from[1] + (to[1] - from[1]) * e, 0];
      proj.rotate(rot); dirty = true;
      if (k < 1 && alive) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
  function setMode(m) { mode = m; scaleK = 1; pan = [0, 0]; fit(); for (const e of data.edges) e._g = null; dirty = true; }
  function setSchengen(v) { showSchengen = v; dirty = true; }
  function zoom(f) { scaleK = clamp(scaleK * f, 0.7, 12); fit(); dirty = true; spinning = false; }
  function destroy() { alive = false; cancelAnimationFrame(raf); ro.disconnect(); wrap.remove(); }

  const ready = loadWorld().then((w) => {
    world = w; d3 = window.d3; size(); fit();
    for (const e of data.edges) e._g = null;
    update(data); raf = requestAnimationFrame(frame);
  }).catch((e) => { wrap.append(h('p.empty', 'The map could not be loaded: ' + e.message)); });

  return { update, select, setMode, setSchengen, zoom, destroy, ready, get mode() { return mode; } };
}

function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
function segDist(x, y, p, q) {
  const dx = q[0] - p[0], dy = q[1] - p[1];
  const l = dx * dx + dy * dy;
  let t = l ? ((x - p[0]) * dx + (y - p[1]) * dy) / l : 0;
  t = Math.max(0, Math.min(1, t));
  return Math.hypot(x - (p[0] + t * dx), y - (p[1] + t * dy));
}
function centroid(nodes) {
  let x = 0, y = 0, z = 0, w = 0;
  for (const nd of nodes) {
    const la = nd.lat * Math.PI / 180, lo = nd.lon * Math.PI / 180, k = nd.visits || 1;
    x += Math.cos(la) * Math.cos(lo) * k; y += Math.cos(la) * Math.sin(lo) * k; z += Math.sin(la) * k; w += k;
  }
  return [Math.atan2(y, x) * 180 / Math.PI, Math.atan2(z, Math.hypot(x, y)) * 180 / Math.PI];
}
const fmtLat = (v) => `${Math.abs(v).toFixed(4)}° ${v >= 0 ? 'N' : 'S'}`;
const fmtLon = (v) => `${Math.abs(((v + 540) % 360) - 180).toFixed(4)}° ${(((v + 540) % 360) - 180) >= 0 ? 'E' : 'W'}`;
