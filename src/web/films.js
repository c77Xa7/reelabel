import { $, el, n, some, api, ask, askDelete, tool, sheet, box, say, quiet, saying, status, needKey, gone, cover, links, credit, layout } from './base.js';
const films = x => some(x, 'film');
layout('films', [el('button', { id: 'rescan' }, 'Rescan folder'), el('button', { id: 'stop', hidden: true }, 'Stop after current files'), el('button', { id: 'go', className: 'main', hidden: true })]);
const TABS = [['review', 'Needs a match'], ['ready', 'Ready to tag'], ['done', 'Tagged'], ['problem', 'Problems'], ['avi', 'AVI'], ['waiting', 'Not matched yet'], ['all', 'All']];
const items = new Map(); let rev = 0, tab = 'review', picked = null, limit = 200, live = null, drawn = '', moved = false, sig = '';

async function act(path, body = {}) { try { await api('films/' + path, body); quiet(); } catch (e) { say(e.message); } poll(); }

const visible = () => { const q = $('filter').value.trim().toLowerCase(); return [...items.values()].filter(i => (tab === 'all' || i.status === tab) && (!q || i.key.toLowerCase().includes(q) || (i.want?.director || i.have.director || '').toLowerCase().includes(q))).sort((a, b) => a.key.localeCompare(b.key, 'en', { numeric: true })); };
const sub = i => i.queued ? 'Tagging…' : i.err || (i.status === 'review' ? i.reason : i.status === 'avi' ? 'Cannot hold these tags' : i.kind === '.avi' ? 'Old tags to remove' : i.want && i.status === 'ready' && right(i) && i.move ? 'Will be renamed' : i.want ? i.want.director || 'Title and year only' : i.move ? 'Will be renamed' : i.reason);
const right = i => !i.want || Object.keys(i.want).every(k => i.want[k] === i.have[k]);

function drawTop(s) {
  const c = {}; for (const i of items.values()) c[i.status] = (c[i.status] || 0) + 1; c.all = items.size;
  $('tabs').replaceChildren(...TABS.filter(([k]) => ['review', 'ready', 'done', 'all'].includes(k) || c[k]).map(([k, t]) => el('button', { 'aria-pressed': k === tab, onclick: () => { tab = k; moved = true; limit = 200; picked = null; drawAll(); } }, el('span', { className: 'num' }, n(c[k] || 0)), t)));
  const running = s.batch.done < s.batch.total, junk = [...items.values()].filter(i => i.status === 'review' && i.want).length;
  $('go').hidden = !c.ready && !junk || running || !!s.busy; const moves = [...items.values()].filter(i => i.status === 'ready' && i.move).length, verb = moves ? 'Update' : 'Tag';
  $('go').textContent = c.ready ? `${verb} ${films(c.ready)}` : `Clean ${films(junk)}`;
  $('go').onclick = async () => { if (await ask(c.ready ? `${verb} ${films(c.ready)}?` : `Clean ${films(junk)}?`, (c.ready ? 'This writes the title, year, director and IMDb ID into each file and removes old Title and Comment tags.' : '') + (moves ? ` ${films(moves)} will be renamed to match your format. Nothing is overwritten, and you can undo a rename.` : '') + (junk ? ` ${films(junk)} without a match will have junk tags replaced by the title and year from the filename.` : '') + ' A record of the old tags is kept.', c.ready ? `${verb} films` : 'Clean films')) act('tag-ready'); };
  $('stop').hidden = !running; $('rescan').disabled = !!s.busy || running;
  if (saying()) return;
  const b = s.busy;
  if (b) status(b.label + (b.total ? `: ${n(b.done)} of ${n(b.total)}` : '…'), b.done, b.total);
  else if (running) status(`Tagging: ${n(s.batch.done)} of ${n(s.batch.total)}` + (s.batch.failed ? `, ${n(s.batch.failed)} with problems` : ''), s.batch.done, s.batch.total);
  else if (!s.key) needKey(s);
  else if (s.message) status(s.message);
  else if (s.covers) status(`Finding covers and links for films you had already tagged: ${n(s.covers[0])} of ${n(s.covers[1])}`, ...s.covers);
  else status(s.watching ? 'Watching this folder. New films with a clear match are tagged by themselves.' : '');
}

function drawList() {
  const v = visible(), at = $('list').scrollTop;
  if (picked && !items.has(picked)) picked = null;
  $('list').replaceChildren(...[...v.slice(0, limit).map(i => el('li', {}, el('button', { 'aria-current': i.key === picked, onclick: () => pick(i.key) }, cover(i.film?.poster), el('b', {}, i.title), el('span', {}, i.year || '—'), el('small', {}, sub(i))))),
    v.length > limit && el('li', {}, el('button', { id: 'more', onclick: () => { limit += 400; drawList(); } }, `Show more (${n(v.length - limit)} left)`)),
    !v.length && el('li', { className: 'empty' }, $('filter').value ? 'No films match that filter.' : { review: 'Nothing needs a match.', ready: 'Nothing is waiting to be tagged.', done: 'No films tagged yet.' }[tab] || 'No films here.')].filter(Boolean));
  $('list').scrollTop = at;
}

