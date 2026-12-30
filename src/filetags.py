"""Reading and writing the tags inside film files.

Tags written: Title, Year, Director, IMDb ID.  Old Title and Comment tags are removed.
MKV: edited in place with mkvpropedit.  MP4: edited in place (header only, video data never moves).
AVI: Title/Comment are blanked only (the format has no sensible place for the rest).
"""
import os, re, shutil, struct, subprocess, sys, tempfile, unicodedata
import xml.etree.ElementTree as ET

EXTS = {'.mkv', '.mp4', '.m4v', '.avi'}
QUIET = dict(capture_output=True, stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


# ---------------------------------------------------------------- filenames
def parse_name(stem):
    """'8½ (1963)' -> ('8½', '1963'). Tolerates a missing '(' or stray characters after ')'.
    Without a usable year, returns the best guess at the title and None."""
    stem = re.sub(r'(?:\s*[\[{](?:imdb|tmdb)[^\]}]*[\]}])+$', '', stem, flags=re.I) or stem                 # Plex and Jellyfin style IDs
    m = re.match(r'^(.+?)\s*(?:\(| )((?:18|19|20)\d\d)\)+\d?$', stem)
    title, year = (m.group(1), m.group(2)) if m else (re.sub(r'\s*\(\d*\)*\d?$', '', stem) or stem, None)
    return re.sub(r'\s*;', ':', title).strip(), year            # ';' stands in for ':' in filenames


LETTERS = str.maketrans({'æ': 'ae', 'œ': 'oe', 'ø': 'o', 'ß': 'ss', 'ł': 'l', 'đ': 'd', 'ð': 'd', 'þ': 'th', 'ı': 'i'})


def norm(s):
    s = s.lower().replace('&', ' and ').translate(LETTERS)
    s = unicodedata.normalize('NFKD', re.sub(r'(?<=\b\w)\.(?=\w\b)', '', s))      # U.S. -> us
    s = ''.join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"['’‘`´]", '', s)
    return ' '.join(re.sub(r'[\W_]+', ' ', s).split())


def grams(n):
    s = f' {n} '; return {s[i:i + 3] for i in range(len(s) - 2)}


def runtime_gap(a, b):
    return abs(a - b) / max(a, b) if a and b else None


# ---------------------------------------------------------------- reading tags
def sniff(path):
    """Real file type from its contents: some .mkv files are actually MP4 inside."""
    with open(path, 'rb') as f: b = f.read(12)
    if b[:4] == b'\x1aE\xdf\xa3': return '.mkv'
    if b[4:8] == b'ftyp': return '.mp4'
    if b[:4] == b'RIFF' and b[8:] == b'AVI ': return '.avi'
    raise RuntimeError('not a recognisable MKV, MP4 or AVI file')


class Ebml:
    """Just enough of the Matroska format to read a file's length and tags without touching the video."""
    def __init__(self, f): self.f = f; f.seek(0, 2); self.end = f.tell()

    def head(self, pos):
        """(id, start of contents, size or None if unknown)"""
        self.f.seek(pos); b = self.f.read(12)
        if len(b) < 2 or not b[0]: return None
        n = 9 - b[0].bit_length(); i = int.from_bytes(b[:n], 'big')
        if n > 4 or len(b) <= n or not b[n]: return None
        m = 9 - b[n].bit_length(); v = int.from_bytes(b[n:n + m], 'big') & ((1 << 7 * m) - 1)
        return i, pos + n + m, None if v == (1 << 7 * m) - 1 else v

    def kids(self, pos, end):
        while pos < end:
            h = self.head(pos)
            if not h: return
            size = end - h[1] if h[2] is None else h[2]; yield h[0], h[1], size, pos
            pos = h[1] + size

    def block(self, pos, size):
        """Read one element whole, and return its children as {id: [bytes]} readers."""
        if size > 64 << 20: return b''
        self.f.seek(pos); return self.f.read(size)


def split(b):
    """The children of an element already in memory: [(id, bytes)]."""
    out, p = [], 0
    while p < len(b) and b[p]:
        n = 9 - b[p].bit_length(); q = p + n
        if q >= len(b) or not b[q]: break
        m = 9 - b[q].bit_length(); v = int.from_bytes(b[q:q + m], 'big') & ((1 << 7 * m) - 1)
        if v == (1 << 7 * m) - 1: v = len(b)
        out.append((int.from_bytes(b[p:q], 'big'), b[q + m:q + m + v])); p = q + m + v
    return out


