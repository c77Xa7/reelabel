import { $, el, api, say, credit } from './base.js';
const s = await api('app/settings'), first = !s.films && !s.tv, made = {};
function field(id, title, help, input, extra) { made[id] = input; return el('fieldset', { id: 'f-' + id }, el('label', { htmlFor: input.id = 'i-' + id }, title), el('p', {}, ...[help].flat()), el('div', { className: 'line' }, input, extra), el('p', { className: 'bad', hidden: true, role: 'alert' })); }
const folder = side => { const i = el('input', { value: s[side], placeholder: 'For example D:\\' + (side === 'films' ? 'Films' : 'TV Shows'), spellcheck: false });
  return [i, s.picker && el('button', { type: 'button', onclick: async e => { e.target.disabled = true; try { const r = await api('app/pick', { side }); if (r.path) i.value = r.path; } catch (x) { say(x.message); } e.target.disabled = false; } }, 'Browse…')]; };
const go = el('button', { className: 'main' }, first ? 'Start' : 'Save settings');
const form = el('form', {}, el('h1', {}, first ? 'Set up Reelabel' : 'Settings'),
  first && el('p', {}, 'Reelabel writes the title, year, director and IMDb ID into your films, and gives your TV shows tidy folders and episode names. Choose one folder or both. Nothing changes until you say so.'),
  field('films', 'Film folder', 'Films can sit in it directly or in folders of their own. MKV and MP4 files can be tagged.', ...folder('films')),
  field('tv', 'TV folder', 'The folder that holds one folder for each show.', ...folder('tv')),
  field('key', 'TMDB API key', [s.bad_key ? 'TMDB stopped accepting your saved key. ' : s.key ? 'A key is saved. Paste another only if you want to replace it. ' : 'Free with a TMDB account. It is used to look up titles and covers, and stays on this computer. ',
    el('a', { href: 'https://www.themoviedb.org/settings/api', target: '_blank', rel: 'noreferrer' }, 'Get your key from TMDB')], el('input', { type: 'password', autocomplete: 'off', placeholder: s.key ? 'Saved' : 'Paste your key' })),
  s.old.length > 0 && el('fieldset', { id: 'old' }, el('label', {}, 'Older tools'), el('p', {}, `Your matches, undo history and old tag records are copied to ${s.data}. You can delete:`), el('ul', {}, ...s.old.map(p => el('li', {}, p)))),
  el('div', { className: 'acts' }, go), credit(), el('p', { className: 'credit', style: 'margin-top:4px' }, `Reelabel ${s.version}. MKV tags are written with MKVToolNix, included under the GPL v2.`));
document.querySelector('main').append(form);
form.onsubmit = async e => {
  e.preventDefault(); const show = (id, t) => { const p = document.querySelector(`#f-${id} .bad`); p.textContent = t || ''; p.hidden = !t; }; ['films', 'tv', 'key'].forEach(i => show(i));
  const key = made.key.value.trim();
  if (!made.films.value.trim() && !made.tv.value.trim()) return show('films', 'Choose a film folder, a TV folder, or both.');
  if (!s.key && !key) return show('key', 'Paste your TMDB key to continue.');
  go.disabled = true; go.textContent = 'Checking…';
  try {                                                  // one at a time, so a mistake is shown beside the box it belongs to
    if (key) { await api('app/settings', { key }).catch(x => { show('key', x.message); throw 0; }); s.key = true; made.key.value = ''; }
    await api('app/settings', { films: made.films.value, tv: made.tv.value }).catch(x => { show(made.tv.value.trim() && x.message.includes(made.tv.value.trim().replaceAll('"', '')) ? 'tv' : 'films', x.message); throw 0; });
    location.href = made.films.value.trim() ? '/films' : '/tv';
  } catch (x) { if (x) say(x.message); go.disabled = false; go.textContent = first ? 'Start' : 'Save settings'; }
};
