import { $, el, n, some, api, ask, askDelete, tool, sheet, box, formatBox, TV_FORMATS, say, quiet, saying, status, needKey, gone, cover, links, credit, layout } from './base.js';
layout('shows', [el('button', { id: 'rescan' }, 'Rescan folder'), el('button', { id: 'go', className: 'main', hidden: true })]);
const TABS = [['pick', 'Needs a match'], ['check', 'Check files'], ['ready', 'Ready to sort'], ['sorted', 'Sorted'], ['waiting', 'Not matched yet'], ['all', 'All']];
let shows = new Map(), tab = 'all', picked = null, live = null, moved = false, drawn = '', sig = '', open = null;

async function act(path, body = {}) { let ok = true; try { await api('tv/' + path, body); quiet(); } catch (e) { ok = false; say(e.message); } await poll(); return ok; }

const visible = () => { const q = $('filter').value.trim().toLowerCase(); return [...shows.values()].filter(i => (tab === 'all' || i.status === tab) && (!q || (i.key + ' ' + i.top).toLowerCase().includes(q))).sort((a, b) => a.key.localeCompare(b.key, 'en', { numeric: true })); };
const sub = i => i.err || ({ pick: i.reason, waiting: 'Waiting for TMDB', check: `${some(i.doubt, 'file')} to check`, ready: i.top !== i.key ? 'Becomes ' + i.top : some(i.moves, 'file') + ' to rename', sorted: 'All in order' })[i.status];

function drawTop(s) {
  const c = {}; for (const i of shows.values()) c[i.status] = (c[i.status] || 0) + 1; c.all = shows.size;
  $('tabs').replaceChildren(...TABS.filter(([k]) => k !== 'waiting' && s.key || k === 'all' || c[k]).map(([k, t]) => el('button', { 'aria-pressed': k === tab, onclick: () => { tab = k; moved = true; picked = null; drawAll(); } }, el('span', { className: 'num' }, c[k] || 0), t)));
  $('go').hidden = !c.ready || !!s.busy; $('go').textContent = `Sort ${some(c.ready || 0, 'show')}`;
  $('go').onclick = async () => { if (await ask(`Sort ${some(c.ready, 'show')}?`, 'This renames the folders and episode files of every show under “Ready to sort”. Nothing is overwritten or deleted, and each show can be undone afterwards.', 'Sort shows')) act('sort'); };
  $('rescan').disabled = !!s.busy;
  if (saying()) return;
  const b = s.busy;
  if (b) status(b.label + (b.total ? `: ${b.done} of ${b.total}` : '…'), b.done, b.total);
  else if (!s.key) needKey(s);
  else status(s.message || (s.loose ? `${some(s.loose, 'video')} sit loose in the TV folder, outside any show folder. ${s.watching ? 'They were there before watching started, or it was not clear where they belong.' : 'Reelabel leaves them alone.'}` : s.watching ? 'Watching this folder. New episodes with a clear match are sorted by themselves.' : ''));
}

function drawList() {
  const v = visible(), at = $('list').scrollTop;
  if (picked && !shows.has(picked)) picked = null;
  $('list').replaceChildren(...v.map(i => el('li', {}, el('button', { 'aria-current': i.key === picked, onclick: () => pick(i.key) }, cover(i.poster), el('b', {}, i.key), el('span', {}, i.files), el('small', {}, sub(i))))),
    ...(v.length ? [] : [el('li', { className: 'empty' }, $('filter').value ? 'No shows match that filter.' : { pick: 'Nothing needs a match.', check: 'No files need checking.', ready: 'Nothing is waiting to be sorted.', sorted: 'No shows sorted yet.' }[tab] || 'No shows here.')]));
  $('list').scrollTop = at;
}

