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
export function ask(head, text, ok) {
  $('askhead').textContent = head; $('asktext').textContent = text; $('askok').textContent = ok; $('ask').returnValue = ''; $('ask').showModal();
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
export const credit = () => el('p', { className: 'credit' }, 'This product uses the TMDB API but is not endorsed or certified by TMDB.');

export function layout(what, tools) {
  document.querySelector('main').append(
    el('div', { id: 'side' }, el('div', {}, el('input', { id: 'filter', type: 'search', placeholder: `Filter your ${what}`, 'aria-label': `Filter your ${what}` })), el('ul', { id: 'list' })), el('div', { id: 'detail' }));
  $('tools').append(...tools);
}
