"""Reelabel: labels and names a film library and tidies a TV library, using TMDB. Can watch both for new files.

One window, showing pages served to this computer only (127.0.0.1). The only outside connections are to TMDB:
title searches to its API, and cover pictures from its image server.
"""
import argparse, ctypes, hashlib, json, os, re, secrets, sys, threading, time, traceback, urllib.request, webbrowser, winreg
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from common import copied, load, save
from films import Films
from formats import DEFAULT, FIELDS, check, example
from shows import Shows
from tmdb import BadKey, Tmdb
from tray import Tray

NAME, VERSION, PORT = 'Reelabel', '1.2', 8755
HERE = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__))); WEB = os.path.join(HERE, 'web')
DATA = os.environ.get('REELABEL_DATA') or os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'), NAME)
TOKEN = secrets.token_urlsafe(24)
SIDES = {'films': (Films, 'Looking for films'), 'tv': (Shows, 'Looking for shows')}
TYPES = {'.css': 'text/css', '.js': 'text/javascript', '.svg': 'image/svg+xml'}


def note(text):
    try:
        os.makedirs(DATA, exist_ok=True); p = os.path.join(DATA, 'log.txt')
        if os.path.exists(p) and os.path.getsize(p) > 1 << 20: os.replace(p, p + '.old')
        with open(p, 'a', encoding='utf-8') as f: f.write(time.strftime('%Y-%m-%d %H:%M:%S ') + re.sub(r'api_key=\w+', 'api_key=...', text) + '\n')
    except OSError: pass


FRESH = {'films': '', 'tv': '', 'key': '', 'films_format': '', 'tv_format': '', 'flat': True, 'films_watch': False, 'tv_watch': False, 'background': False, 'startup': False}
EVERY = float(os.environ.get('REELABEL_EVERY') or 60)                # seconds between looks at a watched folder
RUN, RUN_NAME = r'Software\Microsoft\Windows\CurrentVersion\Run', NAME + ('-test' if os.environ.get('REELABEL_DATA') else '')


def run_at_sign_in(on):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as k:
        if on: winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, f'"{sys.executable}" --background')
        else:
            try: winreg.DeleteValue(k, RUN_NAME)
            except FileNotFoundError: pass


