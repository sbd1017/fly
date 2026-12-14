// AI / JSON inbox: paste a candidate -> schema + logic validation -> preview -> approve, edit or reject.
// AI output never changes your history directly.
import { ApiError, api, BASE, clear, d, h, icon, link, notice, plural, post, sectionHead, toast } from '../util.js';

export async function mount(el, params) {
  if (params.id) return detail(el, Number(params.id));
  const [list, schema] = await Promise.all([api('/candidates'), api('/schema')]);
  el.append(h('div.page-head', h('div', h('p.kicker', 'Data · AI / JSON inbox'), h('h1', 'Inbox'),
    h('p.lede', 'Paste structured output from ChatGPT (or any JSON in the Fly bundle format). It is validated, previewed with its Schengen effect, and only becomes history when you approve it.'))));
  const ta = h('textarea.i', { rows: 12, spellcheck: 'false', placeholder: JSON.stringify(schema.example, null, 1).slice(0, 600) + '…' });
  const label = h('input.i', { placeholder: 'Label (optional), e.g. "ChatGPT: Bergen trip"' });
  const ai = h('input', { type: 'checkbox', checked: true });
  const out = h('div');
  el.append(h('section.section', sectionHead('Paste', null, h('button.btn.small.ghost', { onclick: () => { ta.value = JSON.stringify(schema.example, null, 2); } }, 'Insert example')),
    ta, h('div.row', label, h('label.row.small', ai, 'From an AI'), h('button.btn.primary', { onclick: async () => {
      try {
        const c = await post('/candidates', { payload: ta.value, label: label.value, channel: ai.checked ? 'ai' : 'json' });
        toast(c.report.errors.length ? 'Saved with problems to fix' : 'Validated: ready to review'); window.__flyGo(`/inbox/${c.id}`);
      } catch (e) { clear(out).append(notice('crit', e.message, h('p.small', Object.values(e.fields || {}).join('; ')))); }
    } }, 'Validate')), out,
    h('details', h('summary.small.ink2', 'The format (fly.bundle/1)'), h('p.small.ink2', 'Strict: unknown fields are rejected. Dates are YYYY-MM-DD, times HH:MM local, airports IATA codes. Layover answers are yes / no / unknown. Full description in docs/JSON-SCHEMA.md.'),
      h('pre.json', JSON.stringify(schema.example, null, 2)))));

  const pending = list.candidates.filter((c) => c.status === 'pending');
  const sel = new Set();
  const batchBtn = h('button.btn.small', { disabled: true, onclick: async () => {
    const r = await post('/candidates/approve-many', { ids: [...sel] });
    toast(`Approved ${r.approved.length}${r.skipped.length ? `, skipped ${r.skipped.length} (errors or duplicates)` : ''}`); el.replaceChildren(); mount(el, {});
  } }, 'Approve selected');
  el.append(h('section.section', sectionHead('Candidates', `${plural(pending.length, 'waiting')}`, pending.length > 1 ? batchBtn : null),
    list.candidates.length ? h('div.tbl-wrap', h('table.tbl', h('thead', h('tr', h('th', ''), h('th', 'Received'), h('th', 'From'), h('th', 'Label'), h('th', 'Check'), h('th', 'Effect'), h('th', 'Status'))),
      h('tbody', list.candidates.map((c) => {
        const cb = c.status === 'pending' && !c.errors ? h('input', { type: 'checkbox', 'aria-label': 'Select', onchange: (e) => { e.target.checked ? sel.add(c.id) : sel.delete(c.id); batchBtn.disabled = !sel.size; } }) : null;
        return h('tr', h('td', cb), h('td.mono.small', c.created_at.replace('T', ' ').slice(0, 16)), h('td', c.channel), h('td', link(`/inbox/${c.id}`, c.label || `Candidate ${c.id}`)),
          h('td', c.errors ? h('span.chip.crit', `${c.errors} errors`) : c.warnings ? h('span.chip.warn', `${c.warnings} warnings`) : h('span.chip.good', 'Clean')),
          h('td.small.effect', c.effect || ''), h('td', h('span.chip' + (c.status === 'approved' ? '.good' : c.status === 'rejected' ? '' : '.sch'), c.status)));
      })))) : h('p.muted', 'Nothing received yet.'),
    h('p.small.muted', 'Batch approval only takes candidates with no errors and no possible duplicates.')));
}

