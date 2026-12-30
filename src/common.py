"""Small things both sides use."""
import json, os, shutil, time

SKIP = '_.#@$'                                                       # folders starting with these belong to other programs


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
