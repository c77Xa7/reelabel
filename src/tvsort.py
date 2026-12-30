"""The TV engine: reads episode names, matches shows on TMDB, and plans and carries out renames.

Files are only ever renamed or moved within the TV folder. Nothing is overwritten, deleted or opened for writing.
"""
import collections, datetime, math, os, re, unicodedata
from common import VIDEO, patient
from formats import DEFAULT, clean, fill, numbers

SUBS = {'.srt', '.ass', '.ssa', '.sub', '.idx', '.vtt', '.sup'}


# ---------------------------------------------------------------- comparing names
def norm(s):
    s = re.sub(r"['’‘`´]", '', s.lower().replace('&', ' and '))
    s = ''.join(c for c in unicodedata.normalize('NFKD', s) if not unicodedata.combining(c))
    return ' '.join(re.findall(r'\w+', s.replace('_', ' ')))


def grams(n):
    s = f' {n} '; return {s[i:i + 3] for i in range(len(s) - 2)}


def alike(a, b):
    """0 to 1. Whole-word containment counts as a strong match ("Layer 01: Weird" and "Weird")."""
    a, b = norm(a), norm(b)
    if not a or not b: return 0
    if a == b: return 1
    g, h = grams(a), grams(b); s = 2 * len(g & h) / (len(g) + len(h)); short, long = sorted((a, b), key=len)
    return max(s, .85) if len(short) >= 5 and f' {short} ' in f' {long} ' else s


PART = re.compile(r'[\s,:-]*\(?\b(?:part|pt\.?)\s*(\d+|[ivx]+|one|two|three|four|deux)\b\)?|\s*\((\d)\)\s*$', re.I)
WORDS = {'one': 1, 'two': 2, 'deux': 2, 'three': 3, 'four': 4}


def split_part(t):
    m = PART.search(t)
    if not m: return t, None
    p = (m[1] or m[2]).lower(); base = (t[:m.start()] + ' ' + t[m.end():]).strip(' -:,')
    return base, int(p) if p.isdigit() else WORDS.get(p) or roman(p)


def title_alike(a, b):
    (x, p), (y, q) = split_part(a), split_part(b)
    if not x or not y: return alike(a, b)
    s = alike(x, y); return min(s, .5) if p and q and p != q else s


def generic(t):
    return not t or bool(re.fullmatch(r'(?:s\d+\s*)?(?:episode|ep|part|chapter|volume|episodio|épisode|folge|bölüm)?\W*\d+(?:\W+bölüm)?', t.strip(), re.I))


def roman(s):
    v = dict(I=1, V=5, X=10, L=50); s = s.upper()
    if not re.fullmatch(r'(?=[IVXL])(XL|L?X{0,3})(IX|IV|V?I{0,3})', s): return None
    return sum(-v[c] if i + 1 < len(s) and v[c] < v[s[i + 1]] else v[c] for i, c in enumerate(s))


# ---------------------------------------------------------------- reading a file name
JUNK = re.compile(r'[\s.\-_\[(]*(?:\b(?:480p|576p|720p|1080[pi]|2160p|4k|uhd|web[ .-]?(?:dl|rip|hd)|blu-?ray|brrip|bdrip|dvd-?rip|hdtv|pdtv|[xh][ .]?26[45]|hevc|av1|xvid|10[ .-]?bit|amzn|nf|hmax|dsnp|all4|remux|proper|repack)\b|\[[^\]]*\]).*$', re.I)
SXE = re.compile(r'(?<![a-z0-9])[sv](\d{1,3})[ ._-]*e(\d{1,4})((?:[ ._]*-?[ ._]*e\d{1,4}|-\d{1,3}(?![\dp]))*)(?!\d)', re.I)
NXN = re.compile(r'(?<![a-z0-9])(\d{1,2})x(\d{1,3})((?:-(?:\d{1,2}x)?\d{1,3})*)(?!\d)', re.I)
LEAD_E = re.compile(r'^e(?:p(?:isode)?)?[ ._-]?(\d{1,3})(?!\d)', re.I)
LEAD_N = re.compile(r'^(\d{1,3})(?:\s*(?:and|&|-)\s*(\d{1,3}))?(?=[ ._)-])[ ._)-]+(?=\S)', re.I)
YEAR = re.compile(r'[\s.(\[]*\b((?:19[2-9]|20[0-4])\d)\b[)\]]?$')
LAND = {'us': ('US', 'US'), 'uk': ('GB', 'UK'), 'au': ('AU', 'Australia'), 'nz': ('NZ', 'New Zealand'), 'ca': ('CA', 'Canada')}


