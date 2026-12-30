"""Small things both sides use."""
import ctypes, hashlib, json, os, shutil, subprocess, threading, time

VIDEO = {'.mkv', '.mp4', '.avi', '.m4v', '.mov', '.wmv', '.flv', '.ts', '.webm', '.mpg', '.mpeg'}
PARTIAL = {'.part', '.partial', '.crdownload', '.download', '.!qb', '.!ut', '.bc!', '.aria2', '.mega', '.tmp'}
SYSTEM = {'#recycle', '#snapshot', '$recycle.bin', 'system volume information', 'lost+found'}


def skipped(name):
    """Folders that belong to other programs. "...And Justice" and "#Alive" are titles, not system folders."""
    return name[0] in '_@' or name[0] == '.' and not name.startswith('..') or name.lower() in SYSTEM


def load(p):
    try:
        with open(p, encoding='utf-8') as f: return json.load(f)
    except (OSError, ValueError): return {}


def patient(job, tries=5):
    """Network drives and virus scanners sometimes refuse a rename for a moment, so try again before giving up."""
    for go in range(tries):
        try: return job()
        except PermissionError:
            if go == tries - 1: raise
            time.sleep(.3 * (go + 1))


def save(p, text):
    with open(p + '.new', 'w', encoding='utf-8') as f: f.write(text)
    patient(lambda: os.replace(p + '.new', p))


def bring_in(old, data, names):
    """Carry over choices and undo records from the two earlier apps, once."""
    os.makedirs(data, exist_ok=True)
    if os.path.isdir(old) and not any(os.path.exists(os.path.join(data, n)) for n in names):
        have = [n for n in names if os.path.exists(os.path.join(old, n))]
        for n in have: shutil.copyfile(os.path.join(old, n), os.path.join(data, n + '.part'))
        for n in have: os.replace(os.path.join(data, n + '.part'), os.path.join(data, n))
        save(os.path.join(data, 'copied.json'), json.dumps({n: os.path.getsize(os.path.join(old, n)) for n in have}))


def copied(old, data):
    """True when everything worth keeping in an earlier app's folder was copied, and it has not been used since."""
    try: return all(os.path.getsize(os.path.join(old, n)) == size for n, size in load(os.path.join(data, 'copied.json')).items()) and os.path.exists(os.path.join(data, 'copied.json'))
    except OSError: return False


def stamp(p):
    s = os.stat(p); return [s.st_size, s.st_mtime_ns // 10**9]


def walk(root, exts, top=''):
    """{path inside root: [size, date]} for files of these types, and whether every folder could be read.
    The listing already carries size and date: far quicker over a network than asking per file."""
    found, dirs, whole = {}, [os.path.join(root, top) if top else root], True
    while dirs:
        d = dirs.pop()
        try:
            with os.scandir(d) as it: entries = list(it)
        except OSError:
            if d == root: raise                                      # the drive is away: stop here instead of treating every file as deleted
            whole = False; continue
        for e in entries:
            if e.is_dir(follow_symlinks=False):
                if not skipped(e.name) or top: dirs.append(e.path)
            elif os.path.splitext(e.name)[1].lower() in exts:
                try: s = e.stat()
                except OSError: whole = False; continue
                found[os.path.relpath(e.path, root)] = [s.st_size, s.st_mtime_ns // 10**9]
    return found, whole


# ---------------------------------------------------------------- opening and deleting
def reveal(p):
    """Show a file or folder in File Explorer."""
    if os.path.isdir(p): os.startfile(p)
    elif os.path.exists(p): subprocess.Popen(f'explorer /select,"{p}"')
    else: raise ValueError('It is no longer there. Rescan to see where things are')


def has_bin(p):
    """Only fixed drives have a Recycle Bin. On a network or USB drive, deleting is final."""
    d = os.path.splitdrive(os.path.abspath(p))[0]; return ctypes.windll.kernel32.GetDriveTypeW(d + '\\') == 3


def companions(p):
    """A video and the files that belong to it: same folder, same name, such as subtitles."""
    d, n = os.path.split(p); stem = os.path.splitext(n)[0].lower()
    return [p] + [e.path for e in os.scandir(d) if e.is_file() and e.name != n and e.name.lower().startswith(stem + '.') and os.path.splitext(e.name)[1].lower() not in VIDEO]


def contents(p):
    """Every file in a folder. Refuses if it holds a link, because that could lead to files somewhere else."""
    out = []
    for e in os.scandir(p):
        if e.is_symlink() or e.is_junction(): raise ValueError(f'“{e.name}” is a link to somewhere else, so Reelabel will not delete this folder. Use File Explorer')
        out += contents(e.path) if e.is_dir() else [e.path]
    return out


def tally(files, base):
    """What would be deleted, and a fingerprint, so that only what the person was shown can be deleted."""
    names = sorted((os.path.relpath(f, base), os.path.getsize(f)) for f in files)
    return {'files': [n for n, _ in names[:12]], 'count': len(names), 'bytes': sum(s for _, s in names), 'sum': hashlib.sha256(json.dumps([base, names]).encode()).hexdigest()}


class FileOp(ctypes.Structure):
    _fields_ = [('hwnd', ctypes.c_void_p), ('func', ctypes.c_uint), ('src', ctypes.c_void_p), ('dst', ctypes.c_void_p), ('flags', ctypes.c_ushort), ('aborted', ctypes.c_int), ('map', ctypes.c_void_p), ('title', ctypes.c_wchar_p)]


def discard(files, folder=None):
    """Delete files (or a whole folder of them): to the Recycle Bin where the drive has one, otherwise for good."""
    where = folder or files[0]
    if has_bin(where):
        text = ctypes.create_unicode_buffer('\0'.join([folder] if folder else files) + '\0\0')
        op = FileOp(func=3, src=ctypes.cast(text, ctypes.c_void_p), flags=0x40 | 0x10 | 0x4000 | 0x4)       # undoable, no "are you sure" (we asked), but warn if it would be permanent after all
        code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)); left = [f for f in files if os.path.exists(f)]
        if code or op.aborted or left: raise PermissionError(f'{len(left)} of {len(files)} files could not be moved to the Recycle Bin. Close anything using them, then try again')
        return
    for i, f in enumerate(files):
        try: patient(lambda: os.remove(f), 3)
        except FileNotFoundError: pass
        except OSError: raise PermissionError(f'“{os.path.basename(f)}” is in use or read-only. ' + (f'{i} of {len(files)} files had already been deleted' if i else 'Nothing was deleted')) from None
    if folder:
        for d, _, _ in os.walk(folder, topdown=False):
            try: os.rmdir(d)
            except OSError: pass


