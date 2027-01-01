import {toast} from './util.js';
const KEY = 'sweepline-workspace';
export const state = {id: null, view: null, dict: {}, report: null, listeners: []};
export const who = () => { const n = document.getElementById('who').value.trim(); return n.length > 1 ? n : 'Visitor'; };
const get = k => { try { return localStorage.getItem(k); } catch { return null; } };
const put = (k, v) => { try { localStorage.setItem(k, v); } catch { /* private mode: lasts for this page */ } };
const JSONH = {'Content-Type': 'application/json'};

async function call(path, options = {}) {
  let r;
  try { r = await fetch('api/' + path, {...options, headers: {'X-Workspace': state.id ?? '', ...options.headers}}); }
  catch { throw new Error('The server could not be reached. Check your connection and try again.'); }
  if (!r.ok) {
    let d; try { d = (await r.json()).detail; } catch { d = null; }
    const e = new Error(Array.isArray(d) ? d.map(x => `${x.loc.at(-1)}: ${x.msg}`).join('. ') : d ?? 'Something went wrong on the server.');
    e.status = r.status; throw e;
  }
  return r;
}
const changed = v => { state.view = v; state.listeners.forEach(f => f()); };
export const read = async path => (await call(path)).json();
export async function begin(kind) {
  const r = await (await call('workspaces', {method: 'POST', headers: JSONH, body: JSON.stringify({kind})})).json();
  state.id = r.id; state.report = null; put(KEY, r.id); changed(r.view);
}
export async function open() {
  state.dict = await read('dictionary');
  state.id = get(KEY);
  if (state.id) try { return changed(await read('view')); } catch (e) { if (![400, 404].includes(e.status)) throw e; }
  return begin('sample');
}
async function run(work, said) {
  document.body.setAttribute('aria-busy', 'true');
  try {
    const r = await work(); changed(r.view); if (said) toast(typeof said === 'function' ? said(r.result) : said);
    return r.result ?? true;
  } catch (e) { toast(e.message); } finally { document.body.removeAttribute('aria-busy'); }
}
// Sends a change, redraws, and says what happened. Gives undefined when refused.
export const act = (path, body, said) => run(async () => (await call(path, {method: 'POST', headers: JSONH, body: JSON.stringify({who: who(), ...body})})).json(), said);
export const removeRound = year => run(async () => (await call(`sweeps/${year}?who=${encodeURIComponent(who())}`, {method: 'DELETE'})).json(), `${year} removed.`);
export const upload = file => run(async () => {
  const f = new FormData(); f.append('file', file);
  const r = await (await call(`sweeps?who=${encodeURIComponent(who())}`, {method: 'POST', body: f})).json();
  state.report = r.result; return r;
}, r => `${r.year} loaded: ${r.loaded.toLocaleString('en-GB')} records.`);
export const sampleFile = async year => new File([await (await call(`deposits/${year}.csv`)).blob()], `young_women_${year}.csv`);
export async function save(path, name, body) {
  try {
    const blob = await (await call(path, body && {method: 'POST', headers: JSONH, body: JSON.stringify({who: who(), ...body})})).blob();
    const url = URL.createObjectURL(blob), a = document.createElement('a');
    a.href = url; a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(url), 5000); return true;
  } catch (e) { toast(e.message); }
}
