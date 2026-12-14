// Router and app shell. Every view module exports mount(el, params) -> optional { destroy() }.
// URLs are real paths (/fly/trips/12), so refresh, back and forward behave normally.
import { api, BASE, clear, h, toast } from './util.js';

const ROUTES = [
  [/^\/$/, 'overview', 'overview'],
  [/^\/overview$/, 'overview', 'overview'],
  [/^\/trips$/, 'trips', 'travel'],
  [/^\/trips\/(\d+)$/, 'trip', 'travel', ['id']],
  [/^\/flights$/, 'flights', 'travel'],
  [/^\/flights\/(\d+)$/, 'flight', 'travel', ['id']],
  [/^\/timeline$/, 'timeline', 'travel'],
  [/^\/calendar(?:\/(\d{4}))?$/, 'calendar', 'travel', ['year']],
  [/^\/compensation(?:\/(\d+|rules))?$/, 'compensation', 'travel', ['id']],
  [/^\/map$/, 'map', 'map'],
  [/^\/airports\/([A-Z]{3})$/, 'airport', 'map', ['code']],
  [/^\/routes\/([A-Z]{3})-([A-Z]{3})$/, 'route', 'map', ['a', 'b']],
  [/^\/countries\/([a-z0-9-]+)$/, 'country', 'map', ['key']],
  [/^\/schengen$/, 'schengen', 'schengen'],
  [/^\/schengen\/day\/(\d{4}-\d{2}-\d{2})$/, 'day', 'schengen', ['date']],
  [/^\/schengen\/rules$/, 'rules', 'schengen'],
  [/^\/schengen\/report$/, 'report', 'schengen'],
  [/^\/planner$/, 'planner', 'schengen'],
  [/^\/stats$/, 'stats', 'insights'],
  [/^\/year(?:\/(\d{4}))?$/, 'year', 'insights', ['year']],
  [/^\/add$/, 'add', 'data'],
  [/^\/import$/, 'import', 'data'],
  [/^\/inbox(?:\/(\d+))?$/, 'inbox', 'data', ['id']],
  [/^\/review$/, 'review', 'data'],
  [/^\/export$/, 'export', 'data'],
  [/^\/audit$/, 'audit', 'data'],
  [/^\/settings$/, 'settings', 'data'],
  [/^\/search$/, 'searchpage', 'overview'],
];

const SUB = {
  travel: [['/trips', 'Trips', 'trips'], ['/flights', 'Flights', 'flights'], ['/timeline', 'Timeline', 'timeline'], ['/calendar', 'Calendar', 'calendar'], ['/compensation', 'Compensation', 'compensation']],
  schengen: [['/schengen', 'Status', 'schengen'], ['/planner', 'Planner', 'planner'], ['/schengen/rules', 'Rules & checks', 'rules'], ['/schengen/report', 'Report', 'report']],
  insights: [['/stats', 'Statistics', 'stats'], ['/year', 'Year in review', 'year']],
  data: [['/add', 'Add', 'add'], ['/import', 'Import', 'import'], ['/inbox', 'AI / JSON inbox', 'inbox'], ['/review', 'Needs review', 'review'], ['/export', 'Export', 'export'], ['/audit', 'Audit log', 'audit'], ['/settings', 'Settings', 'settings']],
};

const TITLES = { overview: 'Overview', trips: 'Trips', flights: 'Flights', timeline: 'Timeline', calendar: 'Calendar', map: 'Map',
  schengen: 'Schengen', planner: 'Planner', rules: 'Rules & checks', report: 'Schengen report', stats: 'Statistics',
  year: 'Year in review', add: 'Add', import: 'Import', inbox: 'Inbox', review: 'Needs review', export: 'Export',
  audit: 'Audit log', settings: 'Settings', searchpage: 'Search', trip: 'Trip', flight: 'Journey', airport: 'Airport',
  route: 'Route', country: 'Country', day: 'Schengen day', compensation: 'Compensation' };

let current = null;
let token = 0;

function parse() {
  const p = location.pathname.slice(BASE.length) || '/';
  for (const [re, view, sec, names] of ROUTES) {
    const m = p.match(re);
    if (m) {
      const params = Object.fromEntries(new URLSearchParams(location.search));
      (names || []).forEach((k, i) => { if (m[i + 1] !== undefined) params[k] = m[i + 1]; });
      return { view, sec, params };
    }
  }
  return { view: 'overview', sec: 'overview', params: {} };
}