def prune(d, root):
    """Remove folders left empty, up to the library's own folder."""
    while len(d) > len(root) and os.path.normcase(d).startswith(os.path.normcase(root)):
        try: os.rmdir(d)
        except OSError: return
        d = os.path.dirname(d)


# ---------------------------------------------------------------- watching a folder
SETTLE = float(os.environ.get('REELABEL_SETTLE') or 60)


def free(p):
    """True when no program has the file open, so a copy or download has finished."""
    f = ctypes.windll.kernel32.CreateFileW; f.restype = ctypes.c_void_p
    h = f(ctypes.c_wchar_p(p), ctypes.c_uint(0x80000000), 0, None, 3, 0, None)
    if h in (None, ctypes.c_void_p(-1).value): return False
    ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(h)); return True


class Watch:
    """Remembers which files were already there, so that only new ones are handled. Files are never "new" twice, nor when somebody just renames them."""
    def __init__(self, data):
        self.file = os.path.join(data, 'watch.json'); self.known = load(self.file) if os.path.exists(self.file) else None
        self.seen, self.tried, self.lock, self.dirty = {}, {}, threading.RLock(), False

    def on(self): return self.known is not None

    def begin(self, found):
        with self.lock: self.known, self.dirty = dict(found), True
        self.save()

    def end(self):
        with self.lock:
            self.known = None; self.seen.clear(); self.tried.clear()
            if os.path.exists(self.file): os.remove(self.file)

    def save(self):
        with self.lock:
            if self.on() and self.dirty: save(self.file, json.dumps(self.known, ensure_ascii=False)); self.dirty = False

    def note(self, k, s):
        with self.lock:
            if self.on(): self.known[k] = s; self.dirty = True; self.seen.pop(k, None); self.tried.pop(k, None)

    def drop(self, k):
        with self.lock:
            if self.on() and self.known.pop(k, None): self.dirty = True

    def look(self, root, found, whole):
        """What changed since last time: (new files that have finished arriving, new files still arriving, {old name: new name} for files moved by hand)."""
        with self.lock:
            now = time.time(); lost = {k: s for k, s in self.known.items() if k not in found}; by = {}; ready, waiting, moved = [], [], {}
            for k, s in lost.items(): by.setdefault(tuple(s), []).append(k)
            for k, s in found.items():
                if k in self.known: continue
                if s[0] and by.get(tuple(s)): old = by[tuple(s)].pop(); moved[old] = k; lost.pop(old); self.known.pop(old); self.note(k, s); continue
                was = self.seen.get(k)
                if self.tried.get(k) == s: continue                  # could not be read last time, and has not changed
                if not was or was[0] != s: self.seen[k] = [s, now]; waiting.append(k)
                elif now - was[1] < SETTLE or not free(os.path.join(root, k)): waiting.append(k)
                else: ready.append(k)
            if whole and found and len(lost) <= 10:                  # many at once is more likely a drive that is not ready than a clear-out
                for k in lost: self.drop(k)
            for k in set(self.seen) - set(found): del self.seen[k]
            return ready, waiting, moved
