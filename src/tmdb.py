"""Talking to TMDB: one polite, retrying, caching connection shared by the film and TV sides."""
import json, os, sqlite3, threading, time, urllib.error, urllib.parse, urllib.request, zlib

API = os.environ.get('REELABEL_TMDB', 'https://api.themoviedb.org/3')
DAY = 86400


class BadKey(RuntimeError): pass


class Tmdb:
    def __init__(self, key, cache_file):
        self.key, self.lock, self.pace, self.next = key.strip(), threading.Lock(), threading.Lock(), 0
        try: self.open(cache_file)
        except sqlite3.DatabaseError:                            # a damaged cache is only lost time: start a new one
            self.db.close(); os.remove(cache_file); self.open(cache_file)

    def open(self, f):
        self.db = sqlite3.connect(f, check_same_thread=False, isolation_level=None)
        self.db.execute('PRAGMA journal_mode=WAL'); self.db.execute('PRAGMA synchronous=OFF')
        self.db.execute('CREATE TABLE IF NOT EXISTS got (name TEXT PRIMARY KEY, at REAL, body BLOB) WITHOUT ROWID')
        self.db.execute('DELETE FROM got WHERE at < ?', (time.time() - 150 * DAY,))

    def close(self):
        with self.lock: self.db.close()

    def get(self, path, keep_days=30, **q):
        q = {k: v for k, v in q.items() if v is not None}; name = path + '?' + urllib.parse.urlencode(sorted(q.items()))
        if keep_days:
            with self.lock: r = self.db.execute('SELECT at, body FROM got WHERE name=?', (name,)).fetchone()
            if r and time.time() - r[0] < keep_days * DAY: return json.loads(zlib.decompress(r[1]))
        head = {'Accept': 'application/json', 'User-Agent': 'reelabel'}
        if len(self.key) > 60: head['Authorization'] = 'Bearer ' + self.key
        else: q['api_key'] = self.key
        for go in range(5):
            with self.pace:                                      # TMDB asks for no more than about 40 requests a second
                now = time.monotonic(); self.next = max(self.next, now) + .028; wait = self.next - .028 - now
            if wait > 0: time.sleep(wait)
            try:
                with urllib.request.urlopen(urllib.request.Request(API + path + '?' + urllib.parse.urlencode(q), headers=head), timeout=25) as r: j = json.load(r); break
            except urllib.error.HTTPError as e:
                if e.code == 401: raise BadKey('TMDB did not accept that key') from None
                if e.code == 404: j = None; break
                if go == 4 or e.code not in (429, 500, 502, 503, 504): raise RuntimeError(f'TMDB answered with error {e.code}') from None
                try: wait = float(e.headers.get('Retry-After') or 0)
                except ValueError: wait = 0
                time.sleep(min(max(wait, 1.5 ** go), 20))
            except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError):
                if go == 4: raise RuntimeError('TMDB could not be reached. Check your internet connection') from None
                time.sleep(1.5 ** go)
        if keep_days:
            with self.lock: self.db.execute('INSERT OR REPLACE INTO got VALUES (?,?,?)', (name, time.time(), zlib.compress(json.dumps(j).encode())))
        return j

    def check(self): self.get('/authentication', keep_days=0)