def tidy(s):
    if ' ' not in s.strip(): s = re.sub(r'[._]+', ' ', s)
    return re.sub(r'\s+', ' ', s).strip(' -–.,~')


def folder_season(dirs):
    for d in reversed(dirs):
        if re.fullmatch(r'specials?|season 0+', d.strip(), re.I): return 0
        m = re.match(r'(?:seasons?|series|volume|vol\.?|s)\s*(\d{1,2})\b', d.strip(), re.I)
        if m: return int(m[1])


def parse_file(rel):
    """rel is the path inside the show's folder. Returns season, episodes, title, and any show name in front of the number."""
    *dirs, name = rel.split(os.sep); stem, ext = os.path.splitext(name); fs = folder_season(dirs)
    out = dict(rel=rel, ext=ext, stem=stem, fs=fs, season=None, eps=[], title='', hint='', year=None, extra=any(re.search(r'extras?|featurettes|bonus', d, re.I) for d in dirs))
    m = SXE.search(stem) or NXN.search(stem)
    if m:
        out['season'] = int(m[1]); first = int(m[2]); more = [int(re.sub(r'.*x', '', x, flags=re.I)) for x in re.findall(r'(?:\d+x)?\d+', m[3], re.I)]
        out['eps'] = list(range(first, more[-1] + 1)) if more and first < more[-1] <= first + 9 else [first]
        lead, rest = stem[:m.start()], stem[m.end():]
    else:
        lead, rest = '', stem
        m = LEAD_E.match(stem) or LEAD_N.match(stem)
        if m:
            a = int(m[1]); b = int(m[2]) if m.re is LEAD_N and m[2] else a
            out['season'] = 1 if fs is None else fs; out['eps'] = list(range(a, b + 1)) if a <= b <= a + 9 else [a]; rest = stem[m.end():]
        elif ext.lower() in SUBS and (m := re.search(r'\b(?:part|episode|ep)[ ._-]*(\d{1,3})\b', stem, re.I)):
            out['season'] = 1 if fs is None else fs; out['eps'] = [int(m[1])]; rest = ''
        else:
            bare = YEAR.sub('', JUNK.sub('', stem)); m = re.search(r'^(.*\S)\s+([IVXL]+)$', bare)
            if m and roman(m[2]) and not PART.search(bare):
                out['season'] = 1 if fs is None else fs; out['eps'] = [roman(m[2])]; lead, rest = m[1], ''
                out['roman'] = True
    rest = tidy(JUNK.sub('', rest)); rest = re.sub(r'^ep[ .]?\d+[ .]*', '', rest, flags=re.I)
    if generic(rest) and re.fullmatch(r'\W*\d+\W*', rest or '0'): rest = ''
    out['title'] = rest; lead = tidy(lead); y = YEAR.search(lead)
    if y and y.start(): out['year'] = int(y[1]); lead = lead[:y.start()]
    out['hint'] = lead.strip(' -(')
    return out


def drop_show(title, names):
    """'The Office - Christmas Special Part 1' becomes 'Christmas Special Part 1'."""
    for n in names:
        if n and title.lower().startswith(n.lower()) and len(title) > len(n) and not title[len(n)].isalnum(): title = title[len(n):].strip(' -:'); break
    return re.sub(r'^special \d+\s*[-:]\s*', '', title, flags=re.I)


def read_folder(name, files):
    """What the folder and file names say about a show: search words, year, country."""
    base = (re.sub(r'(?:\s*[\[{](?:imdb|tmdb|tvdb)[^\]}]*[\]}])+$', '', name.strip(), flags=re.I) or name.strip()).replace(';', ':'); y = YEAR.search(base); year = int(y[1]) if y and y.start() else None
    if year: base = base[:y.start()].strip(' (-')
    names = [base]; m = re.match(r'^(.+?)\s*\(([^)]+)\)$', base)
    if m and not norm(base).startswith('histoire'): names += [m[1], m[2]]
    m = re.match(r'^(.+?)\s+specials?$', base, re.I)
    if m: names.append(m[1])
    parsed = [parse_file(f) for f in files if os.path.splitext(f)[1].lower() in VIDEO]
    hints = collections.Counter(p['hint'] for p in parsed if p['hint']); land = None
    for h, c in hints.most_common(2):
        if c * 4 >= len(parsed): names.append(h.replace(';', ':'))
    for i, n in enumerate(list(names)):
        m = re.match(r'^(.+?)\s*\(?\b(us|uk|au|nz|ca)\)?$', n, re.I)
        if m and any(norm(m[1]) == norm(x) for x in names):      # "Euphoria US" beside "Euphoria", but not "The Last of Us"
            land, word = LAND[m[2].lower()]; names[i] = m[1]; names.append(f'{m[1]} {word}')
    years = collections.Counter(p['year'] for p in parsed if p['year'])
    if not year and years and years.most_common(1)[0][1] * 2 >= len(parsed): year = years.most_common(1)[0][0]
    seen, out = set(), []
    for n in names:
        if norm(n) and norm(n) not in seen: seen.add(norm(n)); out.append(n)
    for p in parsed: p['title'] = drop_show(p['title'], [name, *out, *hints])
    return dict(names=out, year=year, land=land, parsed=parsed)