export async function route() {
  const { view, sec, params } = parse();
  const my = ++token;
  for (const a of document.querySelectorAll('.primary a, .dock a[data-sec]')) {
    if (a.dataset.sec === sec) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  }
  const sub = clear(document.getElementById('subnav'));
  for (const [href, label, v] of SUB[sec] || []) {
    const a = h('a', { href: BASE + href }, label);
    if (v === view || (view === 'trip' && v === 'trips') || (view === 'flight' && v === 'flights') ||
        (view === 'day' && v === 'schengen')) a.setAttribute('aria-current', 'page');
    sub.append(a);
  }
  try { current?.destroy?.(); } catch (e) { /* ignore */ }
  current = null;
  const el = document.getElementById('view');
  el.className = '';
  clear(el).append(h('p.loading', 'Loading…'));
  let mod;
  try {
    mod = await import(`./views/${view}.js`);
  } catch (e) {
    clear(el).append(h('p.empty', 'This page could not be loaded. ' + e.message));
    return;
  }
  if (my !== token) return;
  clear(el);
  document.title = `${TITLES[view] || 'Fly'} · Fly`;
  try {
    current = await mod.mount(el, params);
  } catch (e) {
    console.error(e);
    clear(el).append(h('div.empty', h('h3', 'Something went wrong'), h('p', e.message || String(e))));
  }
}

export function go(path, { replace = false } = {}) {
  const url = BASE + path;
  if (replace) history.replaceState({}, '', url); else history.pushState({}, '', url);
  route();
  window.scrollTo({ top: 0 });
}
window.__flyGo = go;

document.addEventListener('click', (e) => {
  const a = e.target.closest('a[href]');
  if (!a || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || a.target || a.hasAttribute('download')) return;
  const href = a.getAttribute('href');
  if (!href.startsWith(BASE + '/') || href.startsWith(BASE + '/api/') || href.startsWith(BASE + '/static/')) return;
  e.preventDefault();
  go(href.slice(BASE.length));
});
window.addEventListener('popstate', route);

// ------------------------------------------------------------ search (⌘K, /)

const dlg = document.getElementById('search');
const q = document.getElementById('search-q');
const list = document.getElementById('search-results');
let sel = 0, results = [], searchTimer;
const TYPE = { flight: 'Flight', airport: 'Airport', country: 'Country', trip: 'Trip', note: 'Note', evidence: 'Evidence', day: 'Date' };

function openSearch() { if (!dlg.open) { dlg.showModal(); q.select(); render(); } }
document.querySelector('.search-open').addEventListener('click', openSearch);
document.addEventListener('keydown', (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openSearch(); }
  else if (e.key === '/' && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName) && !dlg.open) { e.preventDefault(); openSearch(); }
});
q.addEventListener('input', () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(async () => {
    const v = q.value.trim();
    if (v.length < 2) { results = []; render(); return; }
    try { results = (await api('/search?q=' + encodeURIComponent(v))).results; } catch { results = []; }
    sel = 0; render();
  }, 140);
});
q.addEventListener('keydown', (e) => {
  if (e.key === 'ArrowDown') { sel = Math.min(sel + 1, results.length - 1); render(); e.preventDefault(); }
  else if (e.key === 'ArrowUp') { sel = Math.max(sel - 1, 0); render(); e.preventDefault(); }
  else if (e.key === 'Enter') { e.preventDefault(); if (results[sel]) { dlg.close(); go(results[sel].href); } }
});
list.addEventListener('click', (e) => { if (e.target.closest('a')) dlg.close(); });
function render() {
  clear(list);
  if (!results.length) {
    list.append(h('li.none', q.value.trim().length < 2 ? 'Try KL1000, AMS, Portugal or September 2026.' : 'Nothing found.'));
    return;
  }
  results.forEach((r, i) => list.append(h('li', h('a', { href: BASE + r.href, role: 'option', 'aria-selected': i === sel ? 'true' : 'false' },
    h('span.ty', TYPE[r.type] || r.type), h('span', h('span', r.title), r.sub ? h('span.s', ' · ' + r.sub) : null)))));
}

route();
export { toast };
