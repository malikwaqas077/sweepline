import {act, read, removeRound, sampleFile, save, state, upload, who} from './store.js';
import {ask, h, table, tag, toast, when} from './util.js';
import {numbers, shares, spread} from './charts.js';
const n = x => Number(x).toLocaleString('en-GB');
const plural = (x, one, many = one + 's') => `${n(x)} ${x === 1 ? one : many}`;
const title = (t, lead) => [h('h1', t), h('p.lead', lead)];
const go = (to, text) => h('a', {href: '#' + to}, text);
const show = (name, x) => x === null || x === undefined ? 'No answer' : state.dict[name].codes[x] ?? Number(x).toLocaleString('en-GB', {maximumFractionDigits: 2, useGrouping: false});
const reason = help => ({name: 'reason', label: 'Reason', help, min: 5, max: 300});

// ---------- study ----------
export function study() {
  const v = state.view, last = v.releases[0], has88 = v.sweeps.find(s => s.year === 1988), sample = v.sweeps.some(s => s.year === 1968 && s.released);
  const steps = [
    ['Load the 1988 file', 'It arrives with names, notes and several faults. Identities are split off as it loads.', !!has88, 'load'],
    ['Decide on each finding', 'Correct it with a reason, or keep it with a reason.', has88 && v.blockers === 0, 'checks'],
    ['Make release 2', 'Two files for the archive, with guide, dictionary and metadata.', !!has88?.released, 'releases'],
  ], next = steps.findIndex(s => !s[2]);
  return [
    title(v.records ? 'Young Women study' : 'Empty study', v.records ? 'The same women, interviewed again and again over twenty years. Each new round is checked against everything they said before, then released for research without their identities.' : 'Load a round to begin. Files need a study_id and a year, and any of the variables in the dictionary.'),
    h('dl.stats', [['People', n(v.people)], ['Interviews', n(v.records)], ['Rounds', v.sweeps.length], ['Waiting for a decision', n(v.blockers)], ['Latest release', last ? last.number : 'None']].map(([t, d]) => h('div', h('dt', t), h('dd', d)))),
    h('div.two', [
      h('section.card', h('h2', 'Who answered what, and when'), h('p.soft', 'Share of people with an answer. Choose a variable to see its history.'), v.sweeps.length ? coverage(v) : h('p', go('load', 'Load the first round'))),
      h('div', sample && h('section.card', h('h2', 'Try it'), h('ol.plain.steps', steps.map(([t, d, done, to], i) => h('li' + (done ? '.done' : i === next ? '.next' : ''), h('strong', i === next ? go(to, t) : t), h('div.soft.small', d))))),
        h('section.card', h('h2', 'History'), v.history.length ? h('ul.plain.small', v.history.slice(0, 7).map(e => h('li', e.what, h('div.soft', `${e.who}, ${when(e.at)}`)))) : h('p.soft', 'Nothing yet.'))),
    ])];
}
function coverage(v) {
  const years = v.sweeps.map(s => s.year), kind = x => x === 0 ? 0 : x < .5 ? 1 : x < .8 ? 2 : x < .95 ? 3 : 4;
  return [h('div.scroll', {tabindex: 0, role: 'region', 'aria-label': 'Answers by variable and year'}, h('table.grid-map',
    h('thead', h('tr', h('th', {scope: 'col'}, h('span.hide', 'Variable')), v.sweeps.map(s => h('th' + (s.released ? '' : '.pending'), {scope: 'col', title: s.released ? null : 'Not released yet'}, s.year)))),
    h('tbody', v.variables.map(x => h('tr', h('th', {scope: 'row'}, h('a', {href: '#variable/' + x.name, title: x.label}, x.name)), years.map(y => { const a = x.answered[y] ?? 0; return h('td.h' + kind(a), {title: `${x.label}, ${y}: ${Math.round(a * 100)}%`}, a === 0 ? '0' : Math.round(a * 100)); })))))),
  h('p.key', [['h0', 'None'], ['h1', 'Under 50%'], ['h2', '50 to 79%'], ['h3', '80 to 94%'], ['h4', '95% or more']].map(([c, t]) => h('span', h('i', {style: `background:var(--${c});border:1px solid var(--line)`}), t)))];
}