# ---------------------------------------------------------------- TMDB
class Tv:
    """The TV half of TMDB."""
    days = 30                                                    # how old saved TMDB answers may be
    def __init__(self, db): self.db = db

    def get(self, path, **q): return self.db.get(path, keep_days=self.days, **q)

    def search(self, q, year=None):
        r = self.get('/search/tv', query=q, language='en-US', first_air_date_year=year) or {}
        return [dict(id=x['id'], name=x.get('name') or x.get('original_name') or '?', original=x.get('original_name') or '', year=int((x.get('first_air_date') or '0')[:4] or 0) or None,
                     pop=x.get('popularity') or 0, votes=x.get('vote_count') or 0, land=x.get('origin_country') or [], about=(x.get('overview') or '')[:300], poster=x.get('poster_path')) for x in r.get('results', [])]

    def show(self, i):
        """Title, year and every episode of a show."""
        d = self.get(f'/tv/{int(i)}', language='en-US', append_to_response='external_ids,' + ','.join(f'season/{n}' for n in range(19)))
        if not d: return None
        dates = [x['air_date'] for x in d.get('seasons', []) if x.get('air_date')]; first = d.get('first_air_date') or (min(dates) if dates else '')
        eps, aired = {}, 0; today = datetime.date.today().isoformat()
        for s in d.get('seasons', []):
            n = s['season_number']
            full = d.get(f'season/{n}') or self.get(f'/tv/{int(i)}/season/{n}', language='en-US') or {}
            for e in full.get('episodes', []): eps[n, e['episode_number']] = e.get('name') or ''
            if n and (s.get('air_date') or full.get('air_date') or '9') <= today and full.get('episodes'): aired += 1
        return dict(id=d['id'], name=d.get('name') or d.get('original_name') or '?', original=d.get('original_name') or '', year=int((first or '0')[:4] or 0) or None,
                    land=d.get('origin_country') or [], about=(d.get('overview') or '')[:300], eps=eps, seasons=aired, pop=d.get('popularity') or 0,
                    poster=d.get('poster_path'), imdb=(d.get('external_ids') or {}).get('imdb_id') or '')

    def imdb(self, i): return (self.get(f'/tv/{int(i)}/external_ids') or {}).get('imdb_id') or ''


def evidence(info, show):
    """How well a show's episode list fits the files: share of numbers that exist, share of titles that agree."""
    num = [p for p in info['parsed'] if p['eps'] and not p['extra']]; cover = sum((p['season'], p['eps'][0]) in show['eps'] for p in num) / len(num) if num else 0
    named = [p for p in info['parsed'] if not generic(p['title']) and not p['extra']]; hit = 0
    for p in named:
        at = show['eps'].get((p['season'], p['eps'][0])) if p['eps'] else None
        hit += bool(at and title_alike(p['title'], at) >= .55) or any(title_alike(p['title'], t) >= .85 for t in show['eps'].values())
    return cover, hit / len(named) if named else 0, len(named)


