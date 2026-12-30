"""Matching films on TMDB. A film's id is its TMDB path ("movie/949"), so the odd mini-series or TV play in a film folder works too."""
import math, re
from concurrent.futures import ThreadPoolExecutor
from filetags import grams, norm, runtime_gap

ENGLISH = {'US', 'GB', 'CA', 'AU', 'IE', 'NZ'}
ID = re.compile(r'movie/\d+|tv/\d+(?:/season/\d+/episode/\d+)?')
POOL = ThreadPoolExecutor(12)


def year_of(d): return int((d or '0')[:4] or 0) or None


def brief(x, kind='movie'):
    """One line of a TMDB result list."""
    if 'episode_number' in x: i = f"tv/{x['show_id']}/season/{x['season_number']}/episode/{x['episode_number']}"
    else: i = f"{kind}/{x['id']}"
    return dict(id=i, title=x.get('title') or x.get('name') or '?', original=x.get('original_title') or x.get('original_name') or '',
                year=year_of(x.get('release_date') or x.get('first_air_date') or x.get('air_date')), votes=x.get('vote_count') or 0, poster=x.get('poster_path') or x.get('still_path'), about=(x.get('overview') or '')[:300])


def search(db, q, year=None, kind='movie'):
    r = db.get('/search/' + kind, query=q, language='en-US', **({'year': year} if year else {})) or {}
    return [brief(x, x.get('media_type') or kind) for x in r.get('results', []) if x.get('media_type') != 'person']


def film(db, i):
    """Everything needed to tag and show one film."""
    if not ID.fullmatch(i or ''): return None
    movie, ep = i.startswith('movie'), 'episode' in i
    d = db.get('/' + i, language='en-US', append_to_response='credits,alternative_titles' if movie else 'external_ids' if ep else 'external_ids,aggregate_credits')
    if not d: return None
    f = brief({**d, 'show_id': i.split('/')[1]}, i.split('/')[0]); f['id'] = i
    crew = d.get('crew') or (d.get('credits') or {}).get('crew') or (d.get('aggregate_credits') or {}).get('crew') or []
    who = [c['name'] for c in crew if c.get('job') == 'Director' or any(j.get('job') == 'Director' for j in c.get('jobs', []))]
    alts = (d.get('alternative_titles') or {}).get('titles', []); mins = d.get('runtime') or None
    if not movie and not ep and d.get('episode_run_time'): mins = d['episode_run_time'][0] * (d.get('number_of_episodes') or 1)
    english = [f['title']] + [a['title'] for a in alts if a.get('iso_3166_1') in ENGLISH and not a.get('type')]
    f.update(mins=mins, director=', '.join(dict.fromkeys(who[:10])), imdb=d.get('imdb_id') or (d.get('external_ids') or {}).get('imdb_id') or '',
             english=english, names=list(dict.fromkeys(filter(None, [*english, f['original'], *(a['title'] for a in alts)]))))
    return f


def by_imdb(db, tt):
    """The TMDB entry for an IMDb ID, as one result line."""
    r = db.get('/find/' + tt, keep_days=150, external_source='imdb_id', language='en-US') or {}
    for k, kind in (('movie_results', 'movie'), ('tv_results', 'tv'), ('tv_episode_results', 'tv')):
        if r.get(k):
            f = brief(r[k][0], kind)
            if 'episode' in f['id'] and not f['poster']: f['poster'] = ((db.get('/tv/' + f['id'].split('/')[1], language='en-US') or {}).get('poster_path'))
            return {**f, 'imdb': tt}


def tags(f, title, year):
    """What to write. Keeps the file name's own English title and its year where TMDB agrees."""
    own = title and any(norm(title) == norm(t) for t in f['english'])
    y = year if year and f['year'] and abs(int(year) - f['year']) <= 1 else str(f['year'] or year or '')
    same = [f['title'], *f['english'], title] if own else [f['title']]; same = [t for t in same if norm(t) == norm(title)] if own else same
    return {'title': max(same, key=lambda t: sum(ord(c) > 191 for c in t)), 'comment': '', 'year': y, 'director': f['director'], 'imdb': f['imdb']}


def sim(a, b):
    a, b = norm(a), norm(b)
    if not a or not b: return 0
    if a == b: return 1
    g, h = grams(a), grams(b); s = 2 * len(g & h) / (len(g) + len(h))
    return max(s, .8) if min(len(a), len(b)) > 4 and (a.startswith(b + ' ') or b.startswith(a + ' ')) else s


