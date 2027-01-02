"""Keep our own copies of lined-up photos, repacked smaller without changing the picture.

Usage: python3 tools/store_photos.py [NAME ...]

Copies the named photos, then asks the service to clear out old copies and repacks any that visitors caused to be
copied since last time. It never brings back copies that have expired.
Repacking needs jpegtran and Pillow, and only works inside this repository's publish workflow.
"""
import collections, io, json, os, pathlib, shutil, subprocess, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from PIL import Image, ImageChops
ROOT = pathlib.Path(__file__).parent.parent
SERVICE = (ROOT / 'data/service.txt').read_text().strip()
UA = {'User-Agent': 'nzgeo photo copy'}
saved = [0, 0]; token = [0, '']


def call(method, name='', data=None, headers={}):
    return urllib.request.urlopen(urllib.request.Request(SERVICE + (name if name.startswith('/') else f'/photo/{name}'), data=data, headers={**UA, **headers}, method=method), timeout=90)


def proof():
    """A token from GitHub that says which workflow this is. Lasts a few minutes."""
    if time.time() - token[0] > 180:
        q = urllib.request.Request(os.environ['ACTIONS_ID_TOKEN_REQUEST_URL'] + '&audience=nzgeo-photos', headers={'Authorization': 'Bearer ' + os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']})
        with urllib.request.urlopen(q, timeout=30) as r: token[:] = [time.time(), json.load(r)['value']]
    return {'Authorization': 'Bearer ' + token[1], 'Content-Type': 'image/jpeg'}


def squeeze(b):
    im = Image.open(io.BytesIO(b)); args = ['jpegtran', '-copy', 'none', '-optimize', '-progressive']
    if im.mode == 'RGB':
        r, g, c = im.split()
        if max(ImageChops.difference(r, g).getextrema()[1], ImageChops.difference(g, c).getextrema()[1]) <= 2: args.append('-grayscale')
    out = subprocess.run(args, input=b, capture_output=True, check=True).stdout; new = Image.open(io.BytesIO(out))
    a, z = (im.convert('L'), new.convert('L')) if '-grayscale' in args else (im, new.convert(im.mode))
    d = ImageChops.difference(a, z).getextrema(); worst = max(v[1] for v in d) if isinstance(d[0], tuple) else d[1]
    if new.size != im.size or worst > (1 if '-grayscale' in args else 0): raise ValueError(f'picture changed by {worst}')
    return out if len(out) < len(b) else b


def keep(name):
    at = '?at=' + (json.loads((ROOT / f'data/aligned/{name}.json').read_text()).get('site') or ''); why = ''
    for k in range(3):
        try:
            with call('GET', name + at) as r: b, state = r.read(), r.headers.get('x-copy')
            if state not in ('stored', 'new', 'packed'): return state or 'not kept'
            if state == 'new': time.sleep(3)
            out = squeeze(b); call('PUT', name + at, out, proof()).close(); saved[0] += len(b); saved[1] += len(out)
            return 'repacked'
        except ValueError as e: return str(e)
        except Exception as e: why = f'failed {getattr(e, "code", type(e).__name__)}'
        time.sleep(3 * k + 2)
    return why


def run(names, what):
    saved[:] = [0, 0]
    with ThreadPoolExecutor(3) as ex: got = list(ex.map(keep, names))
    print(f'{what}:', dict(collections.Counter(got)), f'| {saved[0] / 1e6:.1f} MB -> {saved[1] / 1e6:.1f} MB' if saved[0] else '')
    for n, g in zip(names, got):
        if g != 'repacked': print('  ', n, g)


if __name__ == '__main__':
    with call('GET', '/') as r: state = json.load(r)
    if not state.get('storage'): sys.exit(print('Storage is not switched on, so nothing was copied'))
    if not shutil.which('jpegtran') or not os.environ.get('ACTIONS_ID_TOKEN_REQUEST_URL'): sys.exit('This only works inside the publish workflow')
    known = json.loads((ROOT / 'data/aligned/index.json').read_text())['photos']; names = [n for n in sys.argv[1:] if n in known]; proof()
    if names: run(names, 'new copies')
    with call('POST', '/tidy', b'', proof()) as r: t = json.load(r)
    print(f"storage: {t['photos']} photos, {t['bytes'] / 1e6:.0f} MB, {t['removed']} removed from {t['cleared']} older addresses to make room")
    todo = [n for n in t['todo'] if n in known and n not in names][:400]
    if todo: run(todo, 'updated copies')
