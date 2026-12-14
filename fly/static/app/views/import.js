// Spreadsheet migration: upload -> detect columns -> map -> preview (dry run) -> send to the inbox for approval.
import { ApiError, api, BASE, clear, d, h, icon, link, notice, plural, post, sectionHead, toast } from '../util.js';
import { field, input, select } from '../forms.js';

const FIELDS = [['entered', 'Date entered'], ['left', 'Date left'], ['flights', 'Flight number(s)'], ['country', 'Country (2-letter)'], ['notes', 'Notes / layovers']];

export async function mount(el) {
  el.append(h('div.page-head', h('div', h('p.kicker', 'Data · Import'), h('h1', 'Import your spreadsheet'),
    h('p.lede', 'CSV or XLSX. Each row becomes a trip with a recorded entry and exit (marked "probable", from your spreadsheet) and its flight numbers on those dates. Nothing is written until you approve it in the inbox; nothing missing is invented.'))));
  const fileIn = h('input.i', { type: 'file', accept: '.csv,.tsv,.txt,.xlsx' });
  const step2 = h('div');
  el.append(h('section.section', sectionHead('1. File', null), h('div.row', fileIn), h('p.small.muted', 'Dates like 03/09/2026 are read day-first (UK) unless you change it below.')), step2);
  fileIn.addEventListener('change', async () => {
    const f = fileIn.files[0];
    if (!f) return;
    const fd = new FormData(); fd.append('file', f);
    clear(step2).append(h('p.loading', 'Reading…'));
    try { const r = await api('/import/upload', { method: 'POST', form: fd }); mapping(step2, r); }
    catch (e) { clear(step2).append(notice('crit', e.message, h('p.small', Object.values(e.fields || {}).join('; ')))); }
  });
}

function mapping(box, up) {
  clear(box);
  const cols = [['', '—'], ...Array.from({ length: up.columns }, (_, i) => [String(i), up.header ? `${up.header[i] || 'Column ' + (i + 1)}` : `Column ${i + 1}`])];
  const selects = FIELDS.map(([k, label]) => field(label, select(k, up.mapping[k] ?? '', cols)));
  const country = input('country', '', { class: 'i code', maxlength: 2, placeholder: 'FI' });
  const order = select('date_order', 'dmy', [['dmy', 'Day first (03/09 = 3 Sep)'], ['mdy', 'Month first (03/09 = 9 Mar)']]);
  const headerChk = h('input', { type: 'checkbox', checked: !!up.header });
  const preview = h('div');
  box.append(h('section.section', sectionHead('2. Columns', `${plural(up.rows, 'row')} in ${up.name}`),
    h('div.form-grid', ...selects, field('Default country', country, { hint: 'For rows without a country column' }), field('Date format', order)),
    h('label.row.small', headerChk, 'The first row is a header'),
    h('div.tbl-wrap', h('table.tbl', up.header ? h('thead', h('tr', up.header.map((x) => h('th', x)))) : null,
      h('tbody', up.sample.map((r) => h('tr', r.map((c) => h('td.small', c))))))),
    h('div.row', h('button.btn.primary', { onclick: run }, 'Preview import'))), preview);

  const body = () => {
    const m = {};
    for (const [k] of FIELDS) { const v = box.querySelector(`[name=${k}]`).value; if (v !== '') m[k] = Number(v); }
    return { token: up.token, mapping: m, country: country.value.trim().toUpperCase() || null, has_header: headerChk.checked, date_order: order.value };
  };
  async function run() {
    clear(preview).append(h('p.loading', 'Checking every row…'));
    let r;
    try { r = await post('/import/preview', body()); } catch (e) { clear(preview).append(notice('crit', e.message)); return; }
    const rep = r.report;
    clear(preview);
    const sec = h('section.section', sectionHead('3. Preview', `${plural(rep.trips?.length || 0, 'trip')} would be created`));
    if (rep.effect) sec.append(h('p.effect', `Schengen effect: ${rep.effect}`));
    if (rep.errors?.length) sec.append(notice('crit', `${plural(rep.errors.length, 'problem')} to fix first`, h('ul.issues', rep.errors.slice(0, 30).map((x) => h('li', x.message, ' ', h('code', x.path))))));
    const dups = (rep.warnings || []).filter((w) => w.code === 'duplicate');
    if (dups.length) sec.append(notice('warn', `${plural(dups.length, 'possible duplicate')}`, h('p.small', 'These rows look like journeys you already have. Review them in the inbox before approving.'), h('ul.issues', dups.slice(0, 20).map((x) => h('li', x.message)))));
    if (r.row_notes.length) sec.append(notice('warn', 'Rows to look at', h('ul.issues', r.row_notes.slice(0, 40).map((x) => h('li', `Row ${x.row}: ${x.notes.join('; ')}${x.skipped ? ' (skipped)' : ''}`)))));
    if (rep.trips?.length) sec.append(h('div.tbl-wrap', h('table.tbl', h('thead', h('tr', h('th', 'Trip'), h('th', 'Dates'), h('th', 'Journeys'), h('th.num', 'Schengen days'), h('th', 'Crossings'))),
      h('tbody', rep.trips.map((t) => h('tr', h('td', t.name), h('td.mono.small', `${t.start || '—'} → ${t.end || '—'}`), h('td.small', t.segments.join(', ') || '—'),
        h('td.num', t.schengen_days === t.schengen_days_high ? t.schengen_days : `${t.schengen_days}–${t.schengen_days_high}`), h('td.small', t.crossings.join(', '))))))));
    if (!rep.errors?.length && rep.trips?.length) sec.append(h('div.row', h('button.btn.primary', { onclick: submit }, 'Send to inbox for approval'), h('span.small.muted', 'You approve (or edit, or reject) it there.')));
    preview.append(sec);
  }
  async function submit() {
    try { const r = await post('/import/submit', body()); toast('Import is waiting in the inbox'); window.__flyGo(`/inbox/${r.id}`); }
    catch (e) { toast(e.message); }
  }
}
