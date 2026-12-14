// Schengen widgets shared by Overview and the Schengen pages. Numbers always come from the server's engine.
import { BASE, addDays, d, daysBetween, dShort, h, icon, link, n, plural, s } from './util.js';

const MUTE = '#75818f', MONO = 'ui-monospace, SF Mono, Menlo, monospace', SCH = '#4a8ff0', GRID = '#172130',
  GLOW = '#f2b35a', INK = '#e8edf3';

export function usedText(sm) {
  return sm.used_low === sm.used_high ? `${sm.used_low}` : `${sm.used_low}–${sm.used_high}`;
}
export function availText(sm) {
  return sm.available_low === sm.available_high ? `${sm.available_low}` : `${sm.available_low}–${sm.available_high}`;
}

export function statusBlock(sm, { full = false } = {}) {
  if (sm.profile?.state === 'unknown') {
    return h('div.status-card', h('p.kicker', 'Schengen'),
      h('p.ink2', sm.profile.message), link('/settings', h('span.btn.small', 'Open settings')));
  }
  if (sm.profile?.state === 'not_applicable') {
    return h('div.status-card', h('p.kicker', 'Schengen'), h('p.ink2', sm.profile.message));
  }
  const inside = sm.inside;
  const meter = h('div.meter', { role: 'img', 'aria-label': `${usedText(sm)} of 90 days used in the 180 days ending today` });
  const used = h('i'); used.style.width = `${(sm.used_low / 90) * 100}%`;
  const unc = h('i.unc'); unc.style.width = `${((sm.used_high - sm.used_low) / 90) * 100}%`;
  meter.append(used); if (sm.used_high > sm.used_low) meter.append(unc);
  const facts = [];
  if (inside) {
    facts.push(['Current stay', `Day ${sm.current_stay.day}`, `since ${d(sm.current_stay.entry)}`]);
    facts.push(['Latest compliant departure', sm.latest_departure ? d(sm.latest_departure) : 'Already over the limit',
      sm.latest_departure_if_uncertain_counted && sm.latest_departure_if_uncertain_counted !== sm.latest_departure
        ? `${d(sm.latest_departure_if_uncertain_counted)} if uncertain days count` : null]);
  } else {
    const ms = sm.max_stay_if_entering_today;
    facts.push(['If entering today', ms.days_low ? `Up to ${plural(ms.days_low, 'day')}` : 'Not allowed today',
      ms.days_low ? `until ${d(ms.until)}` : 'the window is full']);
    const next = sm.returning?.[0];
    facts.push(['Next days returning', next ? `+${next.days} on ${d(next.date, { year: false })}` : 'None in the window', null]);
  }
  const conf = sm.confidence === 'verified'
    ? h('span.chip.good', icon('ok'), 'Calculation complete')
    : link('/review', h('span.chip.warn', icon('warn'), sm.reviews.length ? `${plural(sm.reviews.length, 'item')} to review` : 'Needs review'));
  return h('div.status-card',
    h('div.spread', h('p.kicker', 'Schengen · 90 in any 180'), h('span.state-pill' + (inside ? '.inside' : ''), h('i'), inside ? 'Inside Schengen' : 'Outside Schengen')),
    h('a.big', { href: BASE + `/schengen/day/${sm.today}`, title: 'Show exactly which days count' },
      h('span.hero-num', usedText(sm), h('small', ' / 90')), h('span.ink2', 'days used')),
    h('div', meter, h('div.meter-scale', h('span', '0'), h('span', `${availText(sm)} available`), h('span', '90'))),
    h('div.facts', facts.map(([l, v, sub]) => h('div', h('p.l', l), h('p.v', v), sub ? h('p.small.muted', sub) : null))),
    h('div.row', conf, full ? null : link('/schengen', h('span.btn.small.ghost', 'Details →'))),
    sm.used_high !== sm.used_low ? h('p.small.muted', `${plural(sm.used_high - sm.used_low, 'day')} in the window depend on unanswered questions. The lower figure leaves them out; the higher counts them.`) : null,
    sm.violations?.length ? h('p.small', icon('warn'), ` ${plural(sm.violations.length, 'day')} in your history exceeded 90.`) : null,
    sm.planned_violations?.length ? link('/planner', h('p.small', icon('warn'), ' A planned trip would break the rule. Open the planner.')) : null,
  );
}

