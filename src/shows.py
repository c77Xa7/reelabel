"""The TV side: matches each show on TMDB and tidies its folder and file names. Every sort can be undone."""
import json, os, re, secrets, threading, time
from concurrent.futures import ThreadPoolExecutor
import tvsort as T
from common import SKIP, bring_in, load, patient, save
from tmdb import BadKey


class Shows:
    def __init__(self, root, data, db, on_bad_key):
        self.data, self.on_bad_key, self.closing = data, on_bad_key, False; bring_in(os.path.join(root, '_TvSorter'), data, ('choices.json', 'undo-log.jsonl'))
        self.STATE, self.UNDO = os.path.join(data, 'choices.json'), os.path.join(data, 'undo-log.jsonl')
        self.root, self.lock, self.work = root, threading.RLock(), threading.Lock()   # work: one job that touches folders at a time
        self.shows, self.choices, self.busy, self.message, self.rev, self.db, self.loose = {}, load(self.STATE), None, '', 0, None, 0
        self.use(db)

    def use(self, db): self.db = db and T.Tv(db)

    def save(self):
        with self.lock: data = json.dumps(self.choices, ensure_ascii=False, indent=1)
        save(self.STATE, data)

    def start(self, label, job):
        with self.lock:
            if self.busy: return False
            self.message, self.busy = '', {'label': label, 'done': 0, 'total': 0}

        def run():
            try:
                with self.work: job()
            except BadKey: self.on_bad_key()
            except InterruptedError: pass
            except PermissionError: self.message = f'{self.root} could not be read. Check that the drive is connected and that you can open it.'
            except FileNotFoundError: self.message = f'{self.root} could not be found. Check that the drive is connected, then rescan.'
            except Exception as e: self.message = str(e)
            finally:
                self.busy = None; self.rev += 1
        threading.Thread(target=run, daemon=True).start(); return True

    # ---- reading and matching
    def folders(self):
        with os.scandir(self.root) as it: es = list(it)
        self.loose = sum(e.is_file() and os.path.splitext(e.name)[1].lower() in T.VIDEO for e in es)
        return [e.name for e in es if e.is_dir(follow_symlinks=False) and e.name[0] not in SKIP]

    def scan(self):
        names = self.folders()
        with ThreadPoolExecutor(8) as ex: files = dict(zip(names, ex.map(lambda n: T.listing(os.path.join(self.root, n)), names)))
        with self.lock:
            self.shows = {n: {'folder': n, 'files': f, 'info': T.read_folder(n, f)} for n, f in files.items()}
            for s in self.shows.values(): self.evaluate(s)
        if self.db: self.match([n for n in names])

    def match(self, names):
        count = [0]; self.busy = {'label': 'Matching shows on TMDB', 'done': 0, 'total': len(names)}

        def one(n):
            if self.closing: return
            s = self.shows[n]
            try: self.look_up(s); s['err'] = ''
            except BadKey: raise
            except Exception as e: s['err'] = str(e)
            with self.lock: self.evaluate(s); count[0] += 1; self.busy = {'label': 'Matching shows on TMDB', 'done': count[0], 'total': len(names)}
        with ThreadPoolExecutor(6) as ex: list(ex.map(one, names))

    def look_up(self, s):
        c = self.choices.get(s['folder'], {}); s['reason'], s['show'] = '', None
        if c.get('manual'): s['show'] = {**c['manual'], 'manual': True, 'eps': {}, 'seasons': len({p['season'] for p in s['info']['parsed'] if p['season']})}
        elif not self.db: s.pop('reason')
        elif c.get('tmdb'):
            s['show'] = self.db.show(c['tmdb'])
            if not s['show']: s['reason'] = 'That show is no longer on TMDB'
        else:
            got, s['reason'], s['found'] = T.find_show(self.db, s['info'])
            if got: s['show'] = self.db.show(got['id'])

    def evaluate(self, s):
        self.rev += 1; s['rev'] = self.rev; c = self.choices.get(s['folder'], {}); s['plan'] = None
        if not s.get('show'): s['status'] = 'pick' if self.db and 'reason' in s else 'waiting'; return
        p = s['plan'] = T.plan(s['folder'], s['files'], s['info'], s['show'], c.get('eps'), len(self.root) + 2); rows = p['rows']
        s['moves'] = sum(r['rel'] != r['new'] for r in rows) + (p['top'] != s['folder'])
        s['doubt'] = sum(r['state'] != 'ok' for r in rows); twin = [o for o, x in self.shows.items() if o != s['folder'] and x.get('plan') and x['plan']['top'].lower() == p['top'].lower()]
        s['twin'] = twin[0] if twin else next((o for o in self.shows if o != s['folder'] and o.lower() == p['top'].lower()), None)
        s['status'] = ('sorted' if not s['doubt'] or c.get('sorted') else 'check') if not s['moves'] else 'check' if s['doubt'] or s['twin'] else 'ready'

    def refresh(self, name):
        """Read one folder again after it changed."""
        f = T.listing(os.path.join(self.root, name)); old = self.shows.get(name, {})
        s = {**{k: old[k] for k in ('reason', 'show', 'found') if k in old}, 'folder': name, 'files': f, 'info': T.read_folder(name, f), 'err': '', 'status': 'waiting', 'plan': None, 'rev': self.rev}
        self.shows[name] = s; return s

    # ---- sorting
    def log(self, rec):
        with open(self.UNDO, 'a', encoding='utf-8') as f: f.write(json.dumps(rec, ensure_ascii=False) + '\n'); f.flush(); os.fsync(f.fileno())

    def sort_one(self, name):
        s = self.shows[name]; p = s['plan']; now = T.listing(os.path.join(self.root, name))
        if now != s['files']:
            s = self.refresh(name); self.look_up(s)
            with self.lock: self.evaluate(s)
            raise RuntimeError('This folder changed since it was read. Check it again, then sort')
        rid = secrets.token_hex(6); steps = T.steps_for(self.root, p); top = p['top']; old_choice = self.choices.get(name)
        if steps:
            self.log({'id': rid, 'what': 'planned', 'folder': name, 'to': top, 'steps': steps})
            T.do(steps, lambda done: self.log({'id': rid, 'what': 'sorted', 'when': time.strftime('%Y-%m-%d %H:%M'), 'folder': name, 'to': top, 'steps': done, 'choice': old_choice}))
        keep = {r['new']: 'keep' for r in p['rows'] if r['rel'] in (old_choice or {}).get('eps', {}) and old_choice['eps'][r['rel']] == 'keep'}
        sh = s['show']; pick = {'manual': {'name': sh['name'], 'year': sh['year']}} if sh.get('manual') else {'tmdb': sh['id']}
        with self.lock:
            self.choices.pop(name, None); before = self.choices.get(top, {})
            self.choices[top] = {**pick, 'sorted': rid if steps else before.get('sorted') or True, 'eps': {**before.get('eps', {}), **keep}}
            if top != name: self.shows.pop(name)
        n = self.refresh(top); n['show'], n['reason'] = sh, ''
        with self.lock: self.evaluate(n)
        try: self.save()
        except OSError: self.message = f'“{top}” was sorted, but the app could not save its notes. Rescan, and check the drive is not full or read-only.'
        if sorted(n['files'].values()) != sorted(now.values()) and not s.get('twin'): raise RuntimeError('CHECK THIS FOLDER: its files do not add up after sorting')
        return top

    def sort(self, names):
        bad = 0
        for i, n in enumerate(names):
            if self.closing: return
            self.busy = {'label': 'Sorting', 'done': i, 'total': len(names)}
            if n not in self.shows: continue
            try: self.sort_one(n)
            except PermissionError: err = 'A file is in use, or the folder is read-only. Close anything playing it, then try again. Nothing was changed.'
            except (OSError, RuntimeError) as e: err = str(e)
            else: continue
            bad += 1
            if n in self.shows:
                with self.lock: self.shows[n]['err'] = err; self.rev += 1; self.shows[n]['rev'] = self.rev
            else: self.message = f'{n}: {err}'
        if bad and not self.message: self.message = f'{bad} show{"s" if bad > 1 else ""} could not be sorted. Open {"them" if bad > 1 else "it"} to see why.'

    def undo_one(self, name):
        rid = self.choices.get(name, {}).get('sorted'); recs = {}
        with open(self.UNDO, encoding='utf-8') as f:
            for line in f: r = json.loads(line); recs[r['id'], r['what']] = r
        r = recs.get((rid, 'sorted'))
        if not r or (rid, 'undone') in recs: raise RuntimeError('There is nothing to undo for this show')
        left = T.undo(r['steps'])
        if left:
            raise RuntimeError(f'{len(left)} of {len(r["steps"])} steps could not be undone, because files were moved or are in use. Rescan to see where things are')
        self.log({'id': rid, 'what': 'undone', 'when': time.strftime('%Y-%m-%d %H:%M')}); back = r['folder']
        with self.lock:
            sh = self.shows[name].get('show'); self.choices.pop(name, None); self.shows.pop(name, None); self.choices[back] = r.get('choice') or ({'tmdb': sh['id']} if sh and sh.get('id') else {})
            if not self.choices[back]: self.choices.pop(back)
        self.save(); names = {back} | ({name} if os.path.isdir(os.path.join(self.root, name)) else set())
        for n in names:
            s = self.refresh(n); self.look_up(s)
            with self.lock: self.evaluate(s)

    # ---- what the page asks for
    def brief(self, s):
        sh = s.get('show'); return {'key': s['folder'], 'rev': s['rev'], 'status': s['status'], 'err': s.get('err', ''), 'files': len(s['info']['parsed']), 'reason': s.get('reason', ''), 'doubt': s.get('doubt', 0) if s['plan'] else 0,
                                    'moves': s.get('moves', 0) if s['plan'] else 0, 'top': s['plan']['top'] if s['plan'] else '', 'poster': sh and sh.get('poster')}

    def view(self):
        with self.lock: return {'busy': self.busy, 'message': self.message, 'rev': self.rev, 'key': bool(self.db), 'root': self.root, 'loose': self.loose, 'shows': [self.brief(s) for s in self.shows.values()]}

    def detail(self, k):
        with self.lock:
            s = self.shows[k]; sh = s.get('show'); c = self.choices.get(k, {}); p = s['plan']
            return {**self.brief(s), 'twin': s.get('twin') if p else None, 'undo': isinstance(c.get('sorted'), str), 'year': s['info']['year'], 'name': s['info']['names'][0] if s['info']['names'] else k,
                    'show': sh and {a: sh.get(a) for a in ('id', 'name', 'original', 'year', 'about', 'manual', 'seasons', 'poster', 'imdb')}, 'found': s.get('found', []),
                    'rows': [{a: r.get(a) for a in ('rel', 'new', 'state', 'why', 'got', 'video')} | {'set': (c.get('eps') or {}).get(r['rel'])} for r in p['rows']] if p else [{'rel': f, 'new': f, 'state': 'ok', 'why': '', 'video': True} for f in sorted(s['files'])]}

    def episodes(self, k):
        with self.lock: sh = self.shows[k].get('show'); return [[a, b, t] for (a, b), t in sorted(sh['eps'].items(), key=lambda x: (x[0][0] == 0, x[0]))] if sh else []

    def rechoose(self, k, choice):
        if self.busy: raise RuntimeError('Wait for the current job to finish')
        with self.work:
            s = self.shows[k]; old = self.choices.get(k)
            with self.lock: self.choices[k] = choice
            try:
                if choice.get('manual') or self.db: self.look_up(s)
            except Exception:
                with self.lock: self.choices.pop(k) if old is None else self.choices.__setitem__(k, old)
                raise
            with self.lock: s['err'] = ''; self.evaluate(s)
            self.save()

    def post(self, path, b):
        k = b.get('key')
        if k is not None and k not in self.shows: raise ValueError('That folder is no longer there. Rescan')
        old = dict(self.choices.get(k, {})) if k else {}
        if path == 'use': self.rechoose(k, {'tmdb': int(b['id'])})
        elif path == 'manual':
            name, year = str(b['name']).strip(), int(b['year']) if str(b.get('year') or '').strip() else None
            if not T.clean(name) or year and not 1900 < year < 2100: raise ValueError('Give a title, and a four-figure year')
            self.rechoose(k, {'manual': {'name': name, 'year': year}})
        elif path == 'episode':
            if b['rel'] not in self.shows[k]['files']: raise ValueError('That file is no longer there. Rescan')
            v = b.get('to'); eps = dict(old.get('eps') or {}); sh = self.shows[k]['show']
            if v is None: eps.pop(b['rel'], None)
            elif v == 'keep': eps[b['rel']] = 'keep'
            else: eps[b['rel']] = [int(v[0]), [int(x) for x in v[1]]]
            if not old.get('manual') and not old.get('tmdb'): old['tmdb'] = sh['id']
            self.rechoose(k, {**old, 'eps': eps})
        elif path == 'sort':
            keys = [k] if k else [n for n, s in self.shows.items() if s['status'] == 'ready']
            return {'ok': self.start('Sorting', lambda: self.sort(sorted(keys, key=str.lower)))}
        elif path == 'undo': return {'ok': self.start('Undoing', lambda: self.undo_one(k))}
        elif path == 'rescan': return {'ok': self.start('Looking for shows', self.scan)}
        else: raise KeyError(path)
        return {'ok': True}

    def search(self, t):
        if not self.db or not t.strip(): return []
        m = re.search(r'themoviedb\.org/tv/(\d+)', t); tt = re.search(r'tt\d{7,}', t)
        if tt: r = (self.db.get('/find/' + tt[0], external_source='imdb_id') or {}).get('tv_results') or []; i = r[0]['id'] if r else None
        if m or tt:
            s = self.db.show(m[1] if m else i) if m or i else None; return [{a: s.get(a) for a in ('id', 'name', 'original', 'year', 'about', 'land', 'poster', 'imdb')}] if s else []
        m = re.match(r'^(.*\S)\s*\(?\b((?:19|20)\d\d)\)?$', t.strip()); r = self.db.search(m[1], int(m[2])) if m else []
        r = (r + [x for x in self.db.search(t) if x['id'] not in {y['id'] for y in r}])[:12]
        with ThreadPoolExecutor(6) as ex: return [{**x, 'imdb': i} for x, i in zip(r, ex.map(lambda x: self.db.imdb(x['id']), r))]

    def working(self): return 'sorting shows' if self.busy and self.busy['label'] in ('Sorting', 'Undoing') else ''

    def close(self):
        self.closing = True
        with self.work: pass                                         # let a show that is being sorted finish

    def get(self, path, q):
        if path == 'state': return self.view()
        if path == 'show': return self.detail(q['key'])
        if path == 'episodes': return self.episodes(q['key'])
        if path == 'search': return self.search(q.get('q', ''))
        raise KeyError(path)