// ---------- load ----------
export function load() {
  const v = state.view, r = state.report, done = new Set(v.sweeps.map(s => s.year)), next = [1968, 1969, 1970, 1971, 1972, 1973, 1975, 1977, 1978, 1980, 1982, 1983, 1985, 1987, 1988].find(y => !done.has(y));
  const send = async f => { if (f) await upload(f); };
  return [title('Load a round', 'Send the file as it came from the field: CSV, Stata or SPSS. Names, birth dates and postcodes go to a separate store that researchers have no right to read. Free text is never loaded.'),
    h('div.two', h('div', r && report(r),
      h('section.card', h('h2', 'Rounds'), table('Rounds', ['Year', 'File', 'Records', 'State', ''], [...v.sweeps].reverse().map(s => [h('strong', s.year), h('span.small', s.source), n(s.records), s.released ? tag('Released', 'good') : tag('Being checked', 'warn'),
        !s.released && h('button.quiet.small', {'aria-label': `Remove ${s.year}`, onclick: () => removeRound(s.year)}, 'Remove')])))),
    h('div', h('section.card', h('h2', 'Your file'), h('form', {onsubmit: e => e.preventDefault()}, h('label', 'CSV, .dta or .sav', h('small', 'One year in each file, up to 4 MB. Use invented data only: this is a public demonstration.'), h('input', {type: 'file', accept: '.csv,.dta,.sav', onchange: e => send(e.target.files[0])})))),
      next && h('section.card', h('h2', 'Sample file'), h('p', `The ${next} round, with invented identities.`), h('div.row', h('button', {onclick: async () => { try { await send(await sampleFile(next)); } catch (e) { toast(e.message); } }}, `Load the ${next} file`), h('button.quiet', {onclick: () => save(`deposits/${next}.csv`, `young_women_${next}.csv`)}, 'Download it')),
        next === 1988 && h('details.small', h('summary', 'What I changed in this file'), h('ul', ['One record appears twice', 'One birth year differs from the first interview', 'One person’s schooling falls by four years', 'One person’s work experience falls to one year', 'One person works 400 hours a week', 'One union answer is coded 9', 'The interviewer’s notes hold a phone number and an email address'].map(t => h('li', t))), h('p', 'Everything else the checks find is in the real survey.')))))];
}
function report(r) {
  const found = Object.entries(r.found ?? {}), rule = id => state.view.rules.find(x => x.id === id);
  return h('section.card', h('h2', `What happened to ${r.file}`), h('ul.plain',
    h('li', h('strong', `${n(r.loaded)} records loaded for ${r.year}. `), `${plural(r.new_people, 'person', 'people')} not seen before.`),
    r.repeats > 0 && h('li', `${plural(r.repeats, 'repeated row')} left out, because every answer was the same.`),
    r.identity.length > 0 && h('li', 'Moved to the identity store: ', r.identity.join(', '), '. Each study number became a research identifier.'),
    r.not_loaded.length > 0 && h('li', 'Not loaded, as not in the dictionary: ', r.not_loaded.join(', '), '.'),
    r.identifiers.map(t => h('li', tag('Identifying', 'bad'), ' ', t, '.')),
    r.absent.length > 0 && h('li', 'Not in this file, so set to no answer: ', r.absent.join(', '), '.'),
    h('li', found.length ? [h('strong', 'Checks found: '), found.map(([id, k]) => `${rule(id).title.toLowerCase()} (${n(k)})`).join(', '), '. ', go('checks', 'Decide on them')] : 'Checks found nothing new.')));
}