function found(i, f, best) {
  const chips = [];
  if (f.count !== undefined) { chips.push([f.cover >= .95 ? 'ok' : 'off', `has ${Math.round(f.cover * 100)}% of your episode numbers`]); if (f.named) chips.push([f.titles >= .6 ? 'ok' : 'off', `${Math.round(f.titles * 100)}% of your titles match`]); }
  return el('div', { className: 'film' + (best ? ' best' : '') }, cover(f.poster, 'mid', f.name),
    el('div', {}, el('span', { className: 'num' }, f.year || '—'), ' ', el('b', {}, f.name), f.original && f.original !== f.name && ` (${f.original})`, (f.land || []).length > 0 && ` · ${f.land.join(', ')}`,
      chips.length > 0 && el('p', {}, ...chips.flatMap(([c, t], n) => [n ? ' · ' : '', el('span', { className: c }, t)])),
      f.about && el('p', { className: 'about' }, f.about), links('tv/' + f.id, f.imdb)),
    el('button', { className: best ? 'main' : '', disabled: !!live?.busy, onclick: async e => { e.target.disabled = true; if (await act('use', { key: i.key, id: f.id })) after(i.key); e.target.disabled = false; } }, 'Use this show'));
}
function after(k) { const s = shows.get(k); if (s && tab !== 'all' && s.status !== tab) tab = s.status; picked = k; drawAll(true); }   // follow the show to its new tab

function fileRow(i, r) {
  const name = p => p.split('\\').pop(), same = r.rel === r.new, flag = r.state !== 'ok', can = r.video && i.show && !i.show.manual || r.set;
  const li = el('li', { className: flag ? 'flag' : '' }, el('div', {},
    !same && el('div', { className: 'was' }, r.rel), el('div', { className: same ? '' : 'now' }, flag ? r.new : name(r.new)),
    r.why && (r.video || !same || flag) && el('div', { className: 'why2' }, r.why)),
    el('div', { className: 'tools' }, can && el('button', { onclick: () => { open = open === r.rel ? null : r.rel; drawDetail(true); }, disabled: !!live?.busy }, open === r.rel ? 'Close' : 'Change'), r.video && i.show && tool('edit', 'Rename this file', () => rename(i, r), { bare: true, disabled: !!live?.busy }), tool('folder', 'Open its folder', () => act('reveal', { key: i.key, rel: r.rel }), { bare: true }), r.video && tool('trash', 'Delete this episode', () => remove(i, r), { bare: true, disabled: !!live?.busy })));
  if (open === r.rel) {
    const s = el('select', { 'aria-label': 'Episode for this file' }, el('option', { value: '' }, 'Loading episodes…')), box = el('div', { className: 'pickep' }, s); li.append(box);
    api('tv/episodes?key=' + encodeURIComponent(i.key)).then(eps => {
      const groups = new Map(); for (const [a, b, t] of eps) { if (!groups.has(a)) groups.set(a, []); groups.get(a).push(el('option', { value: a + ',' + b, selected: r.got && r.got[0] === a && r.got[1][0] === b }, `${b}. ${t}`)); }
      s.replaceChildren(el('option', { value: 'keep', selected: !r.got }, 'Keep its current name'), ...[...groups].map(([a, o]) => el('optgroup', { label: a ? 'Season ' + a : 'Specials' }, ...o)));
      box.append(el('button', { className: 'main', onclick: () => { const v = s.value; open = null; act('episode', { key: i.key, rel: r.rel, to: v === 'keep' ? 'keep' : [+v.split(',')[0], [+v.split(',')[1]]] }); } }, 'Use this'),
        r.set ? el('button', { onclick: () => { open = null; act('episode', { key: i.key, rel: r.rel, to: null }); } }, 'Back to automatic') : '');
    }).catch(e => say(e.message));
  }
  return li;
}