def read_mkv(path):
    with open(path, 'rb') as f:
        e = Ebml(f); seg = next((k for k in e.kids(0, e.end) if k[0] == 0x18538067), None)
        if not seg: raise RuntimeError('the file has no readable contents')
        base, stop = seg[1], min(seg[1] + seg[2], e.end); found, todo, seen = {}, [], set()

        def take(i, at, size, pos):
            if pos in seen: return
            seen.add(pos)
            if i == 0x114D9B74:                                  # an index of where the other parts are
                for k, s in split(e.block(at, size)):
                    if k == 0x4DBB: d = dict(split(s)); todo.append((int.from_bytes(d.get(0x53AB, b''), 'big'), base + int.from_bytes(d.get(0x53AC, b''), 'big')))
            elif i in (0x1549A966, 0x1254C367): found.setdefault(i, []).append(e.block(at, size))
        for k in e.kids(base, stop):
            if k[0] == 0x1F43B675: break                         # video data starts here
            take(*k)
        while todo:
            want, pos = todo.pop(0)
            if want in (0x114D9B74, 0x1549A966, 0x1254C367) and pos < e.end:
                h = e.head(pos)
                if h and h[0] == want and h[2] is not None: take(h[0], h[1], h[2], pos)
    text = lambda b: b.split(b'\0')[0].decode('utf-8', 'replace'); tags, secs = {}, 0
    for b in found.get(0x1549A966, [])[:1]:
        d = dict(split(b)); dur = d.get(0x4489, b''); scale = int.from_bytes(d.get(0x2AD7B1, b''), 'big') or 1000000
        if len(dur) in (4, 8): secs = struct.unpack('>f' if len(dur) == 4 else '>d', dur)[0] * scale / 1e9
        if text(d.get(0x7BA9, b'')): tags['title'] = text(d[0x7BA9])
    for b in found.get(0x1254C367, []):
        for i, t in split(b):
            if i != 0x7373: continue
            kids = split(t); aim = dict(split(next((x for k, x in kids if k == 0x63C0), b'')))
            if any(int.from_bytes(aim.get(k, b''), 'big') for k in (0x63C5, 0x63C9, 0x63C4, 0x63C6)): continue      # about one track, chapter or attachment
            pre = text(aim.get(0x63CA, b'')).lower()
            for k, x in kids:
                if k != 0x67C8: continue
                d = dict(split(x)); name = text(d.get(0x45A3, b'')).lower()
                if name and 0x4487 in d: tags[f'{pre}/{name}' if pre else name] = text(d[0x4487])
    return tags, secs


def read_mp4(path):
    with open(path, 'rb') as f:
        f.seek(0, 2); end, pos, moov = f.tell(), 0, None
        while pos + 8 <= end:
            f.seek(pos); h = f.read(16); size, typ = struct.unpack('>I4s', h[:8]); head = 8
            if size == 1 and len(h) == 16: size, head = struct.unpack('>Q', h[8:])[0], 16
            if size == 0: size = end - pos
            if size < head: break
            if typ == b'moov': f.seek(pos + head); moov = f.read(size - head); break
            pos += size
    if moov is None: raise RuntimeError('the file has no readable header, so it may be incomplete')
    tags, secs, kids = {}, 0, atoms(moov)[0]; names = {b'\xa9nam': 'title', b'\xa9cmt': 'comment', b'\xa9day': 'date', b'\xa9dir': 'director'}
    for typ, b, h in kids:
        b = b[h:]
        if typ == b'mvhd':
            scale, dur = struct.unpack('>IQ', b[20:32]) if b[0] else struct.unpack('>II', b[12:20]); secs = dur / scale if scale and dur not in (0xFFFFFFFF, 2**64 - 1) else 0
        elif typ == b'mvex':
            for t, x, h2 in atoms(b)[0]:
                if t == b'mehd' and secs == 0: secs = int.from_bytes(x[h2 + 4:], 'big') / scale
        elif typ == b'udta':
            for t, x, h2 in atoms(b)[0]:
                x = x[h2:]
                if t in names and len(x) > 4: tags[names[t]] = x[4:4 + int.from_bytes(x[:2], 'big')].decode('utf-8', 'replace').strip('\0')
                elif t == b'meta':
                    for t2, y, h3 in atoms(x if x[4:8] == b'hdlr' else x[4:])[0]:
                        for t3, z, h4 in atoms(y[h3:])[0] if t2 == b'ilst' else ():
                            parts = {a: c[d:] for a, c, d in reversed(atoms(z[h4:])[0])}; v = parts.get(b'data', b'')[8:].decode('utf-8', 'replace')
                            key = names.get(t3) or (parts.get(b'name', b'')[4:].decode('utf-8', 'replace').lower() if t3 == b'----' else '')
                            if key: tags[key] = v
    return tags, secs