def find_show(db, info):
    """Returns (TMDB show or None, reason, candidates best first)."""
    seen = {}
    for q in info['names'][:4]:
        res = db.search(q, info['year']) if info['year'] else []
        res += db.search(q)
        for rank, c in enumerate(res[:12]):
            c['sim'] = max(max(alike(n, c['name']), alike(n, c['original'])) - (.1 if norm(n) not in (norm(c['name']), norm(c['original'])) else 0) for n in info['names'])
            c['both'] = sum(norm(n) in (norm(c['name']), norm(c['original'])) for n in info['names'])       # "Persona (Sahsiyet)" fits a show with both names
            c['rank'] = min(rank, seen.get(c['id'], c).get('rank', 99)); seen[c['id']] = c
    if not seen: return None, 'Nothing on TMDB has this name', []

    def first(c):
        y = info['year']; return (c['sim'] * 50 + 6 * max(c['both'] - 1, 0) - c['rank'] + min(math.log10(c['pop'] + 1) * 4, 8) + (0 if not y or not c['year'] else 15 if abs(c['year'] - y) <= 1 else -10)
                                  + (0 if not info['land'] else 10 if info['land'] in c['land'] else -5))
    top = sorted(seen.values(), key=first, reverse=True)[:6]
    for c in top:
        s = db.show(c['id'])
        if not s: c.update(score=-99, cover=0, titles=0, named=0); continue
        c['cover'], c['titles'], c['named'] = evidence(info, s); c['count'] = len(s['eps']); c['imdb'] = s['imdb']
        c['score'] = first(c) + 40 * c['titles'] * min(c['named'], 3) / 3 + 15 * c['cover']
        if c['sim'] >= .9 and c['named'] >= 3 and c['titles'] >= .8 and c['cover'] >= .9: break
    top = sorted((c for c in top if 'score' in c), key=lambda c: -c['score']); b = top[0]; rest = top[1:]
    y, exact = info['year'], [c for c in top if c['sim'] >= .9 and (not info['land'] or info['land'] in c['land'])]
    if b['named'] >= 2 and b['titles'] >= (.6 if b['sim'] >= .9 else .8) and (b['sim'] >= .9 or b['named'] >= 3) and not any(c['titles'] >= b['titles'] - .1 and c['named'] for c in rest): return b, '', top
    if b['sim'] >= .9 and b['cover'] >= (.95 if len(exact) > 1 else .8) and (b['named'] < 2 or b['titles'] >= .3):
        if y and b['year'] and abs(b['year'] - y) <= 1 and not any(c['year'] and abs(c['year'] - y) <= 1 and c['cover'] >= .95 and c['both'] >= b['both'] for c in exact if c is not b): return b, '', top
        if (not y or not b['year'] or abs(b['year'] - y) <= 1) and not any(c['cover'] >= .95 and c['both'] >= b['both'] for c in exact if c is not b): return b, '', top
    if b['sim'] < .6: return None, 'No show on TMDB has a similar name', top
    if len(exact) > 1: return None, f'{len(exact)} shows on TMDB have this name', top
    return None, 'The episodes do not clearly fit any show' if exact else 'No exact match for this name', top


# ---------------------------------------------------------------- deciding new names
def join_titles(ts):
    ts = [t for t in ts if t]
    if len(ts) < 2: return ts[0] if ts else ''
    bases = {norm(split_part(t)[0]) for t in ts}
    return split_part(ts[0])[0] if len(bases) == 1 else ' + '.join(ts)


def resolve(p, show, override=None):
    """Which episode a file is. Returns (season, [episodes]) or None, a state (ok / check / none) and why."""
    eps = show['eps']
    if override == 'keep': return None, 'ok', 'Keeping its current name'
    if override: return (override[0], list(override[1])), 'ok', 'Chosen by you'
    t = '' if generic(p['title']) else p['title']; k = (p['season'], p['eps']) if p['eps'] else None
    if show.get('manual'): return (k, 'ok', '') if k else (None, 'none', 'No episode number in its name')
    best = sorted(((title_alike(t, n), kk) for kk, n in eps.items() if not generic(n)), key=lambda x: (-x[0], x[1][0] == 0, x[1])) if t else []
    sure = best and best[0][0] >= .85 and (len(best) < 2 or best[1][0] < best[0][0] - .04 or best[0][0] == 1 and best[1][0] < 1)
    if p['extra'] and not (sure and best[0][0] >= .9): return None, 'ok', 'Extra: keeps its current name'
    if k:
        here = (p['season'], p['eps'][0]); s = title_alike(t, eps.get(here, '')) if t else 0; code = 'S%02dE%02d' % here
        if s >= .55 and all((p['season'], e) in eps for e in p['eps']): return k, 'ok', ''
        if sure and best[0][1] != here and not (here in eps and best[0][1][0] == 0) and not (len(p['eps']) > 1 and best[0][1][0] == here[0] and best[0][1][1] in p['eps']):
            to = best[0][1]; return (to[0], [to[1]]), 'check', f'The name says {code}, but this title is S%02dE%02d on TMDB' % to
        if p['fs'] is not None and p['fs'] != p['season'] and (p['fs'], p['eps'][0]) in eps:
            return (p['fs'], p['eps']), 'check', f'The name says {code}, but it is in the folder for season {p["fs"]}'
        if all((p['season'], e) in eps for e in p['eps']): return k, 'ok', f'TMDB calls this “{eps[here]}”' if t and not generic(eps[here]) else ''
        return None, 'none', f'TMDB has no {code} for this show'
    if sure: return (best[0][1][0], [best[0][1][1]]), 'ok', 'Found by its title'
    if best and best[0][0] >= .5: return (best[0][1][0], [best[0][1][1]]), 'check', f'Best guess from its title: “{eps[best[0][1]]}”'
    return None, 'none', 'No matching episode found'


