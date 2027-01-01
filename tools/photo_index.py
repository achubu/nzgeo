"""Index every Crown Aerial Film Library photo by location, for the Retrolens list.

Usage: LINZ_DATA_KEY=... python3 tools/photo_index.py OUT_DIR

Reads LINZ Data Service layer 51002 (CC BY 4.0) and writes one small file per 16 km square. The key is
only used here, never written to the output, and never printed.
"""
import collections, json, os, pathlib, shutil, sys, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
KEY = os.environ.get('LINZ_DATA_KEY', '').strip()
OUT = pathlib.Path(sys.argv[1]); TMP = OUT.with_name(OUT.name + '.part')
PAGE, E0, N1, B = 20000, 1_000_000, 6_250_000, 16000
if not KEY:
    sys.exit('No key: the LINZ_DATA_API secret is missing or empty')


def page(start):
    url = (f'https://data.linz.govt.nz/services;key={KEY}/wfs?service=WFS&version=2.0.0&request=GetFeature'
           f'&typeNames=layer-51002&srsName=EPSG:2193&outputFormat=json&sortBy=sufi&count={PAGE}&startIndex={start}')
    why = ''
    for wait in (2, 6, 15, 30, 0):
        try:
            with urllib.request.urlopen(url, timeout=300) as r:
                return json.load(r)['features']
        except urllib.error.HTTPError as e:
            why = f'HTTP {e.code}'
            if e.code in (401, 403): break
        except Exception as e:
            why = type(e).__name__
        time.sleep(wait)
    raise SystemExit(f'LINZ refused or failed at photo {start}: {why}')


def add(features, blocks):
    n = 0
    for f in features:
        p = {k.lower(): v for k, v in f['properties'].items()}; g = (f.get('geometry') or {}).get('coordinates')
        sn, run, no = (str(p.get(k) if p.get(k) is not None else '').strip() for k in ('survey', 'run', 'photo_no'))
        if not (g and sn and run and no): continue
        while isinstance(g[0][0], list): g = g[0]
        pts = [(round(x), round(y)) for x, y, *_ in g]
        if pts[0] == pts[-1]: pts.pop()
        xs, ys = [x for x, _ in pts], [y for _, y in pts]
        if len(pts) < 3 or max(xs) - min(xs) > 60000 or max(ys) - min(ys) > 60000: continue
        sn = sn.upper() if sn.upper().startswith('SN') else 'SN' + sn
        flat = [pts[0][0], pts[0][1]] + [v for x, y in pts[1:] for v in (x - pts[0][0], y - pts[0][1])]
        head = (sn, int(p['scale']) if p.get('scale') else None, str(p['date'])[:10] if p.get('date') else None)
        for bx in range((min(xs) - E0) // B, (max(xs) - E0) // B + 1):
            for by in range((N1 - max(ys)) // B, (N1 - min(ys)) // B + 1):
                blocks[bx, by][head].append([run, no, *flat])
        n += 1
    return n


def main():
    blocks = collections.defaultdict(lambda: collections.defaultdict(list)); total = start = 0
    first = page(0); print('fields:', ', '.join(sorted(first[0]['properties'])), flush=True)
    total += add(first, blocks); start = PAGE
    with ThreadPoolExecutor(3) as ex:
        while len(first) == PAGE:
            got = list(ex.map(page, range(start, start + 3 * PAGE, PAGE))); start += 3 * PAGE
            for g in got: total += add(g, blocks)
            first = got[-1]; print(f'{total:,} photos', flush=True)
    if total < 500_000:
        sys.exit(f'Only {total:,} photos arrived, expected about 700,000')
    write(blocks, total)


def write(blocks, total):
    shutil.rmtree(TMP, ignore_errors=True); TMP.mkdir(parents=True); size = 0
    for (bx, by), d in blocks.items():
        t = json.dumps([[*h, v] for h, v in d.items()], separators=(',', ':')); size += len(t)
        (TMP / f'{bx}_{by}.json').write_text(t)
    (TMP / 'index.json').write_text(json.dumps({'photos': total, 'made': time.strftime('%Y-%m-%d')}))
    shutil.rmtree(OUT, ignore_errors=True); TMP.rename(OUT)
    print(f'{total:,} photos in {len(blocks):,} files, {size / 1e6:.0f} MB')


if __name__ == '__main__':
    main()
