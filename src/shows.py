"""The TV side: matches each show on TMDB and tidies its folder and file names. Every sort can be undone."""
import json, os, re, secrets, threading, time
from concurrent.futures import ThreadPoolExecutor
import tvsort as T
from common import PARTIAL, Watch, bring_in, companions, contents, discard, has_bin, load, prune, reveal, save, skipped, tally, walk
from formats import check, clean
from tmdb import BadKey


DAY = 86400


class Shows:
    def __init__(self, root, data, db, on_bad_key, form='', tell=lambda text: None, flat=True):
        self.data, self.on_bad_key, self.closing = data, on_bad_key, False; bring_in(os.path.join(root, '_TvSorter'), data, ('choices.json', 'undo-log.jsonl'))
        self.form, self.flat, self.tell, self.watch = form, flat, tell, Watch(data)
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
        return [e.name for e in es if e.is_dir(follow_symlinks=False) and not skipped(e.name)]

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
        p = s['plan'] = T.plan(s['folder'], s['files'], s['info'], s['show'], c.get('eps'), len(self.root) + 2, c.get('format') or self.form, self.flat, c.get('names')); rows = p['rows']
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
        keep.update({r['new']: [r['got'][0], list(r['got'][1])] for r in p['rows'] if r.get('named') and r['got'] and r['video']})      # its name no longer says which episode it is
        sh = s['show']; pick = {'manual': {'name': sh['name'], 'year': sh['year']}} if sh.get('manual') else {'tmdb': sh['id']}
        with self.lock:
            self.choices.pop(name, None); before = self.choices.get(top, {})
            named = {r['new']: os.path.splitext(os.path.basename(r['new']))[0] for r in p['rows'] if r['rel'] in (old_choice or {}).get('names', {})}; form = (old_choice or {}).get('format') or before.get('format')
            self.choices[top] = {**pick, 'sorted': rid if steps else before.get('sorted') or True, 'eps': {**before.get('eps', {}), **keep}, 'names': {**before.get('names', {}), **named}, **({'format': form} if form else {})}
            if top != name: self.shows.pop(name)
        n = self.refresh(top); n['show'], n['reason'] = sh, ''
        with self.lock: self.evaluate(n)
        self.mark(name, top)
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
        gone = []
        with open(self.UNDO, encoding='utf-8') as f:
            for line in f:
                r = json.loads(line)
                if r['what'] == 'deleted': gone += r['files']
                else: recs[r['id'], r['what']] = r
        r = recs.get((rid, 'sorted'))
        if not r or (rid, 'undone') in recs: raise RuntimeError('There is nothing to undo for this show')
        os.listdir(self.root)                                        # if the drive is away, say so instead of finding nothing to undo
        left = T.undo(r['steps'], gone)
        if left:
            raise RuntimeError(f'{len(left)} of {len(r["steps"])} steps could not be undone, because files were moved or are in use. Rescan to see where things are')
        self.log({'id': rid, 'what': 'undone', 'when': time.strftime('%Y-%m-%d %H:%M')}); back = r['folder']
        with self.lock:
            sh = self.shows[name].get('show'); self.choices.pop(name, None); self.shows.pop(name, None); self.choices[back] = r.get('choice') or ({'tmdb': sh['id']} if sh and sh.get('id') else {})
            if not self.choices[back]: self.choices.pop(back)
        self.save(); names = {n for n in (back, name) if os.path.isdir(os.path.join(self.root, n))}
        for n in names:
            s = self.refresh(n); self.look_up(s)
            with self.lock: self.evaluate(s)
        self.mark(name, back, *(os.path.relpath(x[1], self.root) for x in r['steps'] if x[0] == 'move' and os.path.dirname(x[1]) == self.root))

    # ---- deleting
    def doomed(self, k, rel=None):
        """What deleting a show, or one episode with its subtitles, would remove."""
        top = os.path.join(self.root, k)
        if rel is None: files = contents(top); base = top
        else:
            if rel not in self.shows[k]['files']: raise ValueError('That file is no longer there. Rescan')
            files = companions(os.path.join(top, rel)); base = os.path.dirname(files[0])
        return files, {**tally(files, base), 'forever': not has_bin(top)}

    def delete(self, k, b):
        rel = b.get('rel')
        if self.busy: raise RuntimeError('Wait for the current job to finish')
        with self.work:
            files, now = self.doomed(k, rel); top = os.path.join(self.root, k)
            if any(b.get(a) != now[a] for a in ('sum', 'forever')): raise ValueError('These files changed since you were asked. Look again, then delete')
            try:
                if rel is None: discard(files, top)
                else: discard(files); prune(os.path.dirname(files[0]), self.root)
            finally:
                self.log({'id': secrets.token_hex(6), 'what': 'deleted', 'when': time.strftime('%Y-%m-%d %H:%M'), 'folder': k, 'files': [f for f in files if not os.path.exists(f)]})
                if os.path.isdir(top):
                    s = self.refresh(k)
                    with self.lock: self.evaluate(s)
                else:
                    with self.lock: self.shows.pop(k, None); self.choices.pop(k, None); self.rev += 1
                self.save(); self.mark(k)

    # ---- settings that can change while running
    def reformat(self, form, flat):
        self.form, self.flat = form, flat

        def job():
            with self.lock:
                for s in self.shows.values(): self.evaluate(s)

        def wait():
            while not self.closing and not self.start('Working out names', job): time.sleep(.3)
        threading.Thread(target=wait, daemon=True).start()

    # ---- watching for new episodes and shows
    def mark(self, *places):
        """Whatever is in these folders now was put there by Reelabel, or on purpose: none of it counts as new."""
        w = self.watch
        if not w.on(): return
        for k in [k for k in list(w.known) if k.split(os.sep)[0] in places]: w.drop(k)
        for p in places:
            full = os.path.join(self.root, p)
            if os.path.isdir(full):
                for k, s in walk(self.root, T.VIDEO | T.SUBS, p)[0].items(): w.note(k, s)
            elif os.path.isfile(full): s = os.stat(full); w.note(p, [s.st_size, s.st_mtime_ns // 10**9])
        w.save()

    def begin(self):
        found, whole = walk(self.root, T.VIDEO | T.SUBS)
        if whole: self.watch.begin(found)

    def tick(self):
        if not self.watch.on() or self.busy or self.closing: return
        rev = self.rev; listed, whole = walk(self.root, T.VIDEO | T.SUBS | PARTIAL); now = time.time()
        if rev != self.rev or self.busy: return
        part = {k for k in listed if os.path.splitext(k)[1].lower() in PARTIAL}; found = {k: s for k, s in listed.items() if k not in part}
        ready, waiting, moved = self.watch.look(self.root, found, whole); top = lambda k: k.split(os.sep)[0]
        hold = {top(k) for k in waiting if os.sep in k} | {top(k) for k in part if os.sep in k and now - listed[k][1] < DAY}     # wait until the whole folder has arrived
        fresh, loose = {}, [k for k in ready if os.sep not in k and not any(k + x in part for x in PARTIAL)]
        for k in ready:
            if os.sep in k and top(k) not in hold: fresh.setdefault(top(k), set()).add(k.split(os.sep, 1)[1])
        by_hand = {}
        for a, b in moved.items(): by_hand.setdefault(top(b), set()).add(top(a))
        away = [n for n in self.shows if whole and found and not os.path.isdir(os.path.join(self.root, n))]
        if (fresh or loose) and self.db or by_hand or away: self.start('Looking at new episodes', lambda: self.arrive(fresh, loose, by_hand, away))
        self.watch.save()

    def arrive(self, fresh, loose, by_hand, away):
        """New files: sort the ones that match clearly, and leave the rest for a person."""
        good, unsure = [], []
        with self.lock:
            for new, olds in by_hand.items():                        # a folder renamed by hand keeps its match
                for o in olds - {new}:
                    if o in away and new not in self.choices and o in self.choices: self.choices[new] = {a: v for a, v in self.choices[o].items() if a != 'sorted'}
            for n in away: self.shows.pop(n, None); self.choices.pop(n, None); self.rev += 1
        self.db and setattr(self.db, 'days', 1)                      # a new episode may be newer than what was saved from TMDB
        try:
            for n in by_hand:
                if os.path.isdir(os.path.join(self.root, n)) and n not in fresh: s = self.refresh(n); self.look_up(s); self.evaluate_now(s)
            for i, (n, rels) in enumerate(fresh.items()):
                self.busy = {'label': 'Looking at new episodes', 'done': i, 'total': len(fresh)}
                if self.closing: return
                s = self.refresh(n)
                try: self.look_up(s)
                except BadKey: raise
                except RuntimeError as e: s['err'] = str(e); self.evaluate_now(s); continue      # not marked as seen, so it is tried again
                self.evaluate_now(s); name = n
                try:
                    if self.clear(s, rels):
                        if s['moves']: name = self.sort_one(n)
                        good.append(name)
                    else: unsure.append(n)
                except (OSError, RuntimeError) as e: self.shows[n]['err'] = str(e) if not isinstance(e, PermissionError) else 'A file is in use, or the folder is read-only.'; unsure.append(n)
                self.mark(n, name)
            for group in self.groups(loose):
                try: name = self.place(group)
                except BadKey: raise
                except (OSError, RuntimeError) as e:
                    if 'TMDB' in str(e): continue                    # not marked as seen, so it is tried again
                    name = None
                (good if name else unsure).append(name or os.path.splitext(group[0])[0])
                if not name: self.mark(*group)
        finally:
            if self.db: self.db.days = 30
            self.save(); self.rev += 1
        say = lambda ns: f'“{ns[0]}”' if len(ns) == 1 else f'{len(ns)} shows'
        text = '. '.join(filter(None, (good and f'Sorted {say(sorted(set(good)))}', unsure and f'{say(sorted(set(unsure)))} need{"s" if len(set(unsure)) == 1 else ""} a look from you')))
        if text: self.tell(text)

    def evaluate_now(self, s):
        with self.lock: self.evaluate(s)

    def clear(self, s, rels):
        """True when a folder can be sorted unseen: nothing to check, and only the new files would change."""
        p = s.get('plan')
        if not p or not s.get('show') or any(r['state'] != 'ok' and r['rel'] in rels for r in p['rows']): return False
        if s['doubt'] and not self.choices.get(s['folder'], {}).get('sorted'): return False                    # older files here still need a look first
        videos = {r['rel'] for r in p['rows'] if r['video']}; brand_new = videos <= rels
        if not brand_new and (p['top'] != s['folder'] or any(r['rel'] != r['new'] and r['rel'] not in rels for r in p['rows'])): return False
        twin = self.shows.get(s['twin']) if s.get('twin') else None
        if s.get('twin'):                                            # the show is already here: join it, unless it already has one of these episodes
            if not twin or not twin.get('plan') or not brand_new: return False
            has = {(r['got'][0], e) for r in twin['plan']['rows'] if r['video'] and r['got'] for e in r['got'][1]}
            if any((r['got'][0], e) in has for r in p['rows'] if r['video'] and r['got'] for e in r['got'][1]): return False
        return True

    def groups(self, loose):
        """Loose files at the top of the TV folder, one group for each show their names mention."""
        out, subs = {}, [k for k in loose if os.path.splitext(k)[1].lower() in T.SUBS]
        for k in loose:
            if k in subs: continue
            p = T.parse_file(k); out.setdefault((T.norm(p['hint']), p['year']) if p['hint'] and p['eps'] else k, []).append(k)
        for g in out.values(): g += [x for x in subs if any(x.startswith(os.path.splitext(k)[0] + '.') for k in g)]
        return list(out.values())

    def place(self, group):
        """Move loose episodes into their show's folder. Returns the folder, or None if it is not clear where they belong."""
        files = {k: os.path.getsize(os.path.join(self.root, k)) for k in group}; p = T.parse_file(group[0])
        if not p['hint'] or not p['eps']: return None
        info = T.read_folder(p['hint'] + (f' ({p["year"]})' if p['year'] else ''), files); got, _, _ = T.find_show(self.db, info)
        if not got: return None
        show = self.db.show(got['id']); home = next((n for n, c in self.choices.items() if c.get('tmdb') == show['id'] and n in self.shows), None) or next((n for n, s in self.shows.items() if (s.get('show') or {}).get('id') == show['id']), None)
        old = self.choices.get(home, {}) if home else {}; plan = T.plan('', files, info, show, None, len(self.root) + 2, old.get('format') or self.form, self.flat); home = home or plan['top']
        there = {(r['got'][0], e) for r in ((self.shows.get(home) or {}).get('plan') or {'rows': []})['rows'] if r['video'] and r['got'] for e in r['got'][1]}
        if any(r['state'] != 'ok' or r['video'] and (not r['got'] or any((r['got'][0], e) in there for e in r['got'][1])) for r in plan['rows']): return None
        base = os.path.join(self.root, home); steps, made = [], set()
        for r in plan['rows']:
            d, chain = os.path.dirname(os.path.join(base, r['new'])), []
            while len(d) > len(self.root) and d not in made and not os.path.isdir(d): made.add(d); chain.append(['mkdir', d]); d = os.path.dirname(d)
            steps += reversed(chain)
        steps += [['move', os.path.join(self.root, r['rel']), os.path.join(base, r['new'])] for r in plan['rows']]; rid = secrets.token_hex(6)
        T.do(steps, lambda done: self.log({'id': rid, 'what': 'sorted', 'when': time.strftime('%Y-%m-%d %H:%M'), 'folder': home, 'to': home, 'steps': done, 'choice': old or None}))
        with self.lock: self.choices[home] = {'tmdb': show['id'], **old, 'sorted': rid}; self.loose = max(0, self.loose - sum(r['video'] for r in plan['rows']))
        s = self.refresh(home); s['show'], s['reason'] = show, ''; self.evaluate_now(s); self.mark(home, *group); return home

    # ---- what the page asks for
    def brief(self, s):
        sh = s.get('show'); return {'key': s['folder'], 'rev': s['rev'], 'status': s['status'], 'err': s.get('err', ''), 'files': len(s['info']['parsed']), 'reason': s.get('reason', ''), 'doubt': s.get('doubt', 0) if s['plan'] else 0,
                                    'moves': s.get('moves', 0) if s['plan'] else 0, 'top': s['plan']['top'] if s['plan'] else '', 'poster': sh and sh.get('poster')}

    def view(self):
        with self.lock: return {'busy': self.busy, 'message': self.message, 'rev': self.rev, 'key': bool(self.db), 'root': self.root, 'loose': self.loose, 'watching': self.watch.on(), 'shows': [self.brief(s) for s in self.shows.values()]}

    def detail(self, k):
        with self.lock:
            s = self.shows[k]; sh = s.get('show'); c = self.choices.get(k, {}); p = s['plan']
            return {**self.brief(s), 'twin': s.get('twin') if p else None, 'undo': isinstance(c.get('sorted'), str), 'format': c.get('format') or '', 'default': self.form, 'year': s['info']['year'], 'name': s['info']['names'][0] if s['info']['names'] else k,
                    'show': sh and {a: sh.get(a) for a in ('id', 'name', 'original', 'year', 'about', 'manual', 'seasons', 'poster', 'imdb')}, 'found': s.get('found', []),
                    'rows': [{a: r.get(a) for a in ('rel', 'new', 'state', 'why', 'got', 'video')} | {'set': (c.get('eps') or {}).get(r['rel']), 'own': (c.get('names') or {}).get(r['rel'])} for r in p['rows']] if p else [{'rel': f, 'new': f, 'state': 'ok', 'why': '', 'video': True} for f in sorted(s['files'])]}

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
        mine = {'format': old['format']} if old.get('format') else {}
        if path == 'use': self.rechoose(k, {'tmdb': int(b['id']), **mine})
        elif path == 'manual':
            name, year = str(b['name']).strip(), int(b['year']) if str(b.get('year') or '').strip() else None
            if not T.clean(name) or year and not 1900 < year < 2100: raise ValueError('Give a title, and a four-figure year')
            self.rechoose(k, {'manual': {'name': name, 'year': year}, **mine})
        elif path == 'episode':
            if b['rel'] not in self.shows[k]['files']: raise ValueError('That file is no longer there. Rescan')
            v = b.get('to'); eps = dict(old.get('eps') or {}); sh = self.shows[k]['show']
            if v is None: eps.pop(b['rel'], None)
            elif v == 'keep': eps[b['rel']] = 'keep'
            else: eps[b['rel']] = [int(v[0]), [int(x) for x in v[1]]]
            if not old.get('manual') and not old.get('tmdb'): old['tmdb'] = sh['id']
            self.rechoose(k, {**old, 'eps': eps})
        elif path == 'rename':                                       # a name typed in for one file; empty goes back to the format
            if b['rel'] not in self.shows[k]['files']: raise ValueError('That file is no longer there. Rescan')
            name, ext = re.sub(r'\s+', ' ', str(b.get('name') or '')).strip()[:200], os.path.splitext(b['rel'])[1]; names = dict(old.get('names') or {}); names.pop(b['rel'], None)
            if name.lower().endswith(ext.lower()): name = name[:-len(ext)]
            if name and not clean(name): raise ValueError('That name has no usable letters')
            if name: names[b['rel']] = name
            if not old.get('manual') and not old.get('tmdb'):
                if not self.shows[k].get('show'): raise ValueError('Match the show first')
                old['tmdb'] = self.shows[k]['show']['id']
            self.rechoose(k, {**old, 'names': names})
        elif path == 'format':                                       # a format for this show only; empty goes back to the one in Settings
            f = str(b.get('format') or '').strip(); f = check('tv', f) if f else ''; old.pop('format', None); s = self.shows[k]
            if not old.get('manual') and not old.get('tmdb') and s.get('show'): old['tmdb'] = s['show']['id']
            self.rechoose(k, {**old, **({'format': f} if f and f != self.form else {})})
        elif path == 'reveal':
            rel = b.get('rel')
            if rel is not None and rel not in self.shows[k]['files']: raise ValueError('That file is no longer there. Rescan')
            reveal(os.path.join(self.root, k, rel) if rel else os.path.join(self.root, k))
        elif path == 'delete': self.delete(k, b)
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

    def working(self): return 'sorting shows' if self.busy and self.busy['label'] in ('Sorting', 'Undoing', 'Looking at new episodes') else ''

    def close(self):
        self.closing = True
        with self.work: pass                                         # let a show that is being sorted finish

    def get(self, path, q):
        if path == 'state': return self.view()
        if path == 'show': return self.detail(q['key'])
        if path == 'doomed': return self.doomed(self.shows[q['key']]['folder'], q.get('rel'))[1]
        if path == 'episodes': return self.episodes(q['key'])
        if path == 'search': return self.search(q.get('q', ''))
        raise KeyError(path)
