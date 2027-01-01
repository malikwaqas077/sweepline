import {h, s, table} from './util.js';
const W = 760, H = 250, L = 52, B = 28, T = 10;
const fmt = (x, d = 2) => x === null || x === undefined ? '' : Number(x).toLocaleString('en-GB', {maximumFractionDigits: d});
const axis = (years, x, ticks, y, text) => [
  ...ticks.map(t => s('g', {}, s('line', {x1: L, x2: W, y1: y(t), y2: y(t), stroke: 'var(--line)'}), s('text', {x: L - 8, y: y(t) + 4, 'text-anchor': 'end'}, text(t)))),
  ...years.map((v, i) => s('text', {x: x(i), y: H - 8, 'text-anchor': 'middle'}, String(v)))];
const frame = (label, kids) => s('svg', {viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': label}, kids);

// Share of each answer in every round, missing included, as stacked bars.
export function shares(v) {
  const codes = Object.entries(v.codes), years = v.stats.map(r => r.year), step = (W - L) / years.length, x = i => L + step * (i + .5), y = p => T + (H - T - B) * (1 - p);
  const parts = [...codes.map(([c, t], i) => [c, t, `var(--c${i + 1})`]), ['missing', 'No answer', 'var(--c0)']];
  const bars = v.stats.flatMap((r, i) => {
    const all = Object.values(r.counts).reduce((a, b) => a + b, 0); let at = 0;
    return parts.map(([c, t, fill]) => {
      const p = (r.counts[c] ?? 0) / all; if (!p) return null;
      const e = s('rect', {x: x(i) - Math.min(17, step * .36), width: Math.min(34, step * .72), y: y(at + p) + 1, height: Math.max(.5, y(at) - y(at + p) - 2), fill, rx: 2}, s('title', {}, `${r.year}, ${t}: ${fmt(p * 100, 1)}%`));
      at += p; return e;
    });
  });
  return [h('p.key', parts.map(([, t, c]) => h('span', h('i', {style: `background:${c}`}), t))), frame(`${v.label}, share of answers by year`, [axis(years, x, [0, .5, 1], y, t => t * 100 + '%'), bars])];
}
// Median with the middle half of people around it.
export function spread(v) {
  const rows = v.stats.filter(r => r.n), years = rows.map(r => r.year), top = Math.max(...rows.map(r => r.q[2])), low = Math.min(0, ...rows.map(r => r.q[0]));
  const from = v.low > 1000 ? Math.min(...rows.map(r => r.q[0])) : low, size = 10 ** Math.floor(Math.log10((top - from) || 1)), unit = [1, 2, 5, 10].map(k => k * size).find(k => (top - from) / k <= 5);
  const ticks = []; for (let t = Math.floor(from / unit) * unit; t <= top + unit * .99; t += unit) ticks.push(Number(t.toFixed(6)));
  const min = ticks[0], max = ticks.at(-1) === min ? min + 1 : ticks.at(-1), step = (W - L) / years.length, x = i => L + step * (i + .5), y = q => T + (H - T - B) * (1 - (q - min) / (max - min));
  return [h('p.key', h('span', h('i', {style: 'background:var(--c1)'}), 'Middle person'), h('span', h('i', {style: 'background:var(--h2)'}), 'Middle half of people')),
    frame(`${v.label}, median and middle half by year`, [axis(years, x, ticks, y, t => fmt(t)),
      rows.map((r, i) => s('g', {}, s('title', {}, `${r.year}: median ${fmt(r.q[1])}, middle half ${fmt(r.q[0])} to ${fmt(r.q[2])}`),
        s('rect', {x: x(i) - 11, width: 22, y: y(r.q[2]), height: Math.max(2, y(r.q[0]) - y(r.q[2])), fill: 'var(--h2)', rx: 4}), s('rect', {x: x(i) - 11, width: 22, y: y(r.q[1]) - 1.5, height: 3, fill: 'var(--c1)'})))])];
}
export const numbers = v => Object.keys(v.codes).length
  ? table(`${v.label}, counts`, ['Year', ...Object.values(v.codes), 'No answer'], v.stats.map(r => [r.year, ...[...Object.keys(v.codes), 'missing'].map(c => fmt(r.counts[c] ?? 0))]))
  : table(`${v.label}, summary`, ['Year', 'Answered', 'No answer', 'Lowest', 'Quarter below', 'Middle', 'Quarter above', 'Highest'], v.stats.map(r => [r.year, fmt(r.n), fmt(r.missing), fmt(r.low), ...(r.q ?? ['', '', '']).map(q => fmt(q)), fmt(r.high)]));
