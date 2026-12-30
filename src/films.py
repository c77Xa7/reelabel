"""The Films side: finds each film on TMDB and writes its title, year, director and IMDb ID into the file."""
import json, os, queue, re, threading, time
from concurrent.futures import ThreadPoolExecutor
import filetags as F, filmmatch as M
from common import SKIP, bring_in, load, save
from tmdb import BadKey

WRITERS = 3
SLIM = ('id', 'title', 'original', 'year', 'mins', 'votes', 'director', 'imdb', 'poster', 'english')


def stamp(p):
    s = os.stat(p); return [s.st_size, s.st_mtime_ns // 10**9]


def full(t): return bool(t['title'] and t['year'] and t['director'] and re.fullmatch(r'tt\d{7,}', t['imdb']) and not t['comment'])


class Films:
    def __init__(self, root, data, db, on_bad_key):
        self.root, self.data, self.db, self.on_bad_key = root, data, db, on_bad_key; bring_in(os.path.join(root, '_FilmTags'), data, ('state.json', 'choices.json', 'old-tags-backup.jsonl'))
        self.STATE, self.CHOICES, self.BACKUP = (os.path.join(data, n) for n in ('state.json', 'choices.json', 'old-tags-backup.jsonl'))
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
        found, dirs = {}, [self.root]                                # the listing already carries size and date: far quicker over a network than asking per file
        while dirs:
            d = dirs.pop()
            try:
                with os.scandir(d) as it: entries = list(it)
            except OSError:
                if d == self.root: raise                             # the drive is away: stop here instead of treating every film as deleted
                continue
            for e in entries:
                if e.is_dir(follow_symlinks=False):
                    if e.name[0] not in SKIP: dirs.append(e.path)
                elif os.path.splitext(e.name)[1].lower() in F.EXTS:
                    s = e.stat(); found[os.path.relpath(e.path, self.root)] = (e.path, [s.st_size, s.st_mtime_ns // 10**9])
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
            st = self.state[k]; title, year = F.parse_name(os.path.splitext(os.path.basename(k))[0]); f = st.get('film')
            it = {'key': k, 'title': title, 'year': year, 'kind': st.get('kind', ''), 'mins': round(st.get('secs', 0) / 60), 'want': None, 'reason': '', 'err': err or st.get('bad', ''), 'film': self.card(f)}
            if 'kind' not in st: it.update(status='problem', have={})
            else:
                have = it['have'] = F.current(st['kind'], st['tags'])
                if st['kind'] == '.avi':
                    junk = bool(have['title'].strip() or have['comment'])
                    it.update(status='ready' if junk else 'avi', want={**have, 'title': '', 'comment': ''} if junk else None, reason='AVI files cannot hold these tags')
                else: self.evaluate_film(k, st, it, have, title, year, f)
                if err: it['status'] = 'problem'
            it['rev'] = self.bump(); self.items[k] = it

    def evaluate_film(self, k, st, it, have, title, year, f):
        plain = {'title': title, 'comment': '', 'year': year or '', 'director': '', 'imdb': ''}; c = self.choices.get(k, {}); ours = st.get('written') == have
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
                if it and it.get('want') and it['want'] != it['have'] and not it.get('queued'):
                    it['queued'] = True; it['rev'] = self.bump(); self.batch['total'] += 1; self.queue.put(k)

    def stop(self):
        while True:
            try: k = self.queue.get_nowait()
            except queue.Empty: return
            with self.lock:
                self.batch['total'] -= 1; self.items[k]['queued'] = False; self.items[k]['rev'] = self.bump()

    def writer(self):
        while True:
            k = self.queue.get(); err = ''
            with self.lock: self.active += 1; want = dict(self.items[k]['want']); film = (self.state[k].get('film') or {}).get('id')
            try:
                p = os.path.join(self.root, k)
                with self.savelock, open(self.BACKUP, 'a', encoding='utf-8') as f:
                    f.write(json.dumps({'when': time.strftime('%Y-%m-%d %H:%M'), 'file': k, 'old_tags': self.state[k]['tags']}, ensure_ascii=False) + '\n')
                after = F.apply(p, want); old = self.state[k]
                with self.lock: self.state[k] = {'stamp': stamp(p), 'written': want, 'wrote': film, **{a: old[a] for a in ('film', 'why') if a in old}, **after}
            except PermissionError: err = 'The file is in use or read-only. Close anything playing it, then try again.'
            except FileNotFoundError: err = 'The file has been moved or renamed. Rescan to pick it up.'
            except Exception as e: err = str(e)
            try: self.evaluate(k, err)
            except Exception as e: err = err or str(e); self.items[k].update(queued=False, status='problem', err=err, rev=self.bump())
            with self.lock: self.batch['done'] += 1; self.batch['failed'] += bool(err)
            self.save_state()
            with self.lock: self.active -= 1

    def save_state(self, force=False):
        with self.savelock:
            if force or time.time() - self.saved > 5 or self.batch['done'] >= self.batch['total']:
                with self.lock: snap = json.dumps(self.state, ensure_ascii=False)
                try: save(self.STATE, snap); self.saved = time.time()
                except OSError as e: self.message = f'Could not save progress: {e}'

    def working(self): return 'tagging films' if self.active or self.batch['done'] < self.batch['total'] else ''

    def close(self):
        self.closing = True; self.stop(); end = time.time() + 600
        while self.active and time.time() < end: time.sleep(.1)
        self.save_state(True)

    # ---- what the page asks for
    def view(self, since):
        with self.lock:
            return {'rev': self.rev, 'busy': self.busy, 'message': self.message, 'batch': self.batch, 'root': self.root, 'key': bool(self.db), 'covers': self.covers,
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
            old = self.choices.get(k); self.choices[k] = choice
        try:
            if not choice.get('none'): self.look_up(k)
        except Exception:
            with self.lock: self.choices.pop(k) if old is None else self.choices.__setitem__(k, old)
            raise
        with self.lock: save(self.CHOICES, json.dumps(self.choices, ensure_ascii=False))
        self.evaluate(k); self.enqueue([k])

    def get(self, path, q):
        if path == 'state': return self.view(int(q.get('since', 0)))
        if path == 'suggest': return self.suggest(q['key'])
        if path == 'search': return self.search(q.get('q', ''))
        raise KeyError(path)

    def post(self, path, b):
        k = b.get('key')
        if k is not None and (k not in self.items or self.items[k].get('gone')): raise ValueError('That film is no longer in the folder. Rescan')
        if path == 'choose':
            if not M.ID.fullmatch(str(b['id'])): raise ValueError('That is not a TMDB film')
            self.choose(k, {'id': b['id']})
        elif path == 'none': self.choose(k, {'none': True})
        elif path == 'retry': self.evaluate(k); self.enqueue([k])
        elif path == 'tag-ready': self.enqueue([i['key'] for i in list(self.items.values()) if i.get('status') == 'ready' or (i.get('status') == 'review' and i.get('want'))])
        elif path == 'stop': self.stop()
        elif path == 'rescan': return {'ok': self.start('Looking for films', self.scan)}
        else: raise KeyError(path)
        return {'ok': True}