def read_avi(path):
    tags, secs = {}, 0
    with open(path, 'rb') as f:
        f.seek(0, 2); end = f.tell(); pos = 12
        while pos + 12 <= end:
            f.seek(pos); cc, size, kind = struct.unpack('<4sI4s', f.read(12))
            if cc == b'LIST' and kind in (b'hdrl', b'INFO') and size < 8 << 20:
                b = f.read(size - 4)
                if kind == b'hdrl':
                    micro, total = struct.unpack('<I', b[8:12])[0], struct.unpack('<I', b[24:28])[0]; at = b.find(b'dmlh'); secs = micro * total / 1e6
                    s = b.find(b'strhvids')
                    if s >= 0:
                        scale, rate, _, length = struct.unpack('<IIII', b[s + 28:s + 44])
                        if rate and scale: secs = max(length, struct.unpack('<I', b[at + 8:at + 12])[0] if at >= 0 else 0) * scale / rate
                else:
                    p = 0
                    while p + 8 <= len(b):
                        c, n = struct.unpack('<4sI', b[p:p + 8]); v = b[p + 8:p + 8 + n].split(b'\0')[0].decode('utf-8', 'replace')
                        if c in (b'INAM', b'ICMT') and v: tags['title' if c == b'INAM' else 'comment'] = v
                        p += 8 + n + (n & 1)
            pos += 12 if cc == b'RIFF' else 8 + size + (size & 1)
    return tags, secs


def probe(path):
    kind = sniff(path)
    try: tags, secs = {'.mkv': read_mkv, '.mp4': read_mp4, '.avi': read_avi}[kind](path)
    except (struct.error, IndexError, KeyError): raise RuntimeError('the file is damaged or incomplete') from None
    return {'kind': kind, 'tags': tags, 'secs': secs}


def current(ext, tags):
    return {'title': tags.get('title', ''), 'comment': tags.get('comment', '') or tags.get('comments', ''),
            'year': tags.get('date_released' if ext == '.mkv' else 'date', ''), 'director': tags.get('director', ''),
            'imdb': tags.get('imdb', '')}


# ---------------------------------------------------------------- MKV
def tool(name):
    """The copy packed into the app, or an installed MKVToolNix."""
    for p in (os.path.join(getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__))), 'mkv', name + '.exe'), shutil.which(name) or '',
              os.path.join(os.environ.get('ProgramFiles', r'C:\Program Files'), 'MKVToolNix', name + '.exe')):
        if os.path.exists(p): return p
    raise RuntimeError(f'{name} is missing. Reinstall Reelabel')


