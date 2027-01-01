// Small DOM helpers. Text is always set as text, never as HTML.
export function h(tag, props = {}, ...kids) {
  const [name, ...cls] = tag.split('.');
  const e = document.createElement(name || 'div');
  if (cls.length) e.className = cls.join(' ');
  if (props === null || typeof props !== 'object' || props instanceof Node || Array.isArray(props)) { kids.unshift(props); props = {}; }
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'value') e.value = v;
    else e.setAttribute(k, v === true ? '' : v);
  }
  e.append(...kids.flat(9).filter(k => k !== null && k !== undefined && k !== false));
  return e;
}
export function s(tag, props = {}, ...kids) {
  const e = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k, v] of Object.entries(props)) e.setAttribute(k, v);
  e.append(...kids.flat(9).filter(Boolean));
  return e;
}
export const tag = (text, kind = '') => h('span.tag' + (kind && '.' + kind), text);
export const when = t => new Date(t).toLocaleString('en-GB', {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
export const table = (label, head, rows) => rows.length
  ? h('div.scroll', {tabindex: 0, role: 'region', 'aria-label': label}, h('table', h('thead', h('tr', head.map(x => x ? h('th', {scope: 'col'}, x) : h('td')))), h('tbody', rows.map(r => h('tr', r.map(c => h('td', c)))))))
  : h('p.soft', 'Nothing here yet.');
let timer;
export function toast(text) {
  const t = document.getElementById('toast');
  t.textContent = text; t.classList.add('on'); clearTimeout(timer); timer = setTimeout(() => t.classList.remove('on'), 5200);
}
// Ask for a few values. Resolves to an object, or null if cancelled.
export function ask(title, fields, action, intro) {
  const d = document.getElementById('ask');
  return new Promise(done => {
    let out = null;
    const make = f => f.type === 'check' ? h('label', h('input', {type: 'checkbox', name: f.name, checked: f.value}), f.label)
      : h('label', f.label, f.help && h('small', f.help),
        f.options ? h('select', {name: f.name}, f.options.map(o => { const [v, t] = Array.isArray(o) ? o : [o, o]; return h('option', {value: v, selected: v === f.value}, t); }))
          : f.type === 'area' ? h('textarea.code', {name: f.name, rows: 5, required: true}, f.value ?? '')
          : h('input', {name: f.name, value: f.value ?? '', required: !f.optional, minlength: f.min, maxlength: f.max ?? 200, autocomplete: 'off'}));
    const form = h('form', {method: 'dialog', onsubmit: e => {
      e.preventDefault(); out = {};
      for (const f of fields) out[f.name] = f.type === 'check' ? form.elements[f.name].checked : form.elements[f.name].value.trim();
      d.close();
    }}, h('h2', {id: 'askt'}, title), intro && h('p.soft', intro), fields.map(make),
      h('div.row', h('button', {type: 'submit'}, action), h('button.quiet', {type: 'button', onclick: () => d.close()}, 'Cancel')));
    d.setAttribute('aria-labelledby', 'askt'); d.replaceChildren(form); d.onclose = () => done(out); d.showModal();
  });
}