// ---------- checks ----------
const at = {rule: null, status: 'open', offset: 0};
export async function checks(id, redraw) {
  const v = state.view;
  if (!at.rule || (id && id !== at.rule)) Object.assign(at, {rule: id ?? (v.rules.find(r => r.open && r.must) ?? v.rules[0]).id, status: 'open', offset: 0});
  const r = v.rules.find(x => x.id === at.rule) ?? v.rules[0];
  if (at.status === 'open' && !r.open && r.kept) at.status = 'kept';
  const f = await read(`findings/${r.id}?status=${at.status}&offset=${at.offset}`), set = o => () => { Object.assign(at, {offset: 0}, o); redraw(); };
  const keep = async ids => { const a = await ask(ids ? 'Keep this value' : `Keep all ${n(r.open)}`, [reason('This goes into the user guide.')], 'Keep as deposited'); if (a) await act('findings/keep', {rule: r.id, ids, reason: a.reason}, k => `${plural(k, 'finding')} kept.`); };
  return [title('Checks', 'Ten checks compare every round with the dictionary and with what each person said before. Nothing is changed without a person, a reason and a record of the old value.'),
    h('div.two', {style: 'grid-template-columns:minmax(0,1fr) minmax(0,1.7fr)'},
      h('section.card', h('h2', 'All checks'), v.rules.map(x => h('button.rule', {'aria-pressed': String(x.id === r.id), onclick: set({rule: x.id, status: 'open'})}, h('span', x.title), x.open ? tag(`${n(x.open)} ${x.must ? 'to decide' : 'to note'}`, x.must ? 'bad' : 'warn') : x.kept ? tag(`${n(x.kept)} kept`) : tag('Clear', 'good')))),
      h('section.card', h('h2', r.title), h('p.soft', r.why, r.must ? '' : ' This goes into the user guide and does not stop a release.'),
        h('div.row.between', h('div.row', ['open', 'kept', 'cleared'].map(s => h('button.small' + (s === at.status ? '' : '.quiet'), {'aria-pressed': String(s === at.status), onclick: set({status: s})}, s[0].toUpperCase() + s.slice(1)))), at.status === 'open' && r.must && r.open > 1 && h('button.quiet.small', {onclick: () => keep(null)}, `Keep all ${n(r.open)}`)),
        table('Findings', ['Person', 'Year', 'Finding', at.status === 'open' ? '' : 'Reason'], f.rows.map(x => [x.pid ? go('person/' + x.pid, h('code', x.pid)) : 'Whole round', x.year, x.detail,
          at.status === 'open' ? r.must && h('div.row', h('a.btn.small', {href: '#person/' + x.pid, style: 'padding:3px 10px', 'aria-label': `Look at ${x.pid}`}, 'Look'), h('button.quiet.small', {'aria-label': `Keep ${x.pid}`, onclick: () => keep([x.id])}, 'Keep')) : x.reason ?? ''])),
        f.total > 50 && h('div.row', h('button.quiet.small', {disabled: at.offset === 0, onclick: set({offset: Math.max(0, at.offset - 50)})}, 'Earlier'), h('span.soft.small', `${n(at.offset + 1)} to ${n(Math.min(at.offset + 50, f.total))} of ${n(f.total)}`), h('button.quiet.small', {disabled: at.offset + 50 >= f.total, onclick: set({offset: at.offset + 50})}, 'Later')),
        h('details', h('summary', 'The SQL for this check'), h('pre', f.sql))))];
}

// ---------- one person ----------
export async function person(pid) {
  const p = await read('people/' + encodeURIComponent(pid)); p.rows.reverse();
  const years = p.rows.map(r => r.year), open = p.findings.filter(f => f.status === 'open'), names = Object.keys(state.dict);
  const marked = (y, v) => open.some(f => f.year === y && f.detail.split('; ').some(d => d.startsWith(v + ' ') || d.includes(`, ${v} is `))), fixed = (y, v) => p.corrections.some(c => c.year === y && c.variable === v);
  const first = open[0], guess = first ? names.find(v => marked(first.year, v)) : 'grade';
  const fix = async () => {
    const a = await ask('Correct a value', [{name: 'year', label: 'Year', options: years.map(String), value: String(first?.year ?? years[0])}, {name: 'variable', label: 'Variable', options: names.filter(k => !state.dict[k].derived).map(k => [k, `${k}: ${state.dict[k].label}`]), value: guess},
      {name: 'value', label: 'New value', help: 'Leave empty to set it to no answer.', optional: true}, reason('Who confirmed it, or how you know.')], 'Correct it', 'The old value stays on record.');
    if (!a) return;
    const x = a.value === '' ? null : Number(a.value); if (Number.isNaN(x)) return toast('The new value should be a number.');
    await act('corrections', {pid, year: Number(a.year), variable: a.variable, value: x, reason: a.reason}, 'Corrected. Checks have run again.');
  };
  return [h('p', go('checks', 'Back to checks')), h('h1', h('code', {style: 'font-size:inherit'}, pid)), h('p.lead', `${plural(years.length, 'interview')}, ${years.at(-1)} to ${years[0]}. This screen cannot show a name, because the research role has no right to read one.`),
    open.length > 0 && h('section.card', h('h2', 'To decide'), h('ul.plain', open.map(f => h('li', h('strong', f.year), ' ', f.detail))), h('button', {onclick: fix}, 'Correct a value')),
    h('section.card', h('div.row.between', h('h2', 'Everything they said'), !open.length && h('button.quiet.small', {onclick: fix}, 'Correct a value')), h('div.scroll', {tabindex: 0, role: 'region', 'aria-label': 'Answers by year'}, h('table', h('thead', h('tr', h('th', {scope: 'col'}, 'Variable'), years.map(y => h('th', {scope: 'col'}, y)))),
      h('tbody', names.map(v => h('tr', h('th', {scope: 'row'}, h('a', {href: '#variable/' + v, title: state.dict[v].label}, v)), p.rows.map(r => h('td.small' + (marked(r.year, v) ? '.mark' : fixed(r.year, v) ? '.fixed' : ''), show(v, r[v]))))))))),
    p.corrections.length > 0 && h('section.card', h('h2', 'Corrections'), table('Corrections', ['Year', 'Variable', 'Was', 'Now', 'Reason', 'By'], p.corrections.map(c => [c.year, c.variable, show(c.variable, c.old), show(c.variable, c.new), c.reason, c.made_by])))];
}