def plan(folder, files, info, show, overrides=None, root_len=60, form=None, flat=True, own_names=None):
    """files: {path inside the show folder: size}. Returns the new folder name and one row per file."""
    overrides, own_names, parts = overrides or {}, own_names or {}, (form or DEFAULT['tv']).split('\\'); rows, byrel = [], {}
    whole = dict(show=show['name'], year=show['year'], imdb=show.get('imdb'), tmdb=show.get('id')); top = fill(parts[0], whole)
    for p in info['parsed']:
        got, state, why = resolve(p, show, overrides.get(p['rel']))
        r = dict(rel=p['rel'], got=got, state=state, why=why, p=p, video=True); rows.append(r); byrel[p['rel']] = r
    many = max(show.get('seasons', 0), len({s for s, _ in show['eps'] if s}) if show.get('manual') else 0) > 1 or len({r['got'][0] for r in rows if r['got'] and r['got'][0]}) > 1
    for r in rows:
        mine = clean(own_names.get(r['rel'], ''))
        if not r['got']:
            r['new'] = r['rel']
            if mine: r.update(new=os.path.join(os.path.dirname(r['rel']), mine + r['p']['ext']), state='ok', why='Named by you', named=True)
            continue
        s, es = r['got']; own = r['p']['title']; names = [show['eps'].get((s, e), '') for e in es]; ext = r['p']['ext']
        title = clean(join_titles(names) if any(not generic(n) for n in names) else (own if not generic(own) else names[0] or own))
        d = '' if len(parts) < 3 else 'Specials' if s == 0 else fill(parts[1], {**whole, **numbers('', s, es)}) if many or not flat else ''
        file = lambda t: fill(parts[-1], {**whole, **numbers(parts[-1], s, es), 'title': t})
        room = min(250, 250 - root_len - len(top) - len(d)) - len(file('')) - len(ext) - 3
        if len(title) > room: title = clean(title[:max(room, 0)].rsplit(' ', 1)[0])
        r['new'] = os.path.join(d, (mine or file(title)) + ext)
        if mine: r.update(state='ok', why='Named by you', named=True)
    # two files for one episode: one takes the new name (the one that has it already, else a numbered one, else the larger); the other is left for a person to decide
    same = collections.defaultdict(list)
    for r in rows:
        if r['got'] and not r.get('named'): same[r['got'][0], r['got'][1][0]].append(r)
    for g in same.values():
        if len(g) > 1:
            g.sort(key=lambda r: (r['new'].lower() != r['rel'].lower(), r['state'] != 'ok', not r['p']['eps'], -files[r['rel']]))
            for r in g: r.update(state='check', why='Two files are the same episode. ' + ('This one gets the new name' if r is g[0] else 'This one keeps its current name'), dup=True)
            for r in g[1:]: r['new'] = r['rel']; r['got'] = None
    taken = {r['new'].lower() for r in rows}; vids = sorted(rows, key=lambda r: -len(r['p']['stem']))
    for f in sorted(files):
        if f in byrel: continue
        d, n = os.path.split(f); stem, ext = os.path.splitext(n); new, why = f, 'Not a video: moves with its folder'
        v = next((r for r in vids if (r['got'] or r.get('named')) and os.path.dirname(r['rel']) == d and (stem == r['p']['stem'] or n.startswith(r['p']['stem'] + '.'))), None)
        if v: new, why = os.path.splitext(v['new'])[0] + n[len(v['p']['stem']):], 'Goes with its episode'
        elif ext.lower() in SUBS:
            q = parse_file(f); v = next((r for r in vids if q['eps'] and r['got'] and r['got'] == (q['season'], q['eps'])), None)
            if v: new, why = os.path.splitext(v['new'])[0] + ext, 'Subtitles for this episode'
        if new != f and new.lower() in taken: new, why = f, 'Keeps its current name'
        taken.add(new.lower()); rows.append(dict(rel=f, new=new, state='ok', why=why, got=v['got'] if v else None, video=False))
    return dict(folder=folder, top=top, rows=rows)


