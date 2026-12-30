// Shared by every page: small helpers, covers, links, messages.
export const $ = id => document.getElementById(id);
export const el = (tag, props = {}, ...kids) => { const e = document.createElement(tag); for (const [k, v] of Object.entries(props)) k.includes('-') ? e.setAttribute(k, v) : e[k] = v; e.append(...kids.filter(k => k != null && k !== false)); return e; };
export const n = x => x.toLocaleString('en-GB'), some = (x, w) => `${n(x)} ${w}${x === 1 ? '' : 's'}`;
export const page = document.body.className, token = document.querySelector('meta[name=token]').content;
document.querySelector(`#sides a[href="/${page}"]`).setAttribute('aria-current', 'page');

export async function api(path, body) {
  const r = await fetch('/api/' + path, { method: body ? 'POST' : 'GET', headers: { 'X-Token': token }, body: body && JSON.stringify(body) });
  if (r.status === 403) { location.reload(); return new Promise(() => {}); }   // the app was restarted
  if (r.status === 409) { location.href = '/settings'; return new Promise(() => {}); }
  const j = await r.json(); if (!r.ok) throw Error(j.error); return j;
}
export function ask(head, text, ok, { danger = false, list = [] } = {}) {
  $('askhead').textContent = head; $('asktext').textContent = text; $('askok').textContent = ok; $('askok').className = danger ? 'danger' : 'main';
  $('asklist').hidden = !list.length; $('asklist').replaceChildren(...list.map(t => el('li', {}, t))); $('ask').returnValue = ''; $('ask').showModal();
  return new Promise(res => $('ask').addEventListener('close', () => res($('ask').returnValue === 'yes'), { once: true }));
}
let until = 0;
export const quiet = () => { until = 0; }, saying = () => Date.now() < until;
export function say(t) { $('notice').hidden = false; $('note').textContent = t; $('bar').hidden = true; until = Date.now() + 7000; }
export function status(text, done, total) {
  $('notice').hidden = !text; $('note').replaceChildren(...[text].flat()); $('bar').hidden = done === undefined;
  if (done !== undefined) total ? ($('bar').max = total, $('bar').value = done) : $('bar').removeAttribute('value');
}
export const needKey = s => status([(s.message ? s.message + ' ' : '') + 'To look titles up, Reelabel needs your free TMDB API key. ', el('a', { href: '/settings' }, 'Add it in Settings')]);
export const gone = e => { if (e instanceof TypeError) { quiet(); say('Reelabel has stopped. Start it again.'); } else say(e.message); };

const REEL = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><circle cx="12" cy="12" r="10"/><circle cx="12" cy="6.6" r="2.1"/><circle cx="6.9" cy="14.6" r="2.1"/><circle cx="17.1" cy="14.6" r="2.1"/></svg>';
function blank(size) { const d = el('div', { className: 'cover ' + size, 'aria-hidden': 'true' }); d.innerHTML = REEL; return d; }
export function cover(path, size = '', title = '') {
  if (!path) return blank(size);
  const i = el('img', { className: 'cover ' + size, loading: 'lazy', decoding: 'async', alt: size ? `Cover of ${title}` : '', src: `https://image.tmdb.org/t/p/${{ big: 'w342', mid: 'w185' }[size] || 'w92'}${path}` });
  i.onerror = () => i.replaceWith(blank(size)); return i;
}
export function links(tmdb, imdb) {
  const a = (href, t) => el('a', { href, target: '_blank', rel: 'noreferrer' }, t);
  return (tmdb || imdb) && el('p', { className: 'links' }, imdb && a(`https://www.imdb.com/title/${imdb}/`, 'IMDb'), tmdb && a(`https://www.themoviedb.org/${tmdb}`, 'TMDB'));
}
const ICONS = { folder: '<path d="M3 6.5A1.5 1.5 0 0 1 4.5 5h4.6l2 2.4h8.4A1.5 1.5 0 0 1 21 8.9v9.1a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18z"/>', edit: '<path d="M4 20l1-4.5L16.5 4 20 7.5 8.5 19z M14 6.5 17.5 10"/>',
  trash: '<path d="M4 7h16M9.5 7V4.5h5V7M6 7l1 13h10l1-13M10 11v5.5M14 11v5.5"/>', tag: '<path d="M4 5h16M4 10h16M4 15h9M4 20h6"/>' };
