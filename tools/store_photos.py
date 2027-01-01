"""Keep our own copies of lined-up photos, repacked smaller without changing the picture.

Usage: python3 tools/store_photos.py [NAME ...]   (default: every lined-up photo)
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
    return urllib.request.urlopen(urllib.request.Request(f'{SERVICE}/photo/{name}' if name else SERVICE + '/', data=data, headers={**UA, **headers}, method=method), timeout=90)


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
    why = ''
    for k in range(3):
        try:
            with call('HEAD', name) as r: state = r.headers.get('x-copy') or 'not kept'
            if state not in ('stored', 'new') or not can: return state
            with call('GET', name) as r: b = r.read()
            out = squeeze(b); call('PUT', name, out, proof()).close(); saved[0] += len(b); saved[1] += len(out)
            return 'repacked'
        except ValueError as e: return str(e)
        except Exception as e: why = f'failed {getattr(e, "code", type(e).__name__)}'
        time.sleep(3 * k + 2)
    return why


if __name__ == '__main__':
    with call('GET') as r: state = json.load(r)
    if not state.get('storage'): sys.exit(print('Storage is not switched on, so nothing was copied'))
    can = bool(shutil.which('jpegtran') and os.environ.get('ACTIONS_ID_TOKEN_REQUEST_URL'))
    known = json.loads((ROOT / 'data/aligned/index.json').read_text())['photos']
    names = [n for n in (sys.argv[1:] or known) if n in known]
    if can: proof()
    with ThreadPoolExecutor(3) as ex: got = list(ex.map(keep, names))
    print('copies:', dict(collections.Counter(got)), f'| {saved[0] / 1e6:.1f} MB -> {saved[1] / 1e6:.1f} MB' if saved[0] else '')
    for n, g in zip(names, got):
        if g not in ('stored', 'new', 'packed', 'repacked'): print('  ', n, g)