// ---------- variables ----------
const find = {q: '', topic: ''};
export function variables() {
  const all = state.view.variables, years = state.view.sweeps.map(s => s.year), list = h('div');
  const fill = () => { const rows = all.filter(v => (!find.topic || v.topic === find.topic) && (v.name + ' ' + v.label).toLowerCase().includes(find.q.toLowerCase())); list.replaceChildren(table('Variables', ['Name', 'Label', 'Topic', 'Rounds with answers', ''], rows.map(v => [go('variable/' + v.name, h('code', v.name)), v.label, v.topic, `${years.filter(y => v.answered[y] > 0).length} of ${years.length}`, v.derived && tag('Derived')]))); };
  fill();
  return [title('Variables', 'Every question and every derived variable, with its meaning and its history. The same catalogue writes the data dictionary and the DDI metadata in each release.'),
    h('section.card', h('div.row', h('label', {style: 'flex:2 1 260px'}, 'Search', h('input', {type: 'search', value: find.q, oninput: e => { find.q = e.target.value; fill(); }})), h('label', {style: 'flex:1 1 160px'}, 'Topic', h('select', {onchange: e => { find.topic = e.target.value; fill(); }}, [['', 'All topics'], ...[...new Set(all.map(v => v.topic))].map(t => [t, t])].map(([k, t]) => h('option', {value: k, selected: k === find.topic}, t))))), list)];
}
export async function variable(name) {
  const v = await read('variables/' + encodeURIComponent(name)), codes = Object.keys(v.codes).length;
  return [h('p', go('variables', 'All variables')), h('h1', v.label), h('p.lead', h('code', v.name), `, ${v.topic.toLowerCase()}. ${codes ? 'Each answer is one of ' + codes + ' codes.' : `Allowed from ${v.low} to ${v.high}.`}`),
    v.stats.length > 0 && codes < 4 && h('section.card', h('h2', 'By year'), codes ? shares(v) : spread(v)),
    v.sql && h('section.card', h('h2', 'How it is made'), h('p', v.why), h('pre', v.sql)),
    h('section.card', h('h2', 'Numbers'), numbers(v))];
}

