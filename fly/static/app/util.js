// Shared helpers for Fly: API calls, DOM building, formatting.
export const BASE = document.querySelector('meta[name="fly-base"]').content;
const CSRF = document.querySelector('meta[name="fly-csrf"]').content;

export class ApiError extends Error {
  constructor(message, fields, status) { super(message); this.fields = fields || {}; this.status = status; }
}

export async function api(path, { method = 'GET', body, form } = {}) {
  const opts = { method, headers: { Accept: 'application/json' }, credentials: 'same-origin' };
  if (method !== 'GET') opts.headers['X-CSRF-Token'] = CSRF;
  if (form) opts.body = form;
  else if (body !== undefined) { opts.body = JSON.stringify(body); opts.headers['Content-Type'] = 'application/json'; }
  const r = await fetch(BASE + '/api' + path, opts);
  if (r.status === 401) { location.href = BASE + '/enter'; throw new ApiError('Signed out'); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError(data.error || `Request failed (${r.status})`, data.fields, r.status);
  return data;
}
export const post = (path, body) => api(path, { method: 'POST', body });

// h('div.class#id', {attrs}, ...children): tiny DOM builder. Strings become text nodes (never HTML).
export function h(tag, attrs, ...kids) {
  const m = tag.match(/^([a-z0-9-]+)?((?:[.#][\w-]+)*)$/i);
  const el = (m && m[1]) ? document.createElement(m[1]) : document.createElement('div');
  if (m) for (const part of (m[2].match(/[.#][\w-]+/g) || [])) {
    if (part[0] === '.') el.classList.add(part.slice(1)); else el.id = part.slice(1);
  }
  if (attrs && (typeof attrs !== 'object' || attrs instanceof Node || Array.isArray(attrs))) { kids.unshift(attrs); attrs = null; }
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'class') el.className = v;
    else if (k === 'dataset') Object.assign(el.dataset, v);
    else if (k === 'value') el.value = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  append(el, kids);
  return el;
}
function append(el, kids) {
  for (const k of kids) {
    if (k === null || k === undefined || k === false) continue;
    if (Array.isArray(k)) append(el, k);
    else el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
}
const SVGNS = 'http://www.w3.org/2000/svg';
export function s(tag, attrs = {}, ...kids) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== undefined && v !== null) {
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v); else el.setAttribute(k, v);
  }
  for (const k of kids.flat()) if (k !== null && k !== undefined) el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  return el;
}
export const clear = (el) => { while (el.firstChild) el.firstChild.remove(); return el; };
export const link = (href, ...kids) => h('a', { href: BASE + href }, ...kids);

// Icons (stroke, 20x20)
const ICONS = {
  arrow: 'M2 5h24M20 1l5 4-5 4', warn: 'M10 3l8 14H2zM10 8v4M10 14.5v.5', ok: 'M4 10l4 4 8-8', info: 'M10 6v.5M10 9v5',
  in: 'M3 10h10M9 6l4 4-4 4M15 3v14', out: 'M17 10H7M11 6l-4 4 4 4M3 3v14', edit: 'M4 14l9-9 3 3-9 9H4z',
  plus: 'M10 4v12M4 10h12', x: 'M5 5l10 10M15 5L5 15', q: 'M8 8a2 2 0 114 0c0 1.5-2 1.6-2 3M10 14v.5',
  plane: 'M2 11l6-1 4-6h2l-2 6 5 1 1-2h1l-1 3 1 3h-1l-1-2-5 1 2 6h-2l-4-6-6-1z',
};
export function icon(name, cls) {
  const v = name === 'arrow' ? '0 0 28 10' : '0 0 20 20';
  const el = s('svg', { viewBox: v, 'aria-hidden': 'true', class: cls });
  if (name === 'info') el.append(s('circle', { cx: 10, cy: 10, r: 8 }));
  if (name === 'q') el.append(s('circle', { cx: 10, cy: 10, r: 8 }));
  el.append(s('path', { d: ICONS[name] || '' }));
  return el;
}

// Formatting. Dates are ISO strings; displayed in UK style. Local times are shown as stored (they are local).
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const MONTH = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
export const monthName = (m) => MONTH[m - 1];
export function d(iso, { year = true, weekday = false } = {}) {
  if (!iso) return '—';
  const [y, m, dd] = iso.slice(0, 10).split('-').map(Number);
  const wd = weekday ? ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'][new Date(Date.UTC(y, m - 1, dd)).getUTCDay()] + ' ' : '';
  return `${wd}${dd} ${MON[m - 1]}${year ? ' ' + y : ''}`;
}
export function dShort(iso) {
  if (!iso) return '—';
  const [y, m, dd] = iso.split('-').map(Number);
  return `${String(dd).padStart(2, '0')} ${MON[m - 1].toUpperCase()}`;
}
export function range(a, b) {
  if (!a) return '—';
  if (!b || a === b) return d(a);
  const [ya, ma] = a.split('-'), [yb, mb] = b.split('-');
  if (ya === yb && ma === mb) return `${+a.slice(8)}–${d(b)}`;
  if (ya === yb) return `${d(a, { year: false })} – ${d(b)}`;
  return `${d(a)} – ${d(b)}`;
}
export const n = (x) => (x === null || x === undefined) ? '—' : Number(x).toLocaleString('en-GB');
export const km = (x) => (x === null || x === undefined) ? '—' : `${Math.round(x).toLocaleString('en-GB')} km`;
export function dur(min) {
  if (min === null || min === undefined) return '—';
  const h = Math.floor(min / 60), m = min % 60;
  return h ? `${h} h ${String(m).padStart(2, '0')}` : `${m} min`;
}
export const plural = (k, one, many) => `${n(k)} ${k === 1 ? one : (many || one + 's')}`;
export function addDays(iso, k) {
  const [y, m, dd] = iso.split('-').map(Number);
  const t = new Date(Date.UTC(y, m - 1, dd + k));
  return t.toISOString().slice(0, 10);
}
export function daysBetween(a, b) {
  const pa = a.split('-').map(Number), pb = b.split('-').map(Number);
  return Math.round((Date.UTC(pb[0], pb[1] - 1, pb[2]) - Date.UTC(pa[0], pa[1] - 1, pa[2])) / 864e5);
}
export const conf = {
  verified: ['Verified', 'good'], probable: ['Probable', ''], partial: ['Partial', 'warn'], needs_review: ['Needs review', 'warn'],
};
export function confChip(c) {
  if (!c || c === 'verified') return null;
  const [label, cls] = conf[c] || [c, ''];
  return h('span.chip' + (cls ? '.' + cls : ''), label);
}

let toastTimer;
export function toast(msg, effect) {
  const t = document.getElementById('toast');
  clear(t).append(msg);
  if (effect) t.append(h('span.effect', effect));
  t.classList.add('on');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('on'), effect ? 5200 : 2600);
}

export function codes(from, to, { place = false } = {}) {
  const cls = place ? 'codes place' : 'codes';
  const isCode = (x) => /^[A-Z]{3}$/.test(x || '');
  return h('div.codes', h(isCode(from) ? 'span' : 'span.place', from || '???'), h('span.ar', icon('arrow')),
    h(isCode(to) ? 'span' : 'span.place', to || '???'));
}

export function notice(kind, title, ...body) {
  const ic = { warn: 'warn', good: 'ok', crit: 'warn', info: 'info' }[kind] || 'info';
  return h(`div.notice.${kind}`, icon(ic), h('div', title ? h('p.t', title) : null, ...body));
}

export function fieldErrors(root, fields) {
  root.querySelectorAll('.has-err').forEach((e) => e.classList.remove('has-err'));
  root.querySelectorAll('.field-err').forEach((e) => e.remove());
  for (const [k, msg] of Object.entries(fields || {})) {
    const input = root.querySelector(`[name="${k}"]`);
    const label = input?.closest('label.f') || input?.parentElement;
    if (label) { label.classList.add('has-err'); label.append(h('span.field-err', msg)); }
  }
}

export function sectionHead(kicker, title, ...extra) {
  return h('header', h('div', h('p.kicker', kicker), title ? h('h2', title) : null), ...extra);
}

export function loading(el, what = 'Loading') { clear(el).append(h('p.loading', what + '…')); }

// Lazy loader for classic UMD scripts (map libraries), once each.
const loaded = {};
export function script(src) {
  if (!loaded[src]) loaded[src] = new Promise((res, rej) => {
    const el = document.createElement('script');
    el.src = BASE + src; el.onload = res; el.onerror = () => rej(new Error('Could not load ' + src));
    document.head.append(el);
  });
  return loaded[src];
}

export function countryName(c, map) { return (map && map[c] && map[c].name) || c; }
export function countryHref(c, map) { return `/countries/${(map && map[c] && map[c].slug) || c.toLowerCase()}`; }

export function bars(rows, { href, label, cls = '' } = {}) {
  const max = Math.max(1, ...rows.map((r) => r[1]));
  return h('div.bars', rows.map(([k, v]) => {
    const tag = href ? 'a.b' : 'div.b';
    const el = h(tag + (cls ? '.' + cls : ''), href ? { href: BASE + href(k) } : null,
      h('span.lab', label ? label(k) : k), h('span.track', h('span.fill')), h('span.n', n(v)));
    el.querySelector('.fill').style.width = `${(v / max) * 100}%`;
    el.title = `${label ? label(k) : k}: ${n(v)}`;
    return el;
  }));
}