async function detail(el, id) {
  const c = await api(`/candidates/${id}`);
  const rep = c.report || {};
  const bundle = c.edited || c.payload;
  el.append(h('div.page-head', h('div', h('p.kicker', `Inbox · ${c.channel} · ${c.status}`), h('h1', c.label || `Candidate ${c.id}`),
    h('p.lede', `Received ${c.created_at.replace('T', ' ').slice(0, 16)} UTC${c.edited ? ' · edited' : ''}`)), link('/inbox', h('span.btn.small.ghost', '← Inbox'))));
  if (rep.effect) el.append(h('p.effect', `Schengen effect if approved: ${rep.effect}`));
  if (rep.errors?.length) el.append(h('div.section', notice('crit', `${plural(rep.errors.length, 'error')}: fix them by editing below`, h('ul.issues', rep.errors.map((x) => h('li', x.message, ' ', h('code', x.path)))))));
  if (rep.warnings?.length) el.append(h('div.section', notice('warn', `${plural(rep.warnings.length, 'warning')}`, h('ul.issues', rep.warnings.map((x) => h('li', x.message, ' ', h('code', x.path)))))));
  if (rep.trips?.length) el.append(h('section.section', sectionHead('Preview', `${plural(rep.trips.length, 'trip')}`), h('div.tbl-wrap', h('table.tbl',
    h('thead', h('tr', h('th', 'Trip'), h('th', 'Dates'), h('th', 'Journeys'), h('th.num', 'Schengen days'), h('th', 'Crossings'))),
    h('tbody', rep.trips.map((t) => h('tr', h('td', t.name, t.status === 'planned' ? h('span.chip.planned.sch', 'planned') : null), h('td.mono.small', `${t.start || '—'} → ${t.end || '—'}`),
      h('td.small', t.segments.join(', ') || '—'), h('td.num', t.schengen_days === t.schengen_days_high ? t.schengen_days : `${t.schengen_days}–${t.schengen_days_high}`),
      h('td.small', t.crossings.join(', ') || '—'))))))));
  if (c.status === 'pending') {
    const dup = (rep.warnings || []).some((w) => w.code === 'duplicate');
    const ta = h('textarea.i', { rows: 16, spellcheck: 'false' }, JSON.stringify(bundle, null, 2));
    el.append(h('section.section', h('div.row',
      h('button.btn.primary', { disabled: !!rep.errors?.length, onclick: async () => {
        if (dup && !window.confirm('Some journeys look like ones you already have. Approve anyway?')) return;
        try { const r = await post(`/candidates/${id}/approve`, { override_warnings: dup }); toast('Approved: added to your history', r.effect ? `Schengen: ${r.effect}` : null); el.replaceChildren(); detail(el, id); }
        catch (e) { toast(e.message + (e.fields ? ' ' + Object.values(e.fields).join('; ') : '')); }
      } }, 'Approve'),
      h('button.btn.danger', { onclick: async () => { if (!window.confirm('Reject this candidate? It stays here, marked rejected.')) return; await post(`/candidates/${id}/reject`); toast('Rejected'); el.replaceChildren(); detail(el, id); } }, 'Reject')),
      h('details', h('summary.small.ink2', 'Edit the JSON'), ta, h('button.btn.small', { onclick: async () => {
        try { await post(`/candidates/${id}/edit`, { payload: ta.value }); toast('Re-checked'); el.replaceChildren(); detail(el, id); }
        catch (e) { toast(e.message + (e.fields ? ' ' + Object.values(e.fields).join('; ') : '')); }
      } }, 'Save edit and re-check'), h('p.small.muted', 'The original submission is kept unchanged.'))));
  } else {
    el.append(h('section.section', h('p.ink2', `${c.status === 'approved' ? 'Approved' : 'Rejected'} ${c.decided_at ? c.decided_at.replace('T', ' ').slice(0, 16) : ''}.`),
      c.result?.trips?.length ? h('div.row', c.result.trips.map((t) => link(`/trips/${t}`, h('span.btn.small', `Trip ${t}`)))) : null));
  }
  el.append(h('section.section', h('details', h('summary.small.ink2', 'Original submission (immutable)'), h('pre.json', JSON.stringify(c.payload, null, 2)))));
}
