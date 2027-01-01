"""Ask the service to keep its own copy of lined-up photos. Usage: python3 tools/store_photos.py [NAME ...]  (default: all)"""
import collections, json, pathlib, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
ROOT = pathlib.Path(__file__).parent.parent
SERVICE = (ROOT / 'data/service.txt').read_text().strip()
UA = {'User-Agent': 'nzgeo photo copy'}


def ask(name):
    for k in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(f'{SERVICE}/photo/{name}', headers=UA, method='HEAD'), timeout=60) as r:
                return r.headers.get('x-copy') or 'not kept'
        except Exception as e: why = f'failed {getattr(e, "code", type(e).__name__)}'
        time.sleep(3 * k + 2)
    return why


if __name__ == '__main__':
    with urllib.request.urlopen(urllib.request.Request(SERVICE + '/', headers=UA), timeout=30) as r: state = json.load(r)
    if not state.get('storage'): sys.exit(print('Storage is not switched on, so nothing was copied'))
    known = json.loads((ROOT / 'data/aligned/index.json').read_text())['photos']
    names = [n for n in (sys.argv[1:] or known) if n in known]
    with ThreadPoolExecutor(3) as ex: got = list(ex.map(ask, names))
    print('copies:', dict(collections.Counter(got)))
    for n, g in zip(names, got):
        if g not in ('stored', 'new'): print('  ', n, g)
