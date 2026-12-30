"""The Films side: finds each film on TMDB, writes its title, year, director and IMDb ID into the file, and names the file if a format is set."""
import json, os, queue, re, secrets, threading, time
from concurrent.futures import ThreadPoolExecutor
import filetags as F, filmmatch as M, tvsort as T
from common import PARTIAL, VIDEO, Watch, bring_in, companions, discard, has_bin, load, prune, reveal, save, stamp, tally, walk
from formats import clean, fill
from tmdb import BadKey

WRITERS = 3
SLIM = ('id', 'title', 'original', 'year', 'mins', 'votes', 'director', 'imdb', 'poster', 'english')


def full(t): return bool(t['title'] and t['year'] and t['director'] and re.fullmatch(r'tt\d{7,}', t['imdb']) and not t['comment'])


class Films:
    def __init__(self, root, data, db, on_bad_key, form='', tell=lambda text: None):
        self.root, self.data, self.db, self.on_bad_key = root, data, db, on_bad_key; bring_in(os.path.join(root, '_FilmTags'), data, ('state.json', 'choices.json', 'old-tags-backup.jsonl'))
        self.STATE, self.CHOICES, self.BACKUP = (os.path.join(data, n) for n in ('state.json', 'choices.json', 'old-tags-backup.jsonl'))
        self.form, self.tell, self.watch, self.RENAMES, self.namelock, self.results = form, tell, Watch(data), os.path.join(data, 'film-renames.jsonl'), threading.Lock(), {}
        self.lock, self.savelock = threading.RLock(), threading.Lock()
        self.state, self.choices = load(self.STATE), load(self.CHOICES)          # state: what was read from each file, its film, and what we wrote
        self.items, self.rev, self.busy, self.message, self.covers = {}, 0, None, '', None
        self.queue, self.batch, self.saved, self.active, self.closing = queue.Queue(), {'done': 0, 'total': 0, 'failed': 0}, 0, 0, False
        for _ in range(WRITERS): threading.Thread(target=self.writer, daemon=True).start()

    # ---- background jobs (one at a time)
    def progress(self, label, done, total):
        if self.closing: raise InterruptedError
        self.busy = {'label': label, 'done': done, 'total': total}

    def start(self, label, job):
        with self.lock:
            if self.busy: return False
            self.message = ''; self.progress(label, 0, 0)

        def run():
            try: job()
            except InterruptedError: pass
            except BadKey: self.on_bad_key()
            except OSError as e: self.message = f'{self.root} could not be read. Check that the drive is connected, then rescan. ({e.strerror or e})'
            except Exception as e: self.message = f'{label} stopped: {e}'
            finally: self.busy = None; self.save_state(True)
            if not self.covers: threading.Thread(target=self.fetch_covers, daemon=True).start()
        threading.Thread(target=run, daemon=True).start(); return True

    def scan(self):
        listed, _ = walk(self.root, F.EXTS); found = {k: (os.path.join(self.root, k), s) for k, s in listed.items()}
        with self.lock:
            for k in set(self.items) - set(found): self.items[k] = {'key': k, 'gone': True, 'rev': self.bump()}
        todo = []
        for k, (p, s) in found.items():
            old = self.state.get(k)
            if not (old and old['stamp'] == s and 'kind' in old): todo.append((k, p, s))
        self.progress('Reading new and changed films', 0, len(todo)); count = [0]

        def read(t):
            k, p, s = t
            try: new = {'stamp': s, **F.probe(p)}
            except Exception as e: new = {'stamp': s, 'bad': str(e)}
            with self.lock:
                self.state[k] = new; count[0] += 1; self.progress('Reading new and changed films', count[0], len(todo))
        with ThreadPoolExecutor(8) as ex: list(ex.map(read, todo))
        with self.lock:
            for k in set(self.state) - set(found): del self.state[k]
        self.match_all()

    def match_all(self):
        todo = []
        for k in sorted(self.state, key=str.lower):
            self.evaluate(k)
            if self.items[k]['status'] in ('waiting', 'review', 'ready', 'avi') and not self.choices.get(k, {}).get('none'): todo.append(k)
        if not self.db: return
        count, lost = [0], []; self.progress('Matching films on TMDB', 0, len(todo))

        def one(k):
            if lost: return
            try: self.look_up(k); self.evaluate(k)
            except BadKey: raise
            except InterruptedError: raise
            except RuntimeError as e: lost.append(str(e))
            with self.lock: count[0] += 1; self.progress('Matching films on TMDB', count[0], len(todo))
        with ThreadPoolExecutor(6) as ex: list(ex.map(one, todo))
        if lost: self.message = lost[0] + ', then rescan.'

    def fetch_covers(self):
        """Films that were tagged before still deserve a cover and links."""
        todo = [k for k, i in list(self.items.items()) if not i.get('gone') and not i.get('film') and i.get('have', {}).get('imdb')]
        if not self.db or not todo: return
        n = [0]; self.covers = [0, len(todo)]

        def one(k):
            if self.closing or not self.db: return
            try:
                f = M.by_imdb(self.db, self.items[k]['have']['imdb'])
                with self.lock:
                    if f and k in self.state and not self.state[k].get('film'): self.state[k]['film'] = {a: f.get(a) for a in SLIM if a in f}; self.items[k]['film'] = self.card(self.state[k]['film']); self.items[k]['rev'] = self.bump()
            except (RuntimeError, KeyError): pass
            with self.lock: n[0] += 1; self.covers = [n[0], len(todo)]
        with ThreadPoolExecutor(8) as ex: list(ex.map(one, todo))
        self.covers = None; self.save_state(True)

    # ---- working out what each film needs
    def bump(self): self.rev += 1; return self.rev

    def card(self, f): return f and {a: f.get(a) for a in ('id', 'title', 'year', 'poster', 'imdb')}

    def look_up(self, k):
        """Ask TMDB which film this is. Slow, so never called with the lock held."""
        st = self.state[k]; c = self.choices.get(k, {}); title, year = F.parse_name(os.path.splitext(os.path.basename(k))[0]); why = ''
        tt = c.get('imdb') or (not c.get('id') and (re.search(r'tt\d{7,}', F.current(st['kind'], st['tags'])['imdb']) or [None])[0]) if 'kind' in st else None
        if 'kind' not in st: return
        if c.get('id'): f = M.film(self.db, c['id'])
        elif tt: g = M.by_imdb(self.db, tt); f = g and M.film(self.db, g['id']); why = '' if f else f'{tt} is not on TMDB'; f = f and {**f, 'imdb': tt}
        else: f, why, _ = M.auto(self.db, title, year, st['secs'])
        with self.lock:
            st['why'] = why; st['film'] = {a: f.get(a) for a in SLIM} if f else None

    def evaluate(self, k, err=''):
        with self.lock:
            st = self.state[k]; title, year = F.parse_name(os.path.splitext(os.path.basename(k))[0]); f = st.get('film'); c = self.choices.get(k, {})
            it = {'key': k, 'title': title, 'year': year, 'kind': st.get('kind', ''), 'mins': round(st.get('secs', 0) / 60), 'want': None, 'reason': '', 'err': err or st.get('bad', ''), 'film': self.card(f), 'move': None, 'note': '',
                  'edited': bool(c.get('edit')), 'keep': bool(c.get('keep')), 'renamed': bool(c.get('renamed'))}
            if 'kind' not in st: it.update(status='problem', have={})
            else:
                have = it['have'] = F.current(st['kind'], st['tags'])
                if st['kind'] == '.avi':
                    junk = bool(have['title'].strip() or have['comment'])
                    it.update(status='ready' if junk else 'avi', want={**have, 'title': '', 'comment': ''} if junk else None, reason='AVI files cannot hold these tags')
                else: self.evaluate_film(k, st, it, have, title, year, f)
                self.evaluate_name(k, st, it, c, title, year, f)
                if self.form and full(have) and it['status'] != 'review': it.update(title=have['title'], year=have['year'])      # the file name may no longer say it plainly
                if err: it['status'] = 'problem'
            it['rev'] = self.bump(); self.items[k] = it

    def evaluate_name(self, k, st, it, c, title, year, f):
        """Decide what the file should be called: a name typed by hand, else the format, else what it is called now."""
        folder, ext = os.path.dirname(k), os.path.splitext(k)[1]; own = clean((c.get('edit') or {}).get('name') or '')
        if own: new = os.path.join(folder, own + ext)
        elif not self.form or c.get('keep') or it['status'] not in ('ready', 'done', 'avi'): return
        else:
            if st['kind'] == '.avi':
                if not f or 'english' not in f: return
                t = M.tags(f, title, year)
            else: t = it['want'] or it['have']
            if not t['title']: return
            v = {**t, 'tmdb': f['id'].split('/')[1] if f and re.fullmatch(r'movie/\d+', f['id']) else ''}; *dirs, name = (fill(p, v) for p in self.form.split('\\')); dirs = [d for d in dirs if d]; here = folder.split(os.sep) if folder else []
            for n, d in enumerate(reversed(dirs)):               # a film already in its own folder has that folder renamed, not another one put inside it
                if here and (here[-1].lower() == d.lower() or not n and self.own_folder(here[-1], k, t['title'])): here.pop()
            if not name: return
            new = os.path.join(*here, *dirs, name + ext)
        if new == k: return
        if len(self.root) + len(new) > 250: it['note'] = 'The new name would be too long for Windows, so this film keeps its own'; return
        if os.path.normcase(new) != os.path.normcase(k) and os.path.exists(os.path.join(self.root, new)): it['note'] = f'Another file is already called “{new}”, so this one keeps its name'; return
        it['move'] = new
        if it['status'] in ('done', 'avi'): it['status'] = 'ready'

    def own_folder(self, name, k, title): return name.lower() == os.path.splitext(os.path.basename(k))[0].lower() or F.norm(F.parse_name(name)[0]) == F.norm(title)

    def evaluate_film(self, k, st, it, have, title, year, f):
        plain = {'title': title, 'comment': '', 'year': year or '', 'director': '', 'imdb': ''}; c = self.choices.get(k, {}); ours = st.get('written') == have
        if c.get('edit') and 'title' in c['edit']:
            want = {'comment': '', **{a: c['edit'][a] for a in ('title', 'year', 'director', 'imdb')}}; return it.update(status='done' if want == have else 'ready', want=want, reason='Edited by you')
        if c.get('none'): return it.update(status='done' if have == plain else 'ready', want=plain, reason='Marked as not on TMDB', film=None)
        if (ours and have['imdb'] or full(have)) and not c.get('id') and c.get('imdb', have['imdb']) == have['imdb'] or ours and c.get('id') and c['id'] == st.get('wrote'): return it.update(status='done', want=have)
        if f and 'english' in f:
            want = M.tags(f, title, year); return it.update(status='done' if want == have or ours and st.get('wrote') == f['id'] else 'ready', want=want)
        if 'why' not in st: return it.update(status='waiting', reason='Not looked up yet')
        # still needs a person to pick the film, but junk tags can be replaced in the meantime
        junk = have['comment'] or (have['title'].strip() and have['title'] != title)
        it.update(status='review', reason=st['why'], want={**plain, 'year': year or have['year'], 'imdb': have['imdb'], 'director': have['director']} if junk else None)

    # ---- writing
    def enqueue(self, keys):
        with self.lock:
            if not self.batch['total'] or self.batch['done'] >= self.batch['total']: self.batch = {'done': 0, 'total': 0, 'failed': 0}
            for k in keys:
                it = self.items.get(k)
                if it and not it.get('gone') and not it.get('queued') and (it.get('want') and it['want'] != it['have'] or it.get('move')):
                    it['queued'] = True; it['rev'] = self.bump(); self.batch['total'] += 1; self.queue.put(k)

    def stop(self):
        while True:
            try: k = self.queue.get_nowait()
            except queue.Empty: return
            with self.lock:
                self.batch['total'] -= 1; self.items[k]['queued'] = False; self.items[k]['rev'] = self.bump()

    def writer(self):
        while True:
            k = first = self.queue.get(); err = ''
            with self.lock: self.active += 1; it = self.items[k]; want, move = it.get('want') and dict(it['want']), it.get('move'); film = (self.state[k].get('film') or {}).get('id')
            try:
                if want and want != it['have']:
                    p = os.path.join(self.root, k)
                    with self.savelock, open(self.BACKUP, 'a', encoding='utf-8') as f:
                        f.write(json.dumps({'when': time.strftime('%Y-%m-%d %H:%M'), 'file': k, 'old_tags': self.state[k]['tags']}, ensure_ascii=False) + '\n')
                    after = F.apply(p, want); old = self.state[k]
                    with self.lock: self.state[k] = {'stamp': stamp(p), 'written': want, 'wrote': film, **{a: old[a] for a in ('film', 'why') if a in old}, **after}
                    self.watch.note(k, self.state[k]['stamp'])
                if move: self.rename(k, move); k = move
            except FileExistsError as e: err = f'{e}, so this file kept its name'
            except PermissionError: err = 'The file is in use or read-only. Close anything playing it, then try again.'
            except FileNotFoundError: err = 'The file has been moved or renamed. Rescan to pick it up.'
            except Exception as e: err = str(e)
            try:
                with self.lock:
                    if k in self.state: self.evaluate(k, err)
            except Exception as e: err = err or str(e); self.items[k].update(queued=False, status='problem', err=err, rev=self.bump())
            with self.lock: self.batch['done'] += 1; self.batch['failed'] += bool(err); self.results[first] = err
            self.save_state()
            with self.lock: self.active -= 1

    def rename(self, k, new):
        """Give a film its new name, along with its subtitles and, if it has one, its own folder. Never replaces anything."""
        with self.namelock:
            a, b = os.path.join(self.root, k), os.path.join(self.root, new); da, db = os.path.dirname(a), os.path.dirname(b); files = [os.path.basename(p) for p in companions(a)]; steps, at = [], da
            if da != db and da != self.root and os.path.dirname(da) == os.path.dirname(db) and (not os.path.exists(db) or os.path.normcase(da) == os.path.normcase(db)) and len(walk(self.root, VIDEO, os.path.dirname(k))[0]) == 1:
                steps.append(['move', da, db]); at = db              # the folder is only for this film: rename it, extras and all
            else:
                d, made = db, []
                while len(d) > len(self.root) and not os.path.isdir(d): made.append(['mkdir', d]); d = os.path.dirname(d)
                steps += reversed(made)
            old, stem = os.path.splitext(os.path.basename(a))[0], os.path.splitext(os.path.basename(b))[0]
            steps += [['move', os.path.join(at, f), os.path.join(db, stem + f[len(old):])] for f in files if os.path.join(at, f) != os.path.join(db, stem + f[len(old):])]
            if at != db: steps += [['rmdir', at]]
            rid = secrets.token_hex(6)

            def log(done):
                with open(self.RENAMES, 'a', encoding='utf-8') as f: f.write(json.dumps({'id': rid, 'when': time.strftime('%Y-%m-%d %H:%M'), 'from': k, 'to': new, 'steps': done}, ensure_ascii=False) + '\n')
            T.do(steps, log); self.moved(k, new, {'renamed': rid})

    def moved(self, k, new, extra=None):
        """The film at k is now at new: carry over everything known about it."""
        with self.lock:
            st = self.state.pop(k); self.state[new] = {**st, 'stamp': stamp(os.path.join(self.root, new))}; c = {**self.choices.pop(k, {}), **(extra or {})}
            if c.get('renamed') is None: c.pop('renamed', None)
            if st.get('kind') == '.avi' and st.get('film'): c.setdefault('id', st['film']['id'])           # an AVI cannot remember its film itself
            if c: self.choices[new] = c
            self.items[k] = {'key': k, 'gone': True, 'now': new, 'rev': self.bump()}; save(self.CHOICES, json.dumps(self.choices, ensure_ascii=False))
        self.watch.drop(k); self.watch.note(new, self.state[new]['stamp']); self.watch.save()

    def undo_name(self, k):
        rid = self.choices.get(k, {}).get('renamed'); r = None
        if rid:
            with open(self.RENAMES, encoding='utf-8') as f: r = next((x for x in map(json.loads, f) if x['id'] == rid), None)
        if not r: raise ValueError('There is no rename to undo for this film')
        with self.namelock:
            if T.undo(r['steps']) or not os.path.exists(os.path.join(self.root, r['from'])): raise ValueError('Its old name could not be put back, because files were moved or are in use. Rescan to see where things are')
            with self.lock:
                e = self.choices[k].get('edit')
                if e: e.pop('name', None)
            self.moved(k, r['from'], {'renamed': None, 'keep': True})
        self.evaluate(r['from']); return r['from']

    def edit(self, k, b):
        """Tags and a file name typed in by hand."""
        get = lambda a: re.sub(r'\s+', ' ', str(b.get(a) or '')).strip()[:300]; e = {a: get(a) for a in ('title', 'year', 'director', 'imdb')}; name = get('name'); avi = self.items[k]['kind'] == '.avi'
        if name.lower().endswith(os.path.splitext(k)[1].lower()): name = name[:-len(os.path.splitext(k)[1])]
        if name and not clean(name): raise ValueError('That file name has no usable letters')
        if not avi:
            if not e['title']: raise ValueError('Give the film a title')
            if e['year'] and not re.fullmatch(r'(18|19|20)\d\d', e['year']): raise ValueError('The year needs four figures, such as 1995')
            m = re.search(r'tt\d{7,}', e['imdb'])
            if e['imdb'] and not m: raise ValueError('An IMDb ID looks like tt0113277')
            e['imdb'] = m[0] if m else ''
        else: e = {}
        same = clean(name) == os.path.splitext(os.path.basename(k))[0]
        if name and not same: e['name'] = name
        with self.lock:
            c = {a: v for a, v in self.choices.get(k, {}).items() if a not in ('edit', 'none', 'keep')}
            if name and same and self.form: c['keep'] = True         # its present name, typed on purpose
            if e.get('imdb') and e['imdb'] != ((self.state[k].get('film') or {}).get('imdb')): c.pop('id', None); c['imdb'] = e['imdb']
            self.choices[k] = {**c, 'edit': e}; save(self.CHOICES, json.dumps(self.choices, ensure_ascii=False))
        if c.get('imdb') and self.db:
            try: self.look_up(k)                                     # for its cover and links
            except RuntimeError: pass
        self.evaluate(k); self.enqueue([k])

    # ---- deleting
    def doomed(self, k):
        p = os.path.join(self.root, k); files = companions(p); d = os.path.dirname(p)
        return files, {**tally(files, d), 'forever': not has_bin(p), 'left': 0 if d == self.root else sum(e.path not in files for e in os.scandir(d))}

    def delete(self, k, b):
        if self.items[k].get('queued'): raise ValueError('This film is being tagged. Try again in a moment')
        files, now = self.doomed(k)
        if any(b.get(a) != now[a] for a in ('sum', 'forever')): raise ValueError('These files changed since you were asked. Look again, then delete')
        discard(files); prune(os.path.dirname(files[0]), self.root); self.watch.drop(k); self.watch.save()
        with self.lock:
            self.state.pop(k, None); self.items[k] = {'key': k, 'gone': True, 'rev': self.bump()}
            if self.choices.pop(k, None) is not None: save(self.CHOICES, json.dumps(self.choices, ensure_ascii=False))
        self.save_state(True)

    # ---- settings that can change while running
    def reformat(self, form):
        self.form = form

        def job():
            for k in list(self.state):
                with self.lock:
                    if k in self.state: self.evaluate(k)

        def wait():
            while not self.closing and not self.start('Working out names', job): time.sleep(.3)
        threading.Thread(target=wait, daemon=True).start()

    # ---- watching for new films
    def begin(self):
        found, whole = walk(self.root, F.EXTS)
        if whole: self.watch.begin(found)

    def tick(self):
        if not self.watch.on() or self.busy or self.closing or self.working(): return
        rev = self.rev; listed, whole = walk(self.root, F.EXTS | PARTIAL); found = {k: s for k, s in listed.items() if os.path.splitext(k)[1].lower() in F.EXTS}
        if rev != self.rev or self.busy or self.working(): return     # something changed meanwhile: look again next time
        ready, waiting, moved = self.watch.look(self.root, found, whole)
        ready = [k for k in ready if not any(k + x in listed for x in PARTIAL)]
        for a, b in moved.items():
            if a in self.state: self.moved(a, b, {'renamed': None}); self.evaluate(b)
        if whole and found:
            with self.lock:
                for k in [k for k, i in self.items.items() if not i.get('gone') and k not in found]: self.state.pop(k, None); self.items[k] = {'key': k, 'gone': True, 'rev': self.bump()}
        if ready and self.db: self.start('Looking at new films', lambda: self.arrive(ready, found))
        self.watch.save()

    def arrive(self, keys, found):
        """New films: tag the ones that match clearly, and leave the rest for a person."""
        go, unsure, bad = [], [], []
        for n, k in enumerate(keys):
            self.progress('Looking at new films', n, len(keys))
            try:
                if self.state.get(k, {}).get('stamp') != found[k] or 'kind' not in self.state[k]:
                    try: new = {'stamp': found[k], **F.probe(os.path.join(self.root, k))}
                    except Exception as e: new = {'stamp': found[k], 'bad': str(e)}
                    with self.lock: self.state[k] = new
                self.evaluate(k)
                if self.items[k]['status'] == 'problem': self.watch.tried[k] = found[k]; bad.append(k); continue
                if not self.choices.get(k, {}).get('none') and not full(self.items[k]['have']): self.look_up(k); self.evaluate(k)
            except BadKey: raise
            except RuntimeError as e: self.message = f'{e}. New films will be tried again.'; continue            # not marked as seen, so it is tried again
            self.watch.note(k, found[k]); s = self.items[k]['status']; (go if s == 'ready' else unsure if s == 'review' else []).append(k)
        self.watch.save(); self.enqueue(go)
        while any(self.items[k].get('queued') for k in go) and not self.closing: time.sleep(.2)
        good = [k for k in go if self.results.get(k) == '']; bad += [k for k in go if self.results.get(k)]; self.results.clear()
        name = lambda ks: f'“{F.parse_name(os.path.splitext(os.path.basename(ks[0]))[0])[0]}”' if len(ks) == 1 else f'{len(ks)} new films'
        text = '. '.join(filter(None, (good and f'Tagged {name(good)}', unsure and f'{name(unsure)} need{"s" if len(unsure) == 1 else ""} a match from you', bad and f'{name(bad)} could not be tagged')))
        if text: self.tell(text)

    def save_state(self, force=False):
        with self.savelock:
            if force or time.time() - self.saved > 5 or self.batch['done'] >= self.batch['total']:
                with self.lock: snap = json.dumps(self.state, ensure_ascii=False)
                try: save(self.STATE, snap); self.saved = time.time(); self.watch.save()
                except OSError as e: self.message = f'Could not save progress: {e}'

    def working(self): return 'tagging films' if self.active or self.batch['done'] < self.batch['total'] else ''

    def close(self):
        self.closing = True; self.stop(); end = time.time() + 600
        while self.active and time.time() < end: time.sleep(.1)
        self.save_state(True)

    # ---- what the page asks for
    def view(self, since):
        with self.lock:
            return {'rev': self.rev, 'busy': self.busy, 'message': self.message, 'batch': self.batch, 'root': self.root, 'key': bool(self.db), 'watching': self.watch.on(), 'format': self.form, 'covers': self.covers,
                    'items': [i for i in self.items.values() if i['rev'] > since]}

    def suggest(self, k):
        it = self.items[k]; return [self.choice(f) for f in M.candidates(self.db, it['title'], it['year'], self.state[k].get('secs'), wide=True)] if self.db else []

    def choice(self, f): return {a: f.get(a) for a in ('id', 'title', 'original', 'year', 'mins', 'votes', 'director', 'imdb', 'poster', 'about')}

    def search(self, q):
        if not self.db or not q.strip(): return []
        m = re.search(r'tt\d{7,}', q)
        if m: g = M.by_imdb(self.db, m[0]); ids = [g['id']] if g else []
        elif m := re.search(r'themoviedb\.org/(movie|tv)/(\d+)[^/]*(/season/\d+/episode/\d+)?', q): ids = [f'{m[1]}/{m[2]}{m[3] or ""}']
        else:
            m = re.match(r'^(.*\S)\s*\(?\b((?:18|19|20)\d\d)\)?$', q.strip())
            r = (M.search(self.db, m[1], int(m[2])) if m else []) + M.search(self.db, q, kind='multi'); ids = list(dict.fromkeys(f['id'] for f in r))[:10]
        return [self.choice(f) for f in M.POOL.map(lambda i: M.film(self.db, i), ids) if f]

    def choose(self, k, choice):
        with self.lock:
            if self.items[k].get('queued'): return
            old = self.choices.get(k); self.choices[k] = {**{a: old[a] for a in ('keep', 'renamed') if a in (old or {})}, **choice}
        try:
            if not choice.get('none'): self.look_up(k)
        except Exception:
            with self.lock: self.choices.pop(k) if old is None else self.choices.__setitem__(k, old)
            raise
        with self.lock: save(self.CHOICES, json.dumps(self.choices, ensure_ascii=False))
        self.evaluate(k); self.enqueue([k])

    def get(self, path, q):
        if path == 'state': return self.view(int(q.get('since', 0)))
        if path == 'doomed': return self.doomed(self.there(q['key']))[1]
        if path == 'suggest': return self.suggest(q['key'])
        if path == 'search': return self.search(q.get('q', ''))
        raise KeyError(path)

    def there(self, k):
        if k not in self.items or self.items[k].get('gone'): raise ValueError('That film is no longer in the folder. Rescan')
        return k

    def post(self, path, b):
        k = b.get('key')
        if k is not None: self.there(k)
        if path in ('edit', 'auto', 'undo-name', 'delete') and (self.busy or self.items[k].get('queued')): raise ValueError('Wait for the current job to finish')
        if path == 'choose':
            if not M.ID.fullmatch(str(b['id'])): raise ValueError('That is not a TMDB film')
            self.choose(k, {'id': b['id']})
        elif path == 'none': self.choose(k, {'none': True})
        elif path == 'retry': self.evaluate(k); self.enqueue([k])
        elif path == 'tag-ready': self.enqueue([i['key'] for i in list(self.items.values()) if i.get('status') == 'ready' or (i.get('status') == 'review' and i.get('want'))])
        elif path == 'stop': self.stop()
        elif path == 'reveal': reveal(os.path.join(self.root, k))
        elif path == 'delete': self.delete(k, b)
        elif path == 'edit': self.edit(k, b)
        elif path == 'undo-name': return {'ok': True, 'key': self.undo_name(k)}
        elif path == 'auto':                                         # forget what was typed or kept, and go by TMDB and the format again
            with self.lock:
                c = self.choices.setdefault(k, {}); st = self.state[k]; typed = c.pop('edit', None)
                for a in ('keep', 'imdb'): c.pop(a, None)
                if typed and 'title' in typed and st.get('film'): c['id'] = st['film']['id']; st.pop('written', None)       # replace the typed tags with TMDB's
                save(self.CHOICES, json.dumps(self.choices, ensure_ascii=False))
            if self.db: self.look_up(k)
            self.evaluate(k)
        elif path == 'rescan': return {'ok': self.start('Looking for films', self.scan)}
        else: raise KeyError(path)
        return {'ok': True}
