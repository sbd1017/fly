// Future trip planner and what-if questions. Every answer comes from the server's deterministic engine.
// Simulated trips are not saved unless you choose "Save as planned trip"; actual history is never touched.
import { ApiError, addDays, api, BASE, clear, d, h, icon, link, notice, plural, post, range, sectionHead, toast } from '../util.js';
import { field, input } from '../forms.js';

const KEY = 'fly.planner.v1';

export async function mount(el) {
  const st = await api('/schengen/status');
  let rows;
  try { rows = JSON.parse(localStorage.getItem(KEY) || 'null'); } catch { rows = null; }
  if (!Array.isArray(rows) || !rows.length) rows = [{ label: '', country: 'FR', start: '', end: '' }];
  let includeSaved = true;

  el.append(h('div.page-head', h('div', h('p.kicker', 'Schengen · Planner'), h('h1', 'Plan trips'),
    h('p.lede', 'Try one or several future trips together. Every day of each trip is checked against the rolling 180-day window, including days returning during the stay. Simulations are not saved.'))));

  const list = h('div.stack');
  const results = h('div');
  const saved = h('label.row.small', h('input', { type: 'checkbox', checked: true, onchange: (e) => { includeSaved = e.target.checked; run(); } }), 'Include my saved planned trips');
  el.append(h('section.section', sectionHead('Trips to test', null, h('div.row', saved,
    h('button.btn.small', { onclick: () => { rows.push({ label: '', country: '', start: '', end: '' }); draw(); } }, icon('plus'), 'Add trip'))), list, results));

  function draw() {
    clear(list);
    rows.forEach((r, i) => {
      const row = h('div.form-grid',
        field('Label', input('label', r.label, { placeholder: `Trip ${i + 1}` })),
        field('Country', input('country', r.country, { class: 'i code', maxlength: 2, placeholder: 'FR' }), { hint: 'Two-letter code; outside Schengen counts 0' }),
        field('From', input('start', r.start, { type: 'date' })), field('To', input('end', r.end, { type: 'date' })),
        h('div.row', { class: 'row' }, rows.length > 1 ? h('button.btn.small.ghost', { type: 'button', onclick: () => { rows.splice(i, 1); draw(); run(); } }, 'Remove') : null));
      row.addEventListener('change', () => {
        for (const k of ['label', 'country', 'start', 'end']) r[k] = row.querySelector(`[name=${k}]`).value.trim();
        r.country = r.country.toUpperCase();
        if (r.start && !r.end) { r.end = r.start; row.querySelector('[name=end]').value = r.end; }
        try { localStorage.setItem(KEY, JSON.stringify(rows)); } catch { /* private mode */ }
        run();
      });
      list.append(row);
    });
  }

  async function run() {
    const valid = rows.filter((r) => r.start && r.end);
    clear(results);
    if (!valid.length) { results.append(h('p.muted.small', 'Enter dates to see the result.')); return; }
    let r;
    try { r = await post('/planner/simulate', { trips: valid, include_saved_plans: includeSaved }); }
    catch (e) { results.append(notice('warn', e.message, h('p.small', Object.values(e.fields || {}).join('; ')))); return; }
    results.append(r.all_compliant ? notice('good', 'Every day of every trip complies') : notice('crit', 'At least one day would break the 90/180 rule'));
    for (const x of r.results) {
      results.append(h('div.section',
        h('div.spread', h('h3', `${x.label || 'Trip ' + (x.index + 1)} · ${range(x.start, x.end)}`),
          x.compliant ? h('span.chip.good', icon('ok'), 'Compliant') : h('span.chip.crit', icon('warn'), `Not compliant from ${d(x.first_violation)}`)),
        h('div.facts',
          fact('Length', plural(x.days, 'day')), fact('Schengen days', x.in_schengen ? x.schengen_days : '0 (outside)'),
          fact('Available on arrival', x.available_on_entry ?? '—'), fact('Highest used during', `${x.peak_used} / 90`),
          fact('Available after', x.available_after),
          fact('Longest possible from start', x.in_schengen ? plural(x.max_stay_from_start, 'day') : '—'),
          fact('Safe extension', x.in_schengen ? (x.max_safe_extension >= 0 ? `+${plural(x.max_safe_extension, 'day')}` : `${x.max_safe_extension} days too long`) : '—'),
          fact('Latest safe exit', x.latest_safe_exit ? d(x.latest_safe_exit) : '—')),
        x.days_returning_during.length ? h('p.small.ink2', `Days returning during the stay: ${groupReturning(x.days_returning_during)}`) : null,
        h('div.row', link(`/schengen/day/${x.end}`, h('span.btn.small.ghost', 'Window on the last day →')),
          x.country ? h('button.btn.small', { onclick: () => savePlan(x) }, 'Save as planned trip') : null)));
    }
    if (r.other_violations.length) results.append(notice('warn', 'Your saved plans break the rule elsewhere', h('p.small', r.other_violations.map(([dd, u]) => `${d(dd)}: ${u}`).join(', '))));
    results.append(h('p.tiny.muted', `Uncertain historical days are counted here, to be safe. Engine ${r.engine_version}.`));
  }
  async function savePlan(x) {
    const r = await post('/trips', { status: 'planned', start_date: x.start, end_date: x.end, destination_country: x.country, name: x.label || null });
    toast('Planned trip saved', r.effect ? `Schengen: ${r.effect}` : null);
  }
  draw(); run();

  // What-if
  const qa = h('div.grid2');
  const ask = (title, fields, build) => {
    const out = h('p.ink2');
    const form = h('form.stack', h('h3', title), h('div.form-grid', ...fields), h('button.btn.small', { type: 'submit' }, 'Ask'), out);
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      try { const r = await post('/planner/query', { ...build(form), include_saved_plans: includeSaved }); out.textContent = r.answer; }
      catch (err) { out.textContent = err.message + (err.fields ? ': ' + Object.values(err.fields).join('; ') : ''); }
    });
    return form;
  };
  const v = (f, k) => f.querySelector(`[name=${k}]`).value;
  qa.append(...[
    ask('What is the longest trip I can take starting…', [field('Start', input('date', '', { type: 'date', required: true }))], (f) => ({ kind: 'longest_from', date: v(f, 'date') })),
    ask('Earliest date I can begin a trip of…', [field('Days', input('days', '30', { type: 'number', min: 1, max: 90 })), field('From', input('from', st.today, { type: 'date' }))], (f) => ({ kind: 'earliest_start', days: Number(v(f, 'days')), from: v(f, 'from') })),
    ask('Can I enter on…', [field('Date', input('date', '', { type: 'date', required: true }))], (f) => ({ kind: 'can_enter', date: v(f, 'date') })),
    st.inside ? ask('What if I stay longer?', [field('Extra days', input('days', '8', { type: 'number', min: 1, max: 90 }))], (f) => ({ kind: 'extend_current', days: Number(v(f, 'days')) })) : null].filter(Boolean));
  el.append(h('section.section', sectionHead('What if', 'Ask a question'), qa,
    h('p.small.muted', 'For questions in your own words, ask ChatGPT to turn them into one of these; the arithmetic always happens here.')));
}

function fact(l, v) { return h('div', h('p.l', l), h('p.v', String(v))); }

function groupReturning(rows) {
  const out = [];
  for (const [day, k] of rows) {
    const g = out[out.length - 1];
    if (g && addDays(g.to, 1) === day) { g.to = day; g.n += k; } else out.push({ from: day, to: day, n: k });
  }
  return out.map((g) => (g.from === g.to ? `${d(g.from, { year: false })} +${g.n}` : `${d(g.from, { year: false })} – ${d(g.to, { year: false })} +${g.n}`)).join(', ');
}
