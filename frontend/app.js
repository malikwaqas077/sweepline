import {begin, open, state} from './store.js';
import {h, toast} from './util.js';
import * as pages from './pages.js';
const NAV = [['study', 'Study'], ['load', 'Load a round'], ['checks', 'Checks'], ['variables', 'Variables'], ['releases', 'Releases'], ['access', 'Access requests']];
const PARENT = {person: 'checks', variable: 'variables'};
const main = document.getElementById('main'), nav = document.getElementById('nav');
let shown = null, turn = 0;
async function draw() {
  if (!state.view) return;
  const mine = ++turn, [page, id] = (location.hash.slice(1) || 'study').split('/'), known = pages[page] ? page : 'study';
  nav.replaceChildren(...NAV.map(([k, t]) => h('a', {href: '#' + k, 'aria-current': k === (PARENT[known] ?? known) ? 'page' : null}, t, k === 'checks' && state.view.blockers > 0 && h('b', state.view.blockers, h('span.hide', ' to decide')))));
  let content;
  try { content = await pages[known](id && decodeURIComponent(id), draw); } catch (e) { content = h('p', e.message); }
  if (mine !== turn) return;
  const moved = shown !== location.hash, y = scrollY, on = document.activeElement, label = on && main.contains(on) ? on.getAttribute('aria-label') ?? on.textContent : null;
  main.replaceChildren(...[content].flat(9).filter(Boolean));
  if (moved) { if (shown !== null) { main.focus({preventScroll: true}); scrollTo(0, 0); } }
  else { scrollTo(0, y); if (label) [...main.querySelectorAll('button')].find(b => (b.getAttribute('aria-label') ?? b.textContent) === label)?.focus({preventScroll: true}); }
  shown = location.hash;
}
state.listeners.push(draw);
addEventListener('hashchange', draw);
const who = document.getElementById('who');
try { who.value = localStorage.getItem('sweepline-who') || 'Visitor'; } catch { who.value = 'Visitor'; }
who.addEventListener('change', () => { try { localStorage.setItem('sweepline-who', who.value); } catch { /* not saved */ } });
const restart = (kind, said) => async () => { try { await begin(kind); location.hash = 'study'; toast(said); } catch (e) { toast(e.message); } };
document.getElementById('again').onclick = restart('sample', 'Sample study restored.');
document.getElementById('blank').onclick = restart('blank', 'Empty study. Load any round to begin.');
open().catch(e => main.replaceChildren(h('p', e.message)));