// ---------- releases ----------
export function releases() {
  const v = state.view, changed = v.pending.length || v.unreleased_fixes, last = v.releases[0];
  const make = async () => { const a = await ask('Make a release', [{name: 'note', label: 'What is new', min: 5, max: 300, value: v.pending.length ? `Adds ${v.pending.join(', ')}.` : ''}], 'Make it', 'This takes a few seconds. Releases cannot be edited afterwards.'); if (a) { toast('Building both files.'); await act('releases', a, k => `Release ${k} is ready.`); } };
  return [title('Releases', 'Each release holds two files for a data archive. The controlled file keeps fine detail for approved researchers. The open file is coarser, so people are harder to pick out.'),
    h('section.card', h('div.row.between', h('div', h('h2', changed ? 'Next release' : 'Up to date'), h('p.soft', v.blockers ? [`${plural(v.blockers, 'finding')} still to decide. `, go('checks', 'Go to checks')] : v.pending.length ? `Adds ${v.pending.join(', ')}. Every finding has a decision.` : v.unreleased_fixes ? `${plural(v.unreleased_fixes, 'correction')} since release ${last?.number}.` : v.records ? `Nothing has changed since release ${last?.number}.` : 'Load a round first.')), h('button', {disabled: v.blockers > 0 || !changed, onclick: make}, 'Make a release'))),
    last && risk(last.manifest.files),
    v.releases.map(r => h('section.card', h('h2', `Release ${r.number}`), h('p', r.note, h('span.soft', ` ${r.made_by}, ${when(r.made_at)}`)), changes(r.manifest.changes),
      h('div.row', ['controlled', 'open'].map(e => h('button.quiet', {onclick: () => save(`releases/${r.number}/${e}.zip`, `young_women_release_${r.number}_${e}.zip`)}, `Download ${e} file`)), h('span.soft.small', 'CSV, Stata, user guide, data dictionary, DDI metadata, SQL and checksums')))),
    v.corrections.length > 0 && h('section.card', h('h2', 'Corrections'), table('Corrections', ['Person', 'Year', 'Variable', 'Was', 'Now', 'Reason'], v.corrections.map(c => [go('person/' + c.pid, h('code', c.pid)), c.year, c.variable, show(c.variable, c.old), show(c.variable, c.new), c.reason])))];
}
const changes = c => c.first ? h('p', `First release: ${n(c.records_added)} records.`) : h('ul', h('li', `${plural(c.records_added, 'record')} added${c.years_added.length ? ` for ${c.years_added.join(', ')}` : ''}`), c.records_removed > 0 && h('li', `${plural(c.records_removed, 'record')} removed`), Object.entries(c.values).map(([k, x]) => h('li', `${k}: ${plural(x, 'value')} changed in earlier records`)));
function risk(f) {
  const row = (t, r) => [h('strong', t), n(r.unique), n(r.small), r.traits.join(', ')], w = f.open.risk.withheld;
  return h('section.card', h('h2', 'Could someone be picked out?'), h('p.soft', 'Counts records that share their year and traits with fewer than five people, in the latest release.'),
    table('Disclosure risk', ['File', 'Only one of their kind', 'In a group under five', 'Traits compared'], [row('Controlled', f.controlled.risk), row('Open', f.open.risk)]),
    h('p.small.soft', `To get there, the open file groups values, then withholds traits one at a time for anyone still in a small group: region for ${n(w.south ?? 0)} records, schooling for ${n(w.school ?? 0)}, ethnic group for ${n(w.ethnic2 ?? 0)} and birth years for ${n(w.birth_band ?? 0)}. This looks at one interview at a time. A whole life history can still be distinctive, so a real release would need a wider review.`));
}

// ---------- access requests ----------
const people = {q: '', found: null};
export async function access(_, redraw) {
  const log = await read('access-log');
  const search = async e => { e.preventDefault(); people.q = e.target.elements.q.value.trim(); try { people.found = (await read(`identities?q=${encodeURIComponent(people.q)}&who=${encodeURIComponent(who())}`)).people; redraw(); } catch (err) { toast(err.message); } };
  const copy = async p => { const a = await ask(`Copy of data for ${p.name ?? p.study_id}`, [reason('For example, the date of the request and how identity was confirmed.')], 'Make the copy'); if (a && await save('access-requests', `data_copy_${p.study_id}.zip`, {study_id: p.study_id, reason: a.reason})) { toast('Copy made and logged.'); redraw(); } };
  return [title('Access requests', 'When someone in the study asks for their data, this finds them and writes everything held about them in plain words. It is the only screen that reads identities, and it logs every search.'),
    h('div.two', h('section.card', h('h2', 'Find a person'), h('form', {onsubmit: search}, h('label', 'Start of a name, or a study number', h('small', 'Try Ada. All names are invented.'), h('input', {name: 'q', value: people.q, required: true, minlength: 2, maxlength: 60, autocomplete: 'off'})), h('button', {type: 'submit'}, 'Search')),
      people.found && table('People found', ['Name', 'Born', 'Study number', 'Interviews', ''], people.found.map(p => [p.name ?? 'Not held', p.dob ?? 'Not held', h('code', p.study_id), p.interviews, h('button.quiet.small', {'aria-label': `Make a copy for ${p.name ?? p.study_id}`, onclick: () => copy(p)}, 'Make a copy')]))),
    h('section.card', h('h2', 'Who looked'), log.length ? h('ul.plain.small', log.map(l => h('li', l.purpose, h('div.soft', `${l.who}, ${when(l.at)}`)))) : h('p.soft', 'Nobody has opened the identity store.')))];
}