def write_mkv(path, w):
    with tempfile.TemporaryDirectory() as d:
        old, new = os.path.join(d, 'old.xml'), os.path.join(d, 'new.xml')
        r = subprocess.run([tool('mkvextract'), path, 'tags', old], **QUIET)
        if r.returncode > 1:
            raise RuntimeError('mkvextract: ' + r.stdout.decode('utf-8', 'replace').strip()[-200:])
        root = ET.Element('Tags')
        if os.path.exists(old) and os.path.getsize(old):
            for tag in ET.parse(old).getroot().findall('Tag'):
                if any((e.text or '0').strip() != '0' for e in tag.findall('Targets/TrackUID')):
                    continue                                   # per-track tags are left alone
                level = (tag.findtext('Targets/TargetTypeValue') or '50').strip()
                drop = {'COMMENT', 'COMMENTS'} | ({'TITLE', 'DATE_RELEASED', 'DIRECTOR', 'IMDB'} if level == '50' else set())
                for s in tag.findall('Simple'):
                    if (s.findtext('Name') or '').strip().upper() in drop:
                        tag.remove(s)
                if tag.find('Simple') is not None:
                    root.append(tag)                           # every other tag is kept
        vals = [(k, v) for k, v in (('TITLE', w['title']), ('DATE_RELEASED', w['year']), ('DIRECTOR', w['director']), ('IMDB', w['imdb'])) if v]
        if vals:
            tag = ET.SubElement(root, 'Tag')
            ET.SubElement(ET.SubElement(tag, 'Targets'), 'TargetTypeValue').text = '50'
            for k, v in vals:
                s = ET.SubElement(tag, 'Simple')
                ET.SubElement(s, 'Name').text = k
                ET.SubElement(s, 'String').text = v
        ET.ElementTree(root).write(new, encoding='utf-8', xml_declaration=True)
        title = ['--set', 'title=' + w['title']] if w['title'] else ['--delete', 'title']
        r = subprocess.run([tool('mkvpropedit'), path, '--edit', 'info', *title,
                            '--tags', 'global:' + (new if len(root) else '')], **QUIET)
        if r.returncode > 1:
            raise RuntimeError('mkvpropedit: ' + r.stdout.decode('utf-8', 'replace').strip()[-200:])


# ---------------------------------------------------------------- MP4
class Mp4Error(RuntimeError):
    pass


def atoms(buf):
    """Split bytes into [(type, whole atom, header length)], plus any trailing bytes."""
    out, pos = [], 0
    while len(buf) - pos >= 8:
        size, typ = struct.unpack('>I4s', buf[pos:pos + 8]); head = 8
        if size == 1:
            size, head = struct.unpack('>Q', buf[pos + 8:pos + 16])[0], 16
        if size < head or pos + size > len(buf):
            break
        out.append((typ, buf[pos:pos + size], head)); pos += size
    return out, buf[pos:]


def box(typ, payload):
    return struct.pack('>I4s', len(payload) + 8, typ) + payload


def new_moov(moov, w):
    kids, tail = atoms(moov[8:])
    if tail or b'mvhd' not in [k[0] for k in kids] or b'mvex' in [k[0] for k in kids]:
        raise Mp4Error('unusual MP4 structure')
    udta = next((k for k in kids if k[0] == b'udta'), None)
    ukids, utail = atoms(udta[1][udta[2]:]) if udta else ([], b'')
    if len(utail) > 4 or utail.strip(b'\0'):
        raise Mp4Error('unusual MP4 tag block')
    ukids = [k for k in ukids if k[0] not in (b'\xa9nam', b'\xa9cmt', b'\xa9dir')]
    meta = next((k for k in ukids if k[0] == b'meta'), None)
    ver, mkids, mtail = b'\0' * 4, [], b''
    if meta:
        body = meta[1][meta[2]:]
        ver, body = (b'', body) if body[4:8] == b'hdlr' else (body[:4], body[4:])
        mkids, mtail = atoms(body)
        hdlr = next((k for k in mkids if k[0] == b'hdlr'), None)
        if mtail or not hdlr or hdlr[1][16:20] != b'mdir':
            raise Mp4Error('unusual MP4 tag block')
    ilst = next((k for k in mkids if k[0] == b'ilst'), None)
    items, itail = atoms(ilst[1][ilst[2]:]) if ilst else ([], b'')
    if itail:
        raise Mp4Error('unusual MP4 tag list')

    def is_imdb(k):
        return k[0] == b'----' and any(s[0] == b'name' and s[1][12:].upper() == b'IMDB' for s in atoms(k[1][8:])[0])
    text = lambda s: box(b'data', struct.pack('>II', 1, 0) + s.encode('utf-8'))
    keep = [k[1] for k in items if k[0] not in (b'\xa9nam', b'\xa9cmt', b'\xa9day', b'\xa9dir') and not is_imdb(k)]
    if w['title']: keep.append(box(b'\xa9nam', text(w['title'])))
    if w['year']: keep.append(box(b'\xa9day', text(w['year'])))
    if w['director']: keep.append(box(b'\xa9dir', text(w['director'])))
    if w['imdb']: keep.append(box(b'----', box(b'mean', b'\0' * 4 + b'com.apple.iTunes') + box(b'name', b'\0' * 4 + b'IMDB') + text(w['imdb'])))
    new_ilst = box(b'ilst', b''.join(keep))
    if not mkids:
        parts = [box(b'hdlr', b'\0' * 8 + b'mdirappl' + b'\0' * 9), new_ilst]
    else:
        # old padding inside the tag block is dropped; it is not needed any more
        parts = [new_ilst if k[0] == b'ilst' else k[1] for k in mkids if k[0] != b'free'] + ([] if ilst else [new_ilst])
    new_meta = box(b'meta', ver + b''.join(parts))
    uparts = [new_meta if k[0] == b'meta' else k[1] for k in ukids] + ([] if meta else [new_meta])
    new_udta = box(b'udta', b''.join(uparts) + utail)
    # the tag block goes last: FFmpeg ignores custom tags such as IMDB when they come before the tracks
    return box(b'moov', b''.join(k[1] for k in kids if k is not udta) + new_udta)