def candidates(db, title, year, secs, most=8, wide=False):
    """Likely films, best first, with full details."""
    qs = [(title, year), (title, None)] if year else [(title, None)]; seen = {}
    if wide:                                                     # TMDB's search forgives little, so also try parts of the title
        bare = re.sub(r'^(the|a|an) ', '', title, flags=re.I); words = bare.split()
        for t in (bare, re.split(r'\s*[:(]\s*|\s+-\s+', bare)[0], ' '.join(words[:-1]), ' '.join(words[1:]), max(words, key=len, default='')):
            if len(t) > 2 and (t, year) not in qs: qs.append((t, year))
    found = list(POOL.map(lambda q: search(db, *q), qs))
    if wide and year:                                            # misspelt titles: compare with the best known films around that year
        pages = [(y, p) for y in (int(year), int(year) - 1, int(year) + 1) for p in ((1, 2, 3, 4, 5) if y == int(year) else (1, 2))]
        known = POOL.map(lambda a: db.get('/discover/movie', language='en-US', primary_release_year=a[0], sort_by='vote_count.desc', page=a[1]) or {}, pages)
        found.append([f for r in known for f in map(brief, r.get('results', [])) if max(sim(title, f['title']), sim(title, f['original'])) >= .4][:12])
    for rank_from, res in enumerate(found):
        for n, f in enumerate(res):
            f['rank'] = n + min(rank_from, 6) * 3; seen.setdefault(f['id'], f)
    y = int(year) if year else None; dy = lambda f: min(abs(f['year'] - y), 6) if y and f['year'] else 6 if y else 0
    s = lambda f: max(sim(title, f['title']), sim(title, f['original']))
    ranked = sorted(seen.values(), key=lambda f: s(f) * 60 - dy(f) * 10 - f['rank'] * (2 if s(f) < .5 else .3) + math.log10(f['votes'] + 1) * 4, reverse=True)
    if not ranked: return []
    first = ranked[:most] + [f for f in ranked[most:] if s(f) == 1][:6] if wide else ([f for f in ranked if s(f) == 1 or s(f) > .6 and dy(f) <= 1] or ranked)[:4] if s(ranked[0]) == 1 and dy(ranked[0]) <= 1 else ranked[:6]
    out = []
    for f in POOL.map(lambda f: film(db, f['id']), first):
        if not f: continue
        gap = runtime_gap(f['mins'], (secs or 0) / 60); f['gap'] = gap; f['dy'] = dy(f); f['sim'] = max(sim(title, t) for t in f['names'])
        f['score'] = f['sim'] * 100 - f['dy'] * 6 - (10 if gap is None else min(gap, .5) * 60) + math.log10(f['votes'] + 1) * 4 - (0 if f['id'].startswith('movie') else 4); out.append(f)
    return sorted(out, key=lambda f: -f['score'])[:most]


def auto(db, title, year, secs):
    """(film or None, reason, candidates). Only returns a film when the match is safe to apply unseen."""
    if not year: return None, 'No usable year in the filename', []
    c = candidates(db, title, year, secs); bare = lambda s: re.sub(r'^(the|a|an) ', '', norm(s))
    near = [f for f in c if f['dy'] <= 1]; rows = [f for f in near if f['sim'] == 1]
    if not rows: rows = [f for f in near if f['dy'] == 0 and any(bare(title) == bare(t) for t in f['names']) and (1 if f['gap'] is None else f['gap']) <= .06]
    if not rows: return None, 'No film with this title and year', c
    order = lambda f: (f['dy'], -f['votes']); fits = lambda f, by: f['gap'] is not None and f['gap'] <= by
    pool = sorted((f for f in rows if fits(f, .12)), key=order) or sorted((f for f in rows if f['gap'] is None and f['dy'] == 0), key=order)
    famous = max(rows, key=lambda f: (f['dy'] == 0, f['votes']))
    if not pool and any(f['sim'] == 1 and fits(f, .12) for f in c): return None, 'A film with the same name fits its running time better', c
    if not pool:                                                 # extended or cut versions: well known, right year, and no namesake
        if famous['dy'] == 0 and famous['votes'] >= 40 and fits(famous, .38) and (secs or 0) / 60 > famous['mins'] and all(f['votes'] * 20 < famous['votes'] for f in rows if f is not famous): return famous, '', c
        return None, 'Its running time does not agree with TMDB', c
    best = pool[0]
    if famous is not best and famous['dy'] == 0 and famous['votes'] >= 20 and famous['votes'] > 3 * best['votes']: return None, 'Several films share this title and year', c
    if any(f['votes'] * 5 > best['votes'] and f['dy'] == best['dy'] for f in pool[1:]): return None, 'Several films share this title and year', c
    if any(f['votes'] > 20 * best['votes'] + 20 and f['dy'] <= 1 for f in rows): return None, 'Several films share this title', c
    if best['dy'] and best['votes'] < 40 and len(rows) > 1 or best['dy'] and best['votes'] < 5: return None, 'The year does not quite agree, and few people know this film', c
    if best['votes'] < 10 and any(f['sim'] > .7 and f['dy'] == 0 and f['votes'] > 5 * best['votes'] + 10 and fits(f, .06) for f in near if f not in rows): return None, 'A better known film has a very similar title', c
    if best['gap'] is None and best['votes'] < 10: return None, 'Little known film with no running time to compare', c
    return best, '', c