export function returningList(rows, limit = 12) {
  if (!rows?.length) return h('p.muted', 'No days are due to return: nothing in the current window.');
  // Consecutive days returning one after another read better as a range: "3–14 Mar +12".
  const groups = [];
  for (const r of rows) {
    const g = groups[groups.length - 1];
    if (g && addDays(g.to, 1) === r.date) { g.to = r.date; g.days += r.days; g.n++; } else groups.push({ from: r.date, to: r.date, days: r.days, n: 1 });
  }
  return h('div.returning', groups.slice(0, limit).map((g) =>
    h('a', { href: BASE + `/schengen/day/${g.to}`, title: g.n > 1 ? `${plural(g.days, 'day')} return from ${d(g.from)} to ${d(g.to)}, one a day` : `${plural(g.days, 'day')} stop counting on ${d(g.from)}` },
      h('span.d', g.n === 1 ? dShort(g.from) : g.from.slice(5, 7) === g.to.slice(5, 7) ? `${+g.from.slice(8)}–${+g.to.slice(8)} ${dShort(g.to).slice(3)}` : `${dShort(g.from)} – ${dShort(g.to)}`),
      h('span.n', `+${g.days}`))));
}

// The rolling window ribbon: one column per day. Height = days used in the window ending that day; a band marks the
// selected day's 180-day window. Hover a day for its numbers; click to open it.
export function ribbon(data, opts = {}) {
  const wrap = h('div.ribbon');
  const legendBox = h('div');
  let lastW = 0;
  const paint = () => {
    const W = Math.max(320, Math.round(wrap.clientWidth || 800));
    if (W === lastW) return;
    lastW = W;
    const [svg, tip, legend] = ribbonSvg(data, W, opts);
    wrap.replaceChildren(svg, tip);
    legendBox.replaceChildren(legend);
  };
  const ro = new ResizeObserver(paint);
  ro.observe(wrap);
  requestAnimationFrame(paint);
  return h('div.stack', wrap, legendBox);
}

