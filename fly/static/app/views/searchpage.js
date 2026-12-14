// /search?q= : the same search as ⌘K, as a page (handy on a phone).
import { api, BASE, h } from '../util.js';

export async function mount(el, params) {
  const inp = h('input.i', { type: 'search', value: params.q || '', placeholder: 'AY1332, HEL, Finland, September 2026', autofocus: true });
  const out = h('div.board');
  el.append(h('div.page-head', h('div', h('p.kicker', 'Search'), h('h1', 'Search'))), inp, h('section.section', out));
  let timer;
  const run = async () => {
    const q = inp.value.trim();
    history.replaceState({}, '', BASE + '/search' + (q ? '?q=' + encodeURIComponent(q) : ''));
    out.replaceChildren();
    if (q.length < 2) return;
    const r = await api('/search?q=' + encodeURIComponent(q));
    for (const x of r.results) out.append(h('a', { href: BASE + x.href }, h('div.date', h('b', x.type)), h('div', x.title), h('div.meta', x.sub || ''), h('div.tail')));
    if (!r.results.length) out.append(h('p.muted', 'Nothing found.'));
  };
  inp.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(run, 150); });
  run();
}