class Hub:
    """The settings, and the two libraries they point at."""
    def __init__(self):
        os.makedirs(DATA, exist_ok=True); self.file = os.path.join(DATA, 'settings.json'); self.lock = threading.Lock(); self.window = None
        self.set = {**FRESH, **load(self.file)}; self.tray, self.quitting, self.closed, self.wake = None, False, threading.Event(), threading.Event(); self.told = self.guarded = False; self.db, self.libs = None, {'films': None, 'tv': None}; self.bad_key = False
        if not self.set['key']:                                      # the earlier TV Sorter kept the key here
            try:
                with open(os.path.join(os.path.expanduser('~'), '.tv-sorter', 'tmdb-key.txt'), encoding='utf-8') as f: self.set['key'] = f.read().strip() if not os.environ.get('REELABEL_DATA') else ''
            except OSError: pass
        if self.set['key']: self.db = Tmdb(self.set['key'], os.path.join(DATA, 'tmdb.sqlite'))
        for side in SIDES: self.open(side)
        threading.Thread(target=self.monitor, daemon=True).start()

    def form(self, side):
        try: return check(side, self.set[side + '_format'])
        except ValueError: return DEFAULT[side]

    def tell(self, text):
        note(text)
        if self.tray: self.tray.tell(text)

    def monitor(self):
        """Look at the watched folders every minute. The first look only remembers what is already there."""
        while not self.closed.is_set():
            for side in SIDES:
                lib = self.libs[side]
                try:
                    if not lib or lib.busy or lib.working(): continue
                    if self.set[side + '_watch'] and not lib.watch.on(): lib.begin()
                    elif not self.set[side + '_watch'] and lib.watch.on(): lib.watch.end()
                    else: lib.tick()
                except OSError: pass                                 # the drive is away: try again next time
                except Exception: note(traceback.format_exc())
            self.wake.wait(EVERY if all(not lib or not lib.busy for lib in self.libs.values()) else 1); self.wake.clear()

    def open(self, side):
        root = self.set[side]; old = self.libs[side]; self.libs[side] = None
        if old: threading.Thread(target=old.close, daemon=True).start()
        if root:
            kind, label = SIDES[side]; data = os.path.join(DATA, f'{side}-{hashlib.sha256(os.path.normcase(root).encode()).hexdigest()[:10]}')
            lib = self.libs[side] = kind(root, data, self.db, self.drop_key, self.form(side), self.tell, **({'flat': self.set['flat']} if side == 'tv' else {})); lib.start(label, lib.scan)

    def drop_key(self):
        self.bad_key = True; self.db = None
        for lib in self.libs.values():
            if lib: lib.db = None

    def busy(self): return next((w for lib in self.libs.values() if lib and (w := lib.working())), '')

    def old(self):
        """Folders of the two earlier apps whose records are now safely copied here."""
        return [p for s, n in (('films', '_FilmTags'), ('tv', '_TvSorter')) if self.libs[s] and os.path.isdir(p := os.path.join(self.set[s], n)) and copied(p, self.libs[s].data)]

    def view(self):
        return {'old': self.old(), 'data': DATA, 'films': self.set['films'], 'tv': self.set['tv'], 'key': bool(self.db), 'bad_key': self.bad_key, 'picker': bool(self.window), 'version': VERSION, 'formats': {s: self.form(s) for s in SIDES}, 'defaults': DEFAULT, 'fields': FIELDS,
                'installed': bool(getattr(sys, 'frozen', False)), 'tray': bool(self.tray), **{k: self.set[k] for k in ('flat', 'films_watch', 'tv_watch', 'background', 'startup')}}

    def change(self, b):
        with self.lock:
            new = dict(self.set); db = None
            for side in SIDES:
                if side in b:
                    p = str(b[side]).strip().strip('"'); new[side] = p = os.path.abspath(p) if p else ''
                    if p and not os.path.isdir(p): raise ValueError(f'There is no folder at {p}')
            a, c = (os.path.normcase(new[s]).rstrip('\\') + '\\' for s in SIDES)
            if new['films'] and new['tv'] and (a.startswith(c) or c.startswith(a)): raise ValueError('Films and TV shows need separate folders, and neither can be inside the other')
            if 'key' in b:
                new['key'] = re.sub(r'\s', '', str(b['key']))
                if new['key']:
                    if not re.fullmatch(r'[\w.\-]{20,2000}', new['key']): raise ValueError('That does not look like a TMDB key. Copy the “API Key” from your TMDB settings page')
                    db = Tmdb(new['key'], os.path.join(DATA, 'tmdb.sqlite'))
                    try: db.check()
                    except BadKey: raise ValueError('TMDB did not accept that key. Check that you copied all of it') from None
            for side in SIDES:
                if side + '_format' in b: f = check(side, b[side + '_format']); new[side + '_format'] = '' if f == DEFAULT[side] else f
            for k in ('flat', 'films_watch', 'tv_watch', 'background', 'startup'):
                if k in b: new[k] = bool(b[k])
            moved = [s for s in SIDES if new[s] != self.set[s]]; rekey = 'key' in b and (new['key'] != self.set['key'] or not self.db)
            names = [s for s in SIDES if s not in moved and (new[s + '_format'] != self.set[s + '_format'] or s == 'tv' and new['flat'] != self.set['flat'])]
            if (moved or rekey or names) and self.busy(): raise ValueError(f'Wait until {NAME} has finished {self.busy()}')
            if new['startup'] != self.set['startup']:
                if not getattr(sys, 'frozen', False): raise ValueError('Only the installed app can start with Windows')
                run_at_sign_in(new['startup'])
            for s in moved:
                if self.libs[s]: self.libs[s].watch.end()            # what is new is counted afresh for another folder
            save(self.file, json.dumps(new, ensure_ascii=False, indent=1)); self.set = new
            if rekey: self.db, self.bad_key = db, False
            for s in SIDES:
                if s in moved or rekey: self.open(s)
                elif s in names and self.libs[s]: self.libs[s].reformat(self.form(s), *([new['flat']] if s == 'tv' else []))
            self.wake.set()
        return self.view()

    def pick(self, side):
        if not self.window: raise ValueError('Paste the folder’s path instead')
        import webview
        r = self.window.create_file_dialog(webview.FileDialog.FOLDER, directory=self.set.get(side) or ''); return {'path': r[0] if r else ''}

    def close(self):
        self.closed.set(); self.wake.set()
        if self.tray: self.tray.close()
        for lib in self.libs.values():
            if lib: lib.close()