function row(f, it, best) {
  const chips = [], y = f.year ? f.year - it.year : 0, d = f.mins && it.mins ? f.mins - it.mins : null;
  if (it.year && y) chips.push(['off', `${Math.abs(y)} year${Math.abs(y) > 1 ? 's' : ''} ${y > 0 ? 'later' : 'earlier'} than your file`]);
  if (d !== null) chips.push(Math.abs(d) / Math.max(f.mins, it.mins) <= .12 ? ['ok', `${f.mins} min, yours is ${it.mins}`] : ['off', `${f.mins} min, but yours is ${it.mins}`]);
  const kind = f.id.includes('/episode/') ? 'TV episode or play' : f.id.startsWith('tv/') ? 'TV series' : '';
  return el('div', { className: 'film' + (best ? ' best' : '') }, cover(f.poster, 'mid', f.title),
    el('div', {}, el('span', { className: 'num' }, f.year || '—'), ' ', el('b', {}, f.title), f.original && f.original !== f.title && ` (${f.original})`,
      el('p', {}, [f.director || 'Director not listed', kind].filter(Boolean).join(' · ')),
      chips.length > 0 && el('p', {}, ...chips.flatMap(([c, t], i) => [i ? ' · ' : '', el('span', { className: c }, t)])), f.about && el('p', { className: 'about' }, f.about), links(f.id, f.imdb)),
    el('button', { className: best ? 'main' : '', disabled: !!it.queued, onclick: () => choose(it, 'choose', { id: f.id }) }, 'Use and tag'));
}
function choose(it, path, body) {                       // tag this film, then move straight on to the next one
  const v = visible(), at = v.findIndex(i => i.key === it.key), next = v[at + 1] || v[at - 1];
  act(path, { key: it.key, ...body }); if (tab === 'review' && next) pick(next.key);
}

