import { $, el, api, say, credit, formatBox, FILM_FORMATS, TV_FORMATS } from './base.js';
const s = await api('app/settings'), first = !s.films && !s.tv, made = {};
function field(id, title, help, input, extra) { made[id] = input; return el('fieldset', { id: 'f-' + id }, el('label', { htmlFor: input.id = 'i-' + id }, title), el('p', {}, ...[help].flat()), el('div', { className: 'line' }, input, extra), el('p', { className: 'bad', hidden: true, role: 'alert' })); }
const folder = side => { const i = el('input', { value: s[side], placeholder: 'For example D:\\' + (side === 'films' ? 'Films' : 'TV Shows'), spellcheck: false });
  return [i, s.picker && el('button', { type: 'button', onclick: async e => { e.target.disabled = true; try { const r = await api('app/pick', { side }); if (r.path) i.value = r.path; } catch (x) { say(x.message); } e.target.disabled = false; } }, 'Browse…')]; };
const tick = (id, text) => { made[id] = el('input', { type: 'checkbox', checked: !!s[id] }); return el('label', { className: 'tick' }, made[id], text); };
const flat = tick('flat', 'Put shows with only one season straight in the show folder'), names = { films: formatBox('films', s.formats.films, s.fields.films, FILM_FORMATS), tv: formatBox('tv', s.formats.tv, s.fields.tv, TV_FORMATS, () => made.flat.checked) };
made.flat.onchange = names.tv.look; const wide = s.installed && s.tray;
const more = first ? [] : [
  el('fieldset', { id: 'f-films_format' }, el('label', {}, 'Film names'), el('p', {}, 'Pick a format, or write your own from the fields below. A \\ makes a folder. Films that do not match move to “Ready to tag”, and nothing is renamed until you say so.'), names.films.node),
  el('fieldset', { id: 'f-tv_format' }, el('label', {}, 'TV names'), el('p', {}, 'The first folder is the show, then a season folder if you like, then the file. Shows that do not match move to “Ready to sort”. One show can have its own format, on its page.'), names.tv.node, flat),
  el('fieldset', { id: 'f-watch' }, el('label', {}, 'Watch for new files'), el('p', {}, 'New files are handled a few minutes after they finish copying, if the match is clear. Anything doubtful waits for you. Files that are there already are left alone.'),
    tick('films_watch', 'Tag new films in the film folder'), tick('tv_watch', 'Sort new episodes and shows in the TV folder'), el('p', { className: 'gap' }, 'Folders are only watched while Reelabel is running.'), wide && tick('background', 'Keep running beside the clock when I close the window'), wide && tick('startup', 'Start with Windows, out of sight'))];
const go = el('button', { className: 'main' }, first ? 'Start' : 'Save settings');
const form = el('form', {}, el('h1', {}, first ? 'Set up Reelabel' : 'Settings'),
  first && el('p', {}, 'Reelabel writes the title, year, director and IMDb ID into your films, and gives your TV shows tidy folders and episode names. Choose one folder or both. Nothing changes until you say so.'),
  field('films', 'Film folder', 'Films can sit in it directly or in folders of their own. MKV and MP4 files can be tagged.', ...folder('films')),
  field('tv', 'TV folder', 'The folder that holds one folder for each show.', ...folder('tv')),
  field('key', 'TMDB API key', [s.bad_key ? 'TMDB stopped accepting your saved key. ' : s.key ? 'A key is saved. Paste another only if you want to replace it. ' : 'Free with a TMDB account. It is used to look up titles and covers, and stays on this computer. ',
    el('a', { href: 'https://www.themoviedb.org/settings/api', target: '_blank', rel: 'noreferrer' }, 'Get your key from TMDB')], el('input', { type: 'password', autocomplete: 'off', placeholder: s.key ? 'Saved' : 'Paste your key' })),
  ...more, s.old.length > 0 && el('fieldset', { id: 'old' }, el('label', {}, 'Older tools'), el('p', {}, `Your matches, undo history and old tag records are copied to ${s.data}. You can delete:`), el('ul', {}, ...s.old.map(p => el('li', {}, p)))),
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
    if (!first) { const b = {}; for (const k of ['flat', 'films_watch', 'tv_watch', 'background', 'startup']) if (made[k]) b[k] = made[k].checked;
      for (const k of ['films', 'tv']) await api('app/example', { side: k, format: names[k].input.value }).catch(() => { document.getElementById(`f-${k}_format`).scrollIntoView({ block: 'center' }); throw 0; });
      await api('app/settings', { ...b, films_format: names.films.input.value, tv_format: names.tv.input.value }); }
    await api('app/settings', { films: made.films.value, tv: made.tv.value }).catch(x => { show(made.tv.value.trim() && x.message.includes(made.tv.value.trim().replaceAll('"', '')) ? 'tv' : 'films', x.message); throw 0; });
    if (first || made.films.value !== s.films || made.tv.value !== s.tv) return void (location.href = made.films.value.trim() ? '/films' : '/tv');
    say('Settings saved.'); go.disabled = false; go.textContent = 'Save settings';
  } catch (x) { if (x) say(x.message); go.disabled = false; go.textContent = first ? 'Start' : 'Save settings'; }
};
