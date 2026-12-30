"""How files are named: turns a format such as "{title} ({year})" into a safe Windows path. A \\ in a format makes a folder."""
import re

FIELDS = {'films': ('title', 'year', 'director', 'imdb', 'tmdb'), 'tv': ('show', 'year', 'season', 'ss', 'episode', 'ee', 'title', 'imdb', 'tmdb')}
DEFAULT = {'films': '', 'tv': r'{show} ({year})\Season {season}\{show} - S{ss}E{ee} - {title}'}      # films keep their names unless a format is chosen
TOKEN = re.compile(r'\{([a-z]+)\}')


def clean(s):
    """Make a title safe as a Windows name. A colon becomes ';' as in the film library."""
    s = re.sub(r'(?<=\d):(?=\d)', '.', s).replace('’', "'").replace('‘', "'").replace(':', ';').replace('"', "'").replace('“', "'").replace('”', "'").replace('…', '...')
    s = re.sub(r'\s*[/\\|]\s*', '-', s) if re.search(r'\d\s*/\s*\d', s) else re.sub(r'\s*[/\\|]\s*', ' - ', s)
    s = re.sub(r'[?*\x00-\x1f]', '', re.sub(r'[<>]', '-', s)); s = re.sub(r'\s+', ' ', s).strip().rstrip('. ')
    return s + '_' if re.fullmatch(r'(?i)(con|prn|aux|nul|com\d|lpt\d)', s) else s


def check(side, f):
    """The format, tidied up. Raises ValueError saying what is wrong with it."""
    f = re.sub(r'\s*[\\/]+\s*', r'\\', str(f).strip()).strip('\\')
    if not f: return DEFAULT[side]
    if len(f) > 200: raise ValueError('That format is too long')
    parts = f.split('\\'); used = [set(TOKEN.findall(p)) for p in parts]; plain = TOKEN.sub('', f)
    for t in set().union(*used):
        if t not in FIELDS[side]: raise ValueError(f'{{{t}}} is not a field. Use ' + ', '.join('{%s}' % x for x in FIELDS[side]))
    if re.search(r'[<>:"|?*\x00-\x1f]', plain): raise ValueError('Windows does not allow < > : " | ? * in names')
    if any(p[0] in '_.@#$' for p in parts[:-1]): raise ValueError('A folder name cannot start with _ . @ # or $, because Reelabel skips those folders')
    if side == 'films':
        if len(parts) > 3: raise ValueError('Use at most two folders')
        if 'title' not in used[-1]: raise ValueError('The file name needs {title}')
        return f
    if not 2 <= len(parts) <= 3: raise ValueError('Use a show folder, then a season folder if you like, then the file name, separated by \\')
    if 'show' not in used[0] or used[0] - {'show', 'year', 'imdb', 'tmdb'}: raise ValueError('The first folder is for the whole show: it needs {show}, and cannot use season, episode or title')
    if len(parts) == 3 and (not used[1] & {'season', 'ss'} or used[1] & {'episode', 'ee', 'title'}): raise ValueError('The second folder is for a season: it needs {season} or {ss}, and cannot use episode or title')
    if not used[-1] & {'episode', 'ee'}: raise ValueError('The file name needs {episode} or {ee}')
    if not used[-1] & {'season', 'ss'}: raise ValueError('The file name needs {season} or {ss}, so that episodes of different seasons never share a name')
    return f


def fill(part, values):
    """One folder or file name. Brackets and dashes around an empty field are left out."""
    s = TOKEN.sub(lambda m: clean(str(values.get(m[1]) or '')) or '\0', part)
    s = re.sub(r'\s*[(\[{][^()\[\]{}]*\0[^()\[\]{}]*[)\]}]', '', s)
    s = re.sub(r'^\0[\s\-–_,.]*', '', s); s = re.sub(r'[\s\-–_,.]*\0', '', s)
    s = re.sub(r'\s+', ' ', s).strip().rstrip('. ')
    return s + '_' if re.fullmatch(r'(?i)(con|prn|aux|nul|com\d|lpt\d)', s) else s


def numbers(part, season, eps):
    """The season and episode fields. Two episodes in one file become S01E01-E02, or 1x01-02."""
    join = '-E' if re.search(r'e\{(?:ee|episode)\}', part, re.I) else '-'; more = len(eps) > 1
    return {'season': str(season), 'ss': f'{season:02}', 'episode': str(eps[0]) + (f'{join}{eps[-1]}' if more else ''), 'ee': f'{eps[0]:02}' + (f'{join}{eps[-1]:02}' if more else '')}


def example(side, f, flat=True):
    f = check(side, f)
    if side == 'films':
        if not f: return ['Films keep the names they have']
        return ['\\'.join(filter(None, (fill(p, dict(title='Heat', year='1995', director='Michael Mann', imdb='tt0113277', tmdb='949')) for p in f.split('\\')))) + '.mkv']
    out = []
    for show, year, imdb, tmdb, s, e, title, many in (('The Wire', 2002, 'tt0306414', 1438, 1, [2], 'The Detail', True), ('Chernobyl', 2019, 'tt7366338', 87108, 1, [1], '1:23:45', False)):
        p = f.split('\\'); v = dict(show=show, year=year, imdb=imdb, tmdb=tmdb); d = [fill(p[1], {**v, **numbers('', s, e)})] if len(p) == 3 and (many or not flat) else []
        out.append('\\'.join([fill(p[0], v), *d, fill(p[-1], {**v, **numbers(p[-1], s, e), 'title': title})]) + '.mkv')
    return out