function ribbonSvg(data, W, { selected, onPick, height = 150 } = {}) {
  const days = data.days;
  const N = days.length;
  const H = height, top = 18, base = H - 22;
  const sel = selected || data.today;
  const iSel = days.findIndex((x) => x.d === sel);
  const iToday = days.findIndex((x) => x.d === data.today);
  const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': 'Days used in the rolling 180-day window, day by day' });
  const col = W / N;
  const y = (v) => base - (v / 90) * (base - top);
  // window band
  if (iSel >= 0) {
    const a = Math.max(0, iSel - 179);
    svg.append(s('rect', { x: a * col, y: top - 6, width: (iSel - a + 1) * col, height: base - top + 6, fill: 'rgba(255,255,255,.035)', stroke: 'rgba(255,255,255,.18)', 'stroke-dasharray': '3 3' }));
    svg.append(s('text', { x: a * col + 4, y: top - 9, fill: MUTE, 'font-size': 10, 'font-family': MONO }, `180-day window ending ${dShort(sel)}`));
  }
  // 90 line
  svg.append(s('line', { x1: 0, x2: W, y1: y(90), y2: y(90), stroke: 'rgba(226,91,80,.5)', 'stroke-dasharray': '4 4' }));
  svg.append(s('text', { x: W - 4, y: y(90) - 4, 'text-anchor': 'end', fill: MUTE, 'font-size': 10, 'font-family': MONO }, '90'));
  // used line (planned dashed)
  const line = (key, color, dash) => {
    let dpath = '';
    days.forEach((x, i) => { dpath += `${i ? 'L' : 'M'}${(i + 0.5) * col},${y(x[key])}`; });
    svg.append(s('path', { d: dpath, fill: 'none', stroke: color, 'stroke-width': 2, 'stroke-dasharray': dash || null, 'stroke-linejoin': 'round' }));
  };
  if (days.some((x) => x.pl !== x.hi)) line('pl', 'rgba(74,143,240,.7)', '4 3');
  if (days.some((x) => x.hi !== x.lo)) line('hi', 'rgba(74,143,240,.6)', '1 3');
  line('lo', '#e8edf3');
  // day ticks under the chart: presence
  const g = s('g');
  days.forEach((x, i) => {
    if (x.s === 'none') return;
    const fill = x.s === 'counted' ? SCH : x.s === 'uncertain' ? 'url(#hatch)' : x.s === 'excluded' ? '#3c4757' : 'none';
    g.append(s('rect', { x: i * col + 0.3, y: base + 4, width: Math.max(1, col - 0.6), height: 8, rx: 1, fill,
      stroke: x.s === 'planned' || x.s === 'uncertain' ? SCH : 'none', 'stroke-width': 0.8 }));
  });
  svg.append(s('defs', {}, s('pattern', { id: 'hatch', width: 4, height: 4, patternUnits: 'userSpaceOnUse', patternTransform: 'rotate(45)' },
    s('line', { x1: 0, y1: 0, x2: 0, y2: 4, stroke: SCH, 'stroke-width': 2 }))));
  svg.append(g);
  // month labels
  days.forEach((x, i) => {
    if (x.d.endsWith('-01')) {
      svg.append(s('line', { x1: i * col, x2: i * col, y1: base + 2, y2: H - 8, stroke: GRID }));
      svg.append(s('text', { x: i * col + 3, y: H - 2, fill: MUTE, 'font-size': 10, 'font-family': MONO },
        dShort(x.d).slice(3) + (x.d.slice(5, 7) === '01' ? ' ' + x.d.slice(2, 4) : '')));
    }
  });
  if (iToday >= 0) {
    svg.append(s('line', { x1: (iToday + 0.5) * col, x2: (iToday + 0.5) * col, y1: top - 4, y2: base + 14, stroke: GLOW, 'stroke-width': 1.5 }));
    svg.append(s('text', { x: (iToday + 0.5) * col + 4, y: base - 4, fill: GLOW, 'font-size': 10, 'font-family': MONO }, 'today'));
  }
  if (iSel >= 0 && sel !== data.today) {
    svg.append(s('line', { x1: (iSel + 0.5) * col, x2: (iSel + 0.5) * col, y1: top - 4, y2: base + 14, stroke: INK, 'stroke-width': 1.2 }));
  }
  const hit = s('rect', { x: 0, y: 0, width: W, height: H, fill: 'transparent', class: 'day' });
  svg.append(hit);
  const tip = h('div.ribbon-tip', { hidden: true });
  const at = (ev) => {
    const r = svg.getBoundingClientRect();
    const i = Math.max(0, Math.min(N - 1, Math.floor(((ev.clientX - r.left) / r.width) * N)));
    return [i, (i + 0.5) / N * r.width];
  };
  hit.addEventListener('pointermove', (ev) => {
    const [i, px] = at(ev); const x = days[i];
    tip.hidden = false; tip.replaceChildren(h('b', d(x.d, { weekday: true })), h('br'),
      `${x.lo === x.hi ? x.lo : x.lo + '–' + x.hi} used`, x.pl !== x.hi ? ` (${x.pl} with plans)` : '',
      h('br'), h('span.muted', { counted: 'In Schengen (counted)', uncertain: 'Uncertain day', planned: 'Planned', excluded: 'Present, not counted', none: 'Not in Schengen' }[x.s]),
      x.t ? h('span.muted', ' · ' + x.t) : null);
    tip.style.left = `${px}px`; tip.style.top = `${18}px`;
  });
  hit.addEventListener('pointerleave', () => { tip.hidden = true; });
  hit.addEventListener('click', (ev) => { const [i] = at(ev); onPick?.(days[i].d); });
  const legend = h('div.legend-row',
    h('span', h('i.sw.counted'), 'Counted day'), h('span', h('i.sw.uncertain'), 'Uncertain'), h('span', h('i.sw.planned'), 'Planned'),
    h('span', h('i.sw.excluded'), 'Present, not counted'),
    h('span', s('svg', { width: 18, height: 6 }, s('line', { x1: 0, x2: 18, y1: 3, y2: 3, stroke: '#e8edf3', 'stroke-width': 2 })), 'Days used in window'),
    days.some((x) => x.pl !== x.hi) ? h('span', s('svg', { width: 18, height: 6 }, s('line', { x1: 0, x2: 18, y1: 3, y2: 3, stroke: SCH, 'stroke-width': 2, 'stroke-dasharray': '4 3' })), 'With planned trips') : null);
  return [svg, tip, legend];
}

export { addDays, daysBetween };