def is_padding(f, pos, end):
    """Some downloads end in blank padding or a tiny downloader stamp, which players ignore."""
    if end - pos > 4096: return False
    f.seek(pos); b = f.read(end - pos)
    return not b.strip(b'\0') or (len(b) <= 256 and not re.match(rb'[ -~\xa9]{4}', b[4:8]))


def find_moov(f):
    """Return (header position, header bytes, end of the real content)."""
    f.seek(0, 2); end = f.tell(); pos, moov = 0, None
    while pos < end:
        f.seek(pos); h = f.read(16)
        if moov and is_padding(f, pos, end): break
        if len(h) < 8: raise Mp4Error('stray data at end of file')
        size, typ = struct.unpack('>I4s', h[:8])
        if size == 1: size = struct.unpack('>Q', h[8:16])[0]
        if size < 8 or pos + size > end: raise Mp4Error('file is truncated or has stray data at the end')
        if typ == b'moof': raise Mp4Error('fragmented MP4')
        if typ == b'moov':
            if moov: raise Mp4Error('two header blocks')
            if h[:4] == b'\0\0\0\1': raise Mp4Error('unusual MP4 structure')
            moov = (pos, size)
        pos += size
    if not moov: raise Mp4Error('no header block')
    f.seek(moov[0]); return moov[0], f.read(moov[1]), pos


def write_mp4(path, w):
    """Append an updated header, then retire the old one. Safe if interrupted: the old header
    stays valid until the new one is fully written, and the video data is never moved."""
    with open(path, 'r+b') as f:
        pos, moov, end = find_moov(f)
        new = new_moov(moov, w)
        f.seek(end); padding = f.read()
        try:
            f.seek(end); f.write(new); f.truncate(); f.flush(); os.fsync(f.fileno())
            f.seek(end)
            if f.read(len(new)) != new: raise OSError('header did not read back correctly')
        except BaseException:
            f.seek(end); f.write(padding); f.truncate(); raise
        f.seek(pos + 4); f.write(b'free'); f.flush(); os.fsync(f.fileno())


# ---------------------------------------------------------------- AVI
def write_avi(path, w):
    with open(path, 'r+b') as f:
        if f.read(12)[8:12] != b'AVI ': raise RuntimeError('not a standard AVI')
        f.seek(0, 2); end = f.tell(); pos = 12
        while pos + 12 <= end:
            f.seek(pos); cc, size, kind = struct.unpack('<4sI4s', f.read(12))
            if cc == b'LIST' and kind == b'INFO' and size < 1 << 20:
                p, stop = pos + 12, min(pos + 8 + size, end)
                while p + 8 <= stop:
                    f.seek(p); c, n = struct.unpack('<4sI', f.read(8))
                    if c in (b'INAM', b'ICMT') and p + 8 + n <= stop:
                        f.write(b'\0' * n)
                    p += 8 + n + (n & 1)
            pos += (12 if cc == b'RIFF' else 8 + size + (size & 1))


WRITERS = {'.mkv': write_mkv, '.mp4': write_mp4, '.avi': write_avi}


def apply(path, w):
    st = os.stat(path); before = probe(path); ext = before['kind']
    WRITERS[ext](path, w)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))        # keep the file's original date
    after = probe(path)
    if abs(after['secs'] - before['secs']) > 1: raise RuntimeError('CHECK THIS FILE: duration changed after tagging')
    if current(ext, after['tags']) != w: raise RuntimeError('tags did not read back as expected')
    return after