# ---------------------------------------------------------------- moving files
def listing(d):
    out, st = {}, [d]
    while st:
        x = st.pop()
        with os.scandir(x) as it:
            for e in it:
                if e.is_dir(follow_symlinks=False): st.append(e.path)
                else: out[os.path.relpath(e.path, d)] = e.stat().st_size
    return out


def rename(a, b):
    """Rename that never replaces an existing file (a change of capitals only is fine)."""
    if os.path.exists(b) and os.path.normcase(a) != os.path.normcase(b): raise FileExistsError(f'“{os.path.basename(b)}” already exists')
    patient(lambda: os.rename(a, b))


def do(steps, log):
    """Carry out steps, undoing all of them if any one fails."""
    done = []
    try:
        for s in steps:
            if s[0] == 'mkdir':
                if not os.path.isdir(s[1]): os.mkdir(s[1]); done.append(s)
            elif s[0] == 'rmdir':
                if os.path.isdir(s[1]) and not os.listdir(s[1]): os.rmdir(s[1]); done.append(s)
            else: rename(s[1], s[2]); done.append(s)
    except BaseException as e:
        left = undo(done)
        if left: raise RuntimeError(f'{e}. {len(left)} items could not be put back: see undo-log.jsonl') from None
        raise
    log(done); return done


def undo(steps, gone=()):
    """Reverse steps, newest first, passing over files that were deleted since. Returns those that could not be reversed."""
    left, gone = [], {os.path.normcase(g) for g in gone}
    for s in reversed(steps):
        try:
            if s[0] == 'mkdir':
                if os.path.isdir(s[1]) and not os.listdir(s[1]): os.rmdir(s[1])
            elif s[0] == 'rmdir': os.makedirs(s[1], exist_ok=True)
            elif os.path.normcase(s[2]) in gone and not os.path.exists(s[2]): gone.add(os.path.normcase(s[1]))
            else: rename(s[2], s[1])
        except OSError: left.append(s)
    return left


def steps_for(root, pl):
    """The renames that turn the folder as it is now into the plan."""
    old, new = os.path.join(root, pl['folder']), os.path.join(root, pl['top']); steps = []; same = os.path.normcase(old) == os.path.normcase(new)
    merge = not same and os.path.isdir(new)
    if old != new and not merge: steps.append(['move', old, new])
    base = old if merge or old == new else new
    moves = [(os.path.join(base, r['rel']), os.path.join(new, r['new'])) for r in pl['rows']]; moves = [(a, b) for a, b in moves if a != b]
    if not moves and not merge: return steps
    # checks against what is on disk now, before anything is touched
    now = {os.path.normcase(os.path.join(base, f)) for f in listing(old)}; there = {os.path.normcase(os.path.join(new, f)) for f in listing(new)} if merge else now
    leaving = {os.path.normcase(a) for a, _ in moves}; seen = set()
    for a, b in moves:
        k = os.path.normcase(b)
        if os.path.normcase(a) not in now: raise FileNotFoundError(f'“{os.path.basename(a)}” has moved. Rescan and try again')
        if k in seen or (k in there and k not in leaving): raise FileExistsError(f'“{os.path.basename(b)}” already exists in “{pl["top"]}”')
        seen.add(k)
    dirs, made = [], set()
    for _, b in moves:
        d = os.path.dirname(b); chain = []
        while len(d) > len(new) and d not in made: made.add(d); chain.append(d); d = os.path.dirname(d)
        dirs += reversed(chain)
    steps += [['mkdir', d] for d in dirs]; late = []
    for i, (a, b) in enumerate(moves):
        if os.path.normcase(b) in leaving and os.path.normcase(a) != os.path.normcase(b): t = f'{a}.tvsort{i}'; steps.append(['move', a, t]); late.append(['move', t, b])
        else: late.append(['move', a, b])
    steps += late; empty = set()
    for a, _ in moves:
        d = os.path.dirname(a)
        while len(d) > len(base): empty.add(d); d = os.path.dirname(d)
    if merge: empty.add(old)
    return steps + [['rmdir', d] for d in sorted(empty, key=len, reverse=True)]