function rename(i, r) {
  const name = p => p.split('\\').pop().replace(/\.[^.]+$/, ''), f = box('File name', r.own || name(r.new), {});
  sheet('Rename this file', 'Leave it empty to use the naming format. The change is made when you sort the show.', [f.node], 'Save name', async () => { await api('tv/rename', { key: i.key, rel: r.rel, name: f.input.value === name(r.new) && !r.own ? '' : f.input.value }); poll(); });
}
async function format(i) {
  const s = await api('app/settings'), f = formatBox('tv', i.format || s.formats.tv, s.fields.tv, TV_FORMATS, () => s.flat);
  sheet('Name format for this show', 'This applies to this show only, in place of the format in Settings. Leave it empty to use the one in Settings.', [f.node], 'Use this format', async () => { await api('tv/format', { key: i.key, format: f.input.value }); poll(); });
}
async function remove(i, r) {
  try {
    const d = await api('tv/doomed?key=' + encodeURIComponent(i.key) + (r ? '&rel=' + encodeURIComponent(r.rel) : '')); if (!await askDelete(r ? 'this episode' : `the whole of “${i.show ? i.show.name : i.key}”`, d)) return;
    await act('delete', { key: i.key, sum: d.sum, forever: d.forever, ...(r ? { rel: r.rel } : {}) }); drawDetail(true);
  } catch (e) { say(e.message); }
}
async function pick(k) { picked = k; open = null; document.body.classList.add('open'); drawList(); await drawDetail(true); }
async function drawDetail(force) {
  if (!shows.has(picked) && innerWidth > 760 && live && !live.busy && visible().length) { picked = visible()[0].key; drawList(); }
  const b = shows.get(picked), box = $('detail');
  if (!b) { drawn = ''; document.body.classList.remove('open'); return box.replaceChildren(el('p', { className: 'empty' }, shows.size ? 'Choose a show to see how its files will be named.' : 'Your shows will appear here.')); }
  const now = picked + '|' + b.rev + !!live?.busy; if (!force && drawn === now) return; const same = drawn.startsWith(picked + '|'); drawn = now;
  let i; try { i = await api('tv/show?key=' + encodeURIComponent(picked)); } catch (e) { return; }
  if (i.key !== picked) return;
  const keep = same && $('q') ? $('q').value : '', at = box.scrollTop, busy = !!live?.busy, sh = i.show, lead = [el('h2', {}, sh ? sh.name + (sh.year ? ` (${sh.year})` : '') : i.key)];
  if (sh) lead.push(i.top === i.key ? el('p', { className: 'file' }, `Folder name is right: ${i.key}`) : el('p', { className: 'move' }, `${i.key} → `, el('b', {}, i.top)));
  else lead.push(el('p', { className: 'file' }, some(i.files, 'video')));
  const tools = el('div', { className: 'tools' }, tool('folder', 'Open folder', () => act('reveal', { key: i.key })), sh && tool('tag', i.format ? 'Name format (own)' : 'Name format', () => format(i), { disabled: busy }), tool('trash', 'Delete show', () => remove(i), { disabled: busy }));
  if (sh && !sh.manual) lead.push(el('p', { className: 'file' }, [sh.original !== sh.name && sh.original, some(sh.seasons, 'season')].filter(Boolean).join(' · ')), links('tv/' + sh.id, sh.imdb));
  lead.push(tools);
  const out = [el('button', { id: 'back', onclick: () => { picked = null; drawDetail(); drawList(); } }, 'Back to list'), sh ? el('div', { className: 'lead' }, cover(sh.poster, 'big', sh.name), el('div', {}, ...lead)) : el('div', {}, ...lead)];
  if (i.err) out.push(el('p', { className: 'why bad' }, i.err));
  if (i.twin) out.push(el('p', { className: 'why bad' }, `“${i.twin}” is the same show. Sorting puts both into one folder.`));
  if (i.status === 'pick') out.push(el('p', { className: 'why' }, i.reason + '. Pick the right show below.'));
  if (i.status === 'waiting') out.push(el('p', { className: 'why' }, 'This show has not been looked up yet.'));
  if (i.status === 'check') out.push(el('p', { className: 'why' }, `${some(i.doubt, 'file')} below ${i.doubt === 1 ? 'is' : 'are'} marked for you to check. Files without a new name stay as they are.`));
  if (sh) {
    const acts = [];
    if (i.moves) acts.push(el('button', { className: 'main', disabled: busy, onclick: async () => { if (i.doubt && !await ask('Sort this show?', `${some(i.doubt, 'file')} still marked to check will be handled as shown. You can undo it afterwards.`, 'Sort this show')) return; act('sort', { key: i.key }); } }, 'Sort this show'));
    else if (i.status === 'check') acts.push(el('button', { className: 'main', disabled: busy, onclick: () => act('sort', { key: i.key }) }, 'Leave these as they are'));
    if (i.undo) acts.push(el('button', { disabled: busy, onclick: async () => { if (await ask('Undo sorting?', 'The folder and files go back to the names they had before.', 'Undo')) act('undo', { key: i.key }); } }, 'Undo sorting'));
    if (acts.length) out.push(el('div', { className: 'acts' }, ...acts));
  }
  const box2 = el('div', { id: 'found' }), search = [];
  if (live?.key) {
    const q = el('input', { id: 'q', type: 'search', placeholder: 'Title, title and year, or an IMDb or TMDB link', 'aria-label': 'Search TMDB', value: keep });
    q.oninput = () => { clearTimeout(q.t); q.t = setTimeout(() => look(i, box2, q.value), 350); };
    search.push(el('h3', {}, sh ? 'Wrong show? Pick another' : 'Most likely matches'), box2, el('h3', {}, 'Search TMDB'), q);
  }
  const mn = el('input', { value: sh?.name || i.name, 'aria-label': 'Show title' }), my = el('input', { value: sh?.year || i.year || '', placeholder: 'Year', inputMode: 'numeric', 'aria-label': 'Release year' });
  search.push(el('h3', {}, 'Not on TMDB? Name it yourself'), el('div', { className: 'pair' }, mn, my, el('button', { disabled: busy, onclick: async () => { if (await act('manual', { key: i.key, name: mn.value, year: my.value })) after(i.key); } }, 'Use this name')));
  const flagged = sh ? i.rows.filter(r => r.state !== 'ok') : [], byName = (a, b) => a.new.localeCompare(b.new, 'en', { numeric: true });
  const groups = new Map(); for (const r of i.rows) { if (flagged.includes(r)) continue; const p = r.new.split('\\'), d = p.slice(0, -1).join(' › '); if (!groups.has(d)) groups.set(d, []); groups.get(d).push(r); }
  const files = [...groups].sort((a, b) => a[0].localeCompare(b[0], 'en', { numeric: true })).flatMap(([d, rs]) => [el('h3', {}, d || 'In the show folder'), el('ul', { className: 'rows' }, ...rs.sort(byName).map(r => fileRow(i, r)))]);
  if (flagged.length) files.unshift(el('h3', { className: 'flag2' }, 'Files to check'), el('ul', { className: 'rows' }, ...flagged.sort(byName).map(r => fileRow(i, r))));
  out.push(...(sh ? [...files, ...search] : [...search, ...files]), credit());
  box.replaceChildren(...out); box.scrollTop = same ? at : 0;
  if (live?.key) look(i, box2, keep);
}
async function look(i, box, q) {
  q = q.trim(); const id = box.ask = {}; let r = (i.found || []).filter(f => f.id !== i.show?.id);
  if (q) { box.replaceChildren(el('p', { className: 'empty' }, 'Looking…')); try { r = await api('tv/search?q=' + encodeURIComponent(q)); } catch (e) { r = e; } }
  if (box.ask !== id) return;
  if (!Array.isArray(r)) return box.replaceChildren(el('p', { className: 'empty' }, r.message));
  box.replaceChildren(...(r.length ? r.map((f, n) => found(i, f, !n && !i.show)) : [el('p', { className: 'empty' }, q ? 'Nothing found. Try fewer words, or paste the show’s TMDB link.' : 'No other likely matches. Try the search below.')]));
}

function drawAll(force) { if (live) drawTop(live); drawList(); drawDetail(force); }
let timer, polling = null;
function poll() { return polling ||= (async () => {
  clearTimeout(timer);
  try {
    const s = await api('tv/state'); live = s; const was = picked && shows.get(picked); shows = new Map(s.shows.map(i => [i.key, i]));
    if (was && !shows.has(picked)) picked = shows.has(was.top) ? was.top : null;                 // sorted: follow it to its new name
    if (!moved && !s.busy && s.key) { tab = ['pick', 'check', 'ready'].find(k => s.shows.some(i => i.status === k)) || 'all'; moved = shows.size > 0; }
    drawTop(s); const now = JSON.stringify([tab, s.rev, !!s.busy]); if (sig !== now) { sig = now; drawList(); drawDetail(); }
  } catch (e) { live = null; gone(e); }
  polling = null; timer = setTimeout(poll, live?.busy ? 700 : 2500);
})(); }
$('filter').oninput = drawList; $('rescan').onclick = () => act('rescan');
drawDetail(); poll();
