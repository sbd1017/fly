// Travel timeline: trips as chapters, each with its legs, layovers and Schengen crossings. Compact or detailed.
import { api, BASE, confChip, countryName, d, dur, h, icon, link, range } from '../util.js';

export async function mount(el, params) {
  const q = new URLSearchParams(params);
  const data = await api('/timeline?' + q);
  const C = data.countries;
  let compact = false;
  try { compact = localStorage.getItem('fly.timeline.compact') === '1'; } catch { /* */ }
  const setParam = (k, v) => { const p = new URLSearchParams(location.search); if (v) p.set(k, v); else p.delete(k); window.__flyGo('/timeline' + (p.toString() ? '?' + p : ''), { replace: true }); };
  const tl = h('div.tl' + (compact ? '.compact' : ''));
  const modeSeg = h('div.seg', [['0', 'Detailed'], ['1', 'Compact']].map(([v, l]) => h('button', { type: 'button', 'aria-pressed': (compact ? '1' : '0') === v ? 'true' : 'false',
    onclick: (e) => { compact = v === '1'; tl.classList.toggle('compact', compact); try { localStorage.setItem('fly.timeline.compact', v); } catch { /* */ }
      modeSeg.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', b === e.target ? 'true' : 'false')); } }, l)));
  el.append(h('div.page-head', h('div', h('p.kicker', 'Travel · Timeline'), h('h1', 'Timeline')),
    h('div.row', modeSeg,
      h('select.i', { 'aria-label': 'Year', onchange: (e) => setParam('year', e.target.value) }, h('option', { value: '' }, 'All years'),
        data.years.map((y) => { const o = h('option', { value: y }, y); if (String(y) === params.year) o.selected = true; return o; })),
      h('div.seg', h('button', { type: 'button', 'aria-pressed': params.order === 'asc' ? 'true' : 'false', onclick: () => setParam('order', params.order === 'asc' ? '' : 'asc') }, 'Oldest first')))));
  if (!data.trips.length) { el.append(h('div.empty', h('h3', 'Nothing on the timeline yet'))); return; }
  let year = null;
  for (const t of data.trips) {
    const y = (t.start || '').slice(0, 4);
    if (y !== year) { year = y; tl.append(h('div.tl-year', y || 'Undated')); }
    tl.append(tripBlock(t, C));
  }
  if (data.unassigned.length) tl.append(h('div.tl-year', 'Not in a trip'), h('div.board', data.unassigned.map((s) => link(`/flights/${s.id}`, `${d(s.dep_date)} · ${s.flight_number || s.kind} ${s.origin_label || '?'} → ${s.dest_label || '?'}`))));
  el.append(tl);
}

function tripBlock(t, C) {
  const legs = h('div.legs');
  const lay = Object.fromEntries(t.layovers.map((l) => [l.in.id, l]));
  t.segments.forEach((s) => {
    const cross = t.crossings.filter((c) => c.segment_id === s.id);
    legs.append(h('div.leg' + (s.kind === 'flight' ? '.flight' : ''),
      h('div.stop', h('span.c', s.origin_label || '?'), h('span.n', s.origin_city || s.origin_place_name || ''), h('span.t', s.dep_time || '')),
      ...cross.filter((c) => c.kind === 'exit').map(cl),
      h('div.via', icon('arrow'), h('span.fn', s.flight_number || s.kind.toUpperCase()), s.minutes != null ? h('span', dur(s.minutes)) : null,
        s.status !== 'actual' ? h('span.chip.planned.sch', s.status) : null, link(`/flights/${s.id}`, '›')),
      h('div.stop', h('span.c', s.dest_label || '?'), h('span.n', s.dest_city || s.dest_place_name || ''), h('span.t', [s.arr_time, s.arr_date && s.arr_date !== s.dep_date ? d(s.arr_date, { year: false }) : null].filter(Boolean).join(' · '))),
      ...cross.filter((c) => c.kind === 'entry').map(cl)));
    const l = lay[s.id];
    if (l) {
      const ans = l.connection?.passed_immigration || 'unknown';
      legs.append(h('div.layover' + (ans === 'unknown' ? '.unknown' : ''), h('b', `Connection · ${l.where}`), l.minutes != null ? dur(l.minutes) : '', l.overnight ? 'overnight' : '',
        ans === 'yes' ? 'passed immigration' : ans === 'no' ? 'stayed airside' : h('span', 'immigration unknown ', link(`/trips/${t.id}`, 'answer'))));
    }
  });
  const sch = t.schengen_days_high ? h('span.chip.sch', t.schengen_days === t.schengen_days_high ? `${t.schengen_days} Schengen days` : `${t.schengen_days}–${t.schengen_days_high} Schengen days`) : null;
  return h('article.tl-trip',
    h('div.when', h('b', t.start ? d(t.start, { year: false }) : '—'), t.end && t.end !== t.start ? `to ${d(t.end, { year: false })}` : '', t.nights != null ? h('div.muted', `${t.nights} nights`) : null),
    h('div', h('h3', link(`/trips/${t.id}`, t.name)),
      h('div.row', ...t.countries.map((c) => h('span.small.ink2', countryName(c, C))), sch, t.status === 'planned' ? h('span.chip.planned.sch', 'Planned') : null, confChip(t.confidence),
        t.reviews.length ? h('span.chip.warn', 'Needs review') : null),
      t.notes ? h('p.small.muted.tl-notes', t.notes) : null,
      t.segments.length ? legs : h('p.small.muted', t.events.length ? `Recorded as border dates: ${t.events.map((e) => `${e.kind} ${d(e.local_date)}`).join(', ')}` : 'No journeys recorded.')));
}
const cl = (c) => h('p.cross' + (c.certain ? '' : '.u'), icon(c.kind === 'entry' ? 'in' : 'out'), `${c.kind === 'entry' ? 'Entered' : 'Left'} Schengen · ${c.where}${c.certain ? '' : ' (uncertain)'}`);