class Handler(BaseHTTPRequestHandler):
    hub = None; protocol_version = 'HTTP/1.1'; timeout = 120

    def log_message(self, *a): pass

    def reply(self, body, code=200, kind='application/json', **more):
        if not isinstance(body, bytes): body = json.dumps(body, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        for h, v in {'Content-Type': kind + '; charset=utf-8', 'Content-Length': str(len(body)), 'Cache-Control': 'no-store', 'X-Frame-Options': 'DENY', 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer',
                     'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' https://image.tmdb.org; base-uri 'none'; form-action 'none'", **more}.items(): self.send_header(h, v)
        self.end_headers(); self.wfile.write(body)

    def handle_request(self, body=None):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}; parts = u.path.strip('/').split('/'); hub = self.hub
        try:
            # only this app's own page may use it: other websites cannot read the token or fake the host name
            if (self.headers.get('Host') or '').rsplit(':', 1)[0] not in ('127.0.0.1', 'localhost'): return self.reply({'error': 'Not found'}, 403)
            if body is None and len(parts) == 1:
                p = parts[0]
                if p == 'ping': return self.reply({'app': 'reelabel'})
                if p == 'show': hub.window and (hub.window.restore(), hub.window.show()); return self.reply({'ok': bool(hub.window)})
                if p == '': p = next((s for s in SIDES if hub.set[s]), 'settings') if hub.set['key'] else 'settings'; return self.reply(b'', 302, Location='/' + p)
                if p in SIDES and not hub.libs[p]: return self.reply(b'', 302, Location='/settings')
                if p in (*SIDES, 'settings'):
                    with open(os.path.join(WEB, 'page.html'), encoding='utf-8') as f: return self.reply(f.read().replace('__TOKEN__', TOKEN).replace('__PAGE__', p).encode(), kind='text/html')
            if body is None and len(parts) == 2 and parts[0] == 'web' and re.fullmatch(r'\w+\.(css|js|svg)', parts[1]):
                with open(os.path.join(WEB, parts[1]), 'rb') as f: return self.reply(f.read(), kind=TYPES[os.path.splitext(parts[1])[1]])
            if not secrets.compare_digest(self.headers.get('X-Token') or '', TOKEN): return self.reply({'error': 'Reload the page to reconnect'}, 403)
            if len(parts) != 3 or parts[0] != 'api': raise KeyError(u.path)
            side, what = parts[1:]
            if side == 'app':
                if what == 'settings': return self.reply(hub.view() if body is None else hub.change(body))
                if what == 'example' and body is not None: return self.reply({'examples': example(body.get('side') if body.get('side') in SIDES else 'films', body.get('format') or '', bool(body.get('flat', True)))})
                if what == 'pick' and body is not None: return self.reply(hub.pick(body.get('side')))
                raise KeyError(what)
            lib = hub.libs[side]
            if not lib: return self.reply({'error': 'Choose a folder in Settings first'}, 409)
            self.reply(lib.get(what, q) if body is None else lib.post(what, body))
        except (ConnectionError, TimeoutError): pass
        except (KeyError, FileNotFoundError): self.reply({'error': 'Not found'}, 404)
        except BadKey: hub.drop_key(); self.reply({'error': 'TMDB no longer accepts your key. Enter a new one in Settings.'}, 400)
        except (ValueError, RuntimeError) as e: self.reply({'error': str(e)}, 400)
        except Exception as e: note(traceback.format_exc()); self.reply({'error': f'Something went wrong: {e}'}, 500)

    def do_GET(self): self.handle_request()

    def do_POST(self):
        raw = self.rfile.read(min(int(self.headers.get('Content-Length') or 0), 1 << 16))
        try: body = json.loads(raw or b'{}')
        except ValueError: body = None
        self.handle_request(body if isinstance(body, dict) else {})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False                                      # on Windows, reuse would let two copies share the port
    def handle_error(self, *a): pass


def box(text, buttons=0): return ctypes.windll.user32.MessageBoxW(None, text, NAME, buttons | 0x40 | 0x10000)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--port', type=int, default=PORT); ap.add_argument('--no-window', action='store_true'); ap.add_argument('--background', action='store_true'); a = ap.parse_args()
    try: server = Server(('127.0.0.1', a.port), Handler)
    except OSError:
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{a.port}/ping', timeout=5) as r: ours = json.load(r).get('app') == 'reelabel'
            if ours and a.background: return
            if ours: urllib.request.urlopen(f'http://127.0.0.1:{a.port}/show', timeout=5).read(); return
        except (OSError, ValueError): pass
        server = Server(('127.0.0.1', 0), Handler)                   # another program has our usual port
    Handler.hub = hub = Hub(); url = f'http://127.0.0.1:{server.server_address[1]}/'
    if a.no_window:
        print(url, flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
        return hub.close()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        import webview
        webview.settings['ALLOW_DOWNLOADS'] = False
        icon = os.path.join(HERE, 'reelabel.ico')

        def show(): w.show(); w.restore()

        def quit():
            now = hub.busy()
            if now and box(f'{NAME} is still {now}. Quit once the current one is finished?', 1) != 1: return
            hub.quitting = True; w.destroy()
        try: hub.tray = Tray(NAME, icon, show, quit)
        except Exception: note(traceback.format_exc())               # no icon by the clock: the window simply closes as usual
        hub.window = w = webview.create_window(NAME, url, width=1240, height=860, min_size=(420, 500), background_color='#16181d', hidden=bool(a.background and hub.tray))

        def closing():
            if hub.quitting: return
            if hub.set['background'] and hub.tray:                   # keep watching: hide the window, leave the icon by the clock
                w.hide()
                if not hub.told: hub.told = True; hub.tray.tell('Still running here, to watch your folders. Right-click this icon to quit.')
                return False
            now = hub.busy()
            if now and box(f'{NAME} is still {now}. Quit once the current one is finished?', 1) != 1: return False
        w.events.closing += closing

        def ready():                                                 # signing out of Windows must never be held up by "keep running"
            if hub.guarded or not w.native: return
            from System.Windows.Forms import CloseReason
            hub.guarded = True

            def last(sender, e):
                if e.CloseReason == CloseReason.WindowsShutDown: e.Cancel = False
            w.native.FormClosing += last
        w.events.shown += ready; w.events.loaded += ready               # a window that starts hidden is loaded but never shown
        webview.start(gui='edgechromium', private_mode=False, storage_path=os.path.join(DATA, 'window'), icon=icon)
    except Exception:                                                # no WebView2 on this PC: use the normal browser instead
        note(traceback.format_exc()); hub.window = None; webbrowser.open(url)
        box(f'{NAME} is open in your web browser.\n\nKeep this message open while you use it, and press OK to quit.')
    hub.close()


if __name__ == '__main__':
    try: main()
    except Exception as e:
        note(traceback.format_exc()); box(f'{NAME} could not start: {e}'); sys.exit(1)