async function pick(k) { picked = k; document.body.classList.add('open'); drawList(); await drawDetail(true); }
async function drawDetail(force) {
  if (!items.has(picked) && innerWidth > 760 && live && !live.busy && visible().length) { picked = visible()[0].key; drawList(); }
  const it = items.get(picked), box = $('detail');
  if (!it) { drawn = ''; document.body.classList.remove('open'); return box.replaceChildren(el('p', { className: 'empty' }, items.size ? 'Choose a film to see its tags and possible matches.' : 'Your films will appear here.')); }
  const now = picked + it.rev; if (!force && drawn === now) return; const same = drawn.startsWith(picked); drawn = now;
  const keep = same && $('q') ? $('q').value : '', names = { title: 'Title', year: 'Year', director: 'Director', imdb: 'IMDb ID', comment: 'Comment' }, w = it.want;
  const found = el('div', { id: 'found' }), f = it.film, lead = el('div', {}, el('h2', {}, it.title + (it.year ? ` (${it.year})` : '')), el('p', { className: 'file' }, it.key + (it.mins ? ` · ${it.mins} min` : '')),
    links(f?.id, f?.imdb || it.have.imdb), el('div', { className: 'tools' }, tool('folder', 'Open folder', () => act('reveal', { key: it.key })), it.kind && tool('edit', 'Edit', () => edit(it), { disabled: !!it.queued }), tool('trash', 'Delete', () => remove(it), { disabled: !!it.queued }))), out = [
    el('button', { id: 'back', onclick: () => { picked = null; drawDetail(); drawList(); } }, 'Back to list'), it.status === 'review' ? lead : el('div', { className: 'lead' }, cover(f?.poster, 'big', it.title), lead)], table = [];
  if (it.err) out.push(el('p', { className: 'why bad' }, it.err), el('div', { className: 'acts' }, el('button', { onclick: () => act('retry', { key: it.key }) }, 'Try again')));
  else if (it.queued) out.push(el('p', { className: 'why' }, 'Tagging this film…'));
  else if (it.status === 'review') out.push(el('p', { className: 'why' }, it.reason + '. Pick the right film below and it will be tagged straight away.'));
  else if (it.status === 'avi') out.push(el('p', { className: 'why' }, 'AVI files have nowhere to store a director or IMDb ID, so this film is left as it is.'));
  if (it.have.title !== undefined) {
    const diff = w && it.status !== 'done';
    table.push(el('h3', {}, diff ? 'Tags now, and after tagging' : 'Tags in the file'), el('div', { className: 'tags' }, ...Object.keys(names).filter(k => k !== 'comment' || it.have.comment).flatMap(k => {
      const a = it.have[k] || '—', b = diff ? w[k] || '—' : ''; return [el('span', { className: 'k' }, names[k]), el('span', { className: diff && a !== b ? 'old' : '' }, a), el('span', { className: a !== b ? 'new' : 'old' }, b)]; })));
  }
  if (it.move) table.push(el('h3', {}, 'File name now, and after'), el('p', { className: 'names' }, el('span', { className: 'was' }, it.key), el('b', {}, it.move)));
  if (it.note) table.push(el('p', { className: 'why' }, it.note + '.'));
  const back = [it.renamed && !it.queued && el('button', { onclick: async () => { try { const r = await api('films/undo-name', { key: it.key }); picked = r.key; quiet(); } catch (e) { say(e.message); } poll(); } }, 'Undo rename'), (it.edited || it.keep) && !it.queued && el('button', { onclick: () => act('auto', { key: it.key }) }, it.edited ? 'Go back to automatic' : 'Use the naming format again')].filter(Boolean);
  if (back.length) table.push(el('div', { className: 'acts' }, ...back));
  if (it.status !== 'review') out.push(...table);
  if (it.status === 'ready' && !it.queued) out.push(el('div', { className: 'acts' }, el('button', { className: 'main', onclick: () => act('retry', { key: it.key }) }, !right(it) ? it.move ? 'Tag and rename this film' : 'Tag this film' : 'Rename this film')));
  if (it.kind && it.kind !== '.avi' && live?.key) {
    const q = el('input', { id: 'q', type: 'search', placeholder: 'Title, title and year, or an IMDb or TMDB link', 'aria-label': 'Search TMDB', value: keep });
    q.oninput = () => { clearTimeout(q.t); q.t = setTimeout(() => look(it, found, q.value), 350); };
    out.push(el('h3', {}, it.status === 'review' ? 'Most likely matches' : 'Wrong film? Pick another'), found, el('h3', {}, 'Search TMDB'), q,
      el('div', { className: 'acts' }, el('button', { disabled: !!it.queued, onclick: () => choose(it, 'none', {}) }, 'Not on TMDB: tag title and year only')));
  }
  if (it.status === 'review') out.push(...table);
  out.push(credit()); box.replaceChildren(...out); if (!same) box.scrollTop = 0;
  if (found.isConnected) look(it, found, keep);
}
function edit(it) {
  const t = it.want || it.have, avi = it.kind === '.avi', stem = it.key.split('\\').pop().replace(/\.[^.]+$/, ''), f = avi ? {} : { title: box('Title', t.title || it.title), year: box('Year', t.year || it.year, { inputMode: 'numeric', maxLength: 4 }), director: box('Director', t.director), imdb: box('IMDb ID', t.imdb, { placeholder: 'tt0113277' }) };
  f.name = box('File name', it.keep || !live.format ? stem : '', { placeholder: live.format ? 'Leave empty to use your naming format' : stem });
  sheet('Edit this film', avi ? 'AVI files cannot hold tags, so only the name can change.' : 'This overwrites the tags in the file straight away. A record of the old ones is kept.', Object.values(f).map(x => x.node), 'Save', async () => { await api('films/edit', { key: it.key, ...Object.fromEntries(Object.entries(f).map(([k, x]) => [k, x.input.value])) }); poll(); });
}
async function remove(it) {
  try { const d = await api('films/doomed?key=' + encodeURIComponent(it.key)); if (!await askDelete(`“${it.title}”`, d)) return; await act('delete', { key: it.key, sum: d.sum, forever: d.forever }); } catch (e) { say(e.message); }
}
async function look(it, found, q) {
  const k = picked; q = q.trim(); found.replaceChildren(el('p', { className: 'empty' }, 'Looking…')); const id = found.ask = {};
  let r; try { r = await api(q ? 'films/search?q=' + encodeURIComponent(q) : 'films/suggest?key=' + encodeURIComponent(k)); } catch (e) { r = e; }
  if (found.ask !== id) return;
  const cur = it.status === 'done' || it.status === 'ready' ? it.film?.id || it.want?.imdb : ''; if (Array.isArray(r) && !q) r = r.filter(f => f.id !== cur && f.imdb !== cur);
  found.replaceChildren(...(Array.isArray(r) ? r.length ? r.map((f, i) => row(f, it, !i && it.status === 'review')) : [el('p', { className: 'empty' }, q ? 'Nothing found. Try fewer words, or paste the film’s IMDb or TMDB link.' : 'No likely matches. Try the search below.')] : [el('p', { className: 'empty' }, r.message)]));
}

function drawAll() { if (live) drawTop(live); drawList(); drawDetail(); }
let timer, polling = false;
async function poll() {
  if (polling) return; polling = true; clearTimeout(timer);
  try {
    const s = await api('films/state?since=' + rev); live = s;
    for (const i of s.items) { if (i.gone && i.now && picked === i.key) picked = i.now; i.gone ? items.delete(i.key) : items.set(i.key, i); } rev = Math.max(rev, s.rev);
    if (!moved && !s.busy) { const has = k => [...items.values()].some(i => i.status === k); tab = (s.key ? ['review', 'ready'] : ['waiting']).find(has) || 'all'; moved = items.size > 0 && s.key; }
    drawTop(s); const now = JSON.stringify([tab, s.key, !!s.busy]); if (s.items.length || sig !== now) { sig = now; drawList(); drawDetail(); }
  } catch (e) { live = null; gone(e); }
  polling = false; timer = setTimeout(poll, live && (live.busy || live.covers || live.batch.done < live.batch.total) ? 700 : 2500);
}
$('filter').oninput = () => { limit = 200; drawList(); };
$('rescan').onclick = () => act('rescan'); $('stop').onclick = () => act('stop');
drawDetail(); poll();