export function tool(icon, label, onclick, { bare = false, disabled = false } = {}) {       // a button with an icon; "bare" shows the icon alone
  const b = el('button', { type: 'button', className: bare ? 'tool bare' : 'tool', onclick, disabled, title: bare ? label : '', 'aria-label': label });
  b.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[icon]}</svg>`; if (!bare) b.append(label); return b;
}
export function size(b) { const u = ['bytes', 'KB', 'MB', 'GB', 'TB']; let i = 0; while (b >= 1000 && i < 4) { b /= 1000; i++; } return `${b >= 10 || !i ? Math.round(b) : b.toFixed(1)} ${u[i]}`; }
export async function askDelete(what, d) {
  const more = d.count - d.files.length, list = d.count > 1 ? [...d.files, ...(more > 0 ? [`and ${n(more)} more`] : [])] : [];
  return ask(`Delete ${what}?`, `${d.count === 1 ? 'This deletes 1 file' : `This deletes ${n(d.count)} files`} (${size(d.bytes)})` + (d.forever ? ' for good. This drive has no Recycle Bin, so it cannot be undone.' : `. You can get ${d.count === 1 ? 'it' : 'them'} back from the Recycle Bin.`)
    + (d.left ? ` ${some(d.left, 'other file')} or folder${d.left === 1 ? '' : 's'} beside it will stay.` : ''), d.forever ? 'Delete for good' : 'Move to Recycle Bin', { danger: true, list });
}
export function sheet(head, text, body, ok, save) {     // a dialog with fields; stays open, with the reason, if saving fails
  const bad = el('p', { className: 'bad', hidden: true, role: 'alert' }), go = el('button', { className: 'main' }, ok), d = el('dialog', { className: 'sheet' });
  const f = el('form', {}, el('h2', {}, head), text && el('p', {}, text), ...body, bad, el('div', { className: 'acts' }, el('button', { type: 'button', onclick: () => d.close() }, 'Cancel'), go));
  f.onsubmit = async e => { e.preventDefault(); go.disabled = true; bad.hidden = true; try { await save(); d.close(); } catch (x) { bad.textContent = x.message; bad.hidden = false; } go.disabled = false; };
  d.append(f); d.onclose = () => d.remove(); document.body.append(d); d.showModal();
}
export const box = (label, value, more = {}) => { const input = el('input', { value: value || '', spellcheck: false, ...more }); return { input, node: el('label', { className: 'field' }, label, input) }; };
export function formatBox(side, value, fields, presets, flat = () => true) {      // a naming format: ready-made choices, the format itself, and what it gives
  const input = el('input', { value, spellcheck: false, 'aria-label': 'Naming format' }), out = el('div', { className: 'example', 'aria-live': 'polite' }), pick = el('select', { 'aria-label': 'Ready-made formats' });
  const show = () => { const i = presets.findIndex(p => p[1] === input.value); pick.replaceChildren(...presets.map(([t], j) => el('option', { value: j, selected: j === i }, t)), el('option', { value: -1, selected: i < 0 }, 'My own')); };
  let last = 0; const look = async () => { const id = ++last; try { const r = await api('app/example', { side, format: input.value, flat: flat() }); if (id === last) { out.className = 'example'; out.replaceChildren(...r.examples.map(x => el('div', {}, x))); } } catch (e) { if (id === last) { out.className = 'example bad'; out.textContent = e.message; } } };
  pick.onchange = () => { if (+pick.value >= 0) input.value = presets[pick.value][1]; else input.focus(); look(); }; input.oninput = () => { show(); clearTimeout(input.t); input.t = setTimeout(look, 250); };
  const chips = el('div', { className: 'chips' }, ...fields.map(f => el('button', { type: 'button', title: { ss: 'Season in two figures', ee: 'Episode in two figures', imdb: 'IMDb ID', tmdb: 'TMDB ID' }[f] || '', onclick: () => { input.setRangeText(`{${f}}`, input.selectionStart, input.selectionEnd, 'end'); input.focus(); input.oninput(); } }, `{${f}}`)));
  show(); look(); return { input, look, node: el('div', { className: 'format' }, pick, input, chips, out) };
}
export const TV_FORMATS = [['Show (Year) \\ Season 1 \\ Show - S01E02 - Title', '{show} ({year})\\Season {season}\\{show} - S{ss}E{ee} - {title}'], ['The same, with Season 01', '{show} ({year})\\Season {ss}\\{show} - S{ss}E{ee} - {title}'],
  ['Short file names: 1x02 - Title', '{show} ({year})\\Season {season}\\{season}x{ee} - {title}'], ['No season folders', '{show} ({year})\\{show} - S{ss}E{ee} - {title}'], ['Plex, with TMDB ID', '{show} ({year}) {tmdb-{tmdb}}\\Season {ss}\\{show} ({year}) - S{ss}E{ee} - {title}']];
export const FILM_FORMATS = [['Keep the names they have', ''], ['Title (Year)', '{title} ({year})'], ['A folder for each film', '{title} ({year})\\{title} ({year})'], ['Plex, with IMDb ID', '{title} ({year}) {imdb-{imdb}}\\{title} ({year}) {imdb-{imdb}}'], ['Jellyfin, with IMDb ID', '{title} ({year}) [imdbid-{imdb}]\\{title} ({year}) [imdbid-{imdb}]']];
export const credit = () => el('p', { className: 'credit' }, 'This product uses the TMDB API but is not endorsed or certified by TMDB.');

export function layout(what, tools) {
  document.querySelector('main').append(
    el('div', { id: 'side' }, el('div', {}, el('input', { id: 'filter', type: 'search', placeholder: `Filter your ${what}`, 'aria-label': `Filter your ${what}` })), el('ul', { id: 'list' })), el('div', { id: 'detail' }));
  $('tools').append(...tools);
}
