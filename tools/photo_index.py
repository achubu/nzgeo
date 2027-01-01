"""Index every Crown Aerial Film Library photo by location, for the Retrolens list.

Usage: LINZ_DATA_KEY=... python3 tools/photo_index.py OUT_DIR

Reads LINZ Data Service layer 51002 (CC BY 4.0) and writes one small file per 16 km square. The key is
only used here, never written to the output, and never printed.
"""
import collections, json, math, os, pathlib, shutil, sys, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
KEY = os.environ.get('LINZ_DATA_KEY', '').strip()
OUT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else 'photos'); TMP = OUT.with_name(OUT.name + '.part')
PAGE, E0, N1, B, PAD = 20000, 1_000_000, 6_250_000, 16000, 1000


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


stats, samples = collections.Counter(), {}


def nztm(lat, lng):
    a, f, r = 6378137, 1 / 298.257222101, math.pi / 180
    e2 = f * (2 - f); e4, e6, p = e2 ** 2, e2 ** 3, lat * r
    s, c, t = math.sin(p), math.cos(p), math.tan(p)
    m = a * ((1 - e2 / 4 - 3 * e4 / 64 - 5 * e6 / 256) * p - 3 / 8 * (e2 + e4 / 4 + 15 * e6 / 128) * math.sin(2 * p)
             + 15 / 256 * (e4 + 3 * e6 / 4) * math.sin(4 * p) - 35 * e6 / 3072 * math.sin(6 * p))
    n, T, C, A = a / math.sqrt(1 - e2 * s * s), t * t, e2 / (1 - e2) * c * c, (lng - 173) * r * c
    return (1.6e6 + .9996 * n * (A + (1 - T + C) * A ** 3 / 6), 1e7 + .9996 * (m + n * t * (A * A / 2 + (5 - T + 9 * C) * A ** 4 / 24)))


def square(p):
    """No mapped outline: use a circle-sized octagon around the photo centre (film is 23 cm wide)."""
    try:
        lat, lng, half = float(p['photocentre_lat']), float(p['photocentre_lon']) % 360, int(p['scale']) * .115
    except (KeyError, TypeError, ValueError):
        return None
    if not (-48 < lat < -33 and 165 < lng < 180 and 50 < half < 20000): return None
    e, n = nztm(lat, lng)
    return [[e + half * math.cos(k * math.pi / 4), n + half * math.sin(k * math.pi / 4)] for k in range(8)]


def add(features, blocks):
    n = 0
    for f in features:
        p = {k.lower(): v for k, v in f['properties'].items()}; g = (f.get('geometry') or {}).get('coordinates')
        sn, run, no = (str(p.get(k) if p.get(k) is not None else '').strip() for k in ('survey', 'run', 'photo_no'))
        # released_filename is set once a scan is public, and names its folder on Retrolens
        name = str(p.get('released_filename') or '').strip().replace('\\', '/').split('/')[-1].rsplit('.', 1)[0]
        stats['received'] += 1; stats['released name'] += bool(name); stats['run and number'] += bool(run and no)
        stats[f"scanned={p.get('scanned')}"] += 1; samples.setdefault((bool(name), bool(run and no), p.get('scanned')), {k: p.get(k) for k in ('survey', 'run', 'photo_no', 'released_filename', 'photocentre_lat', 'photocentre_lon', 'scale', 'date')})
        if not g: stats['no outline'] += 1; g = square(p); stats['outline from photo centre'] += bool(g)
        if not (g and sn and (name or (run and no))): continue
        if sn.strip('SNsn') in ('', '0') and name.count('_') > 2: sn = name.split('_')[1]
        while isinstance(g[0], list) and isinstance(g[0][0], list): g = g[0]
        pts = [(round(x), round(y)) for x, y, *_ in g]
        if pts[0] == pts[-1]: pts.pop()
        xs, ys = [x for x, _ in pts], [y for _, y in pts]
        if len(pts) < 3 or max(xs) - min(xs) > 60000 or max(ys) - min(ys) > 60000: continue
        sn = sn.upper() if sn.upper().startswith('SN') else 'SN' + sn
        num = sn[2:]; link = 1 if name == f'Crown_{num}_{run}_{no}' else name or 0
        flat = [pts[0][0], pts[0][1]] + [v for x, y in pts[1:] for v in (x - pts[0][0], y - pts[0][1])]
        head = (sn, int(p['scale']) if p.get('scale') else None, str(p['date'])[:10] if p.get('date') else None)
        for bx in range((min(xs) - PAD - E0) // B, (max(xs) + PAD - E0) // B + 1):
            for by in range((N1 - max(ys) - PAD) // B, (N1 - min(ys) + PAD) // B + 1):
                blocks[bx, by][head].append([run, no, link, *flat])
        n += 1
    return n


def main():
    if not KEY:
        sys.exit('No key: the LINZ_DATA_API secret is missing or empty')
    blocks = collections.defaultdict(lambda: collections.defaultdict(list)); total = start = 0
    first = page(0); print('fields:', ', '.join(sorted(first[0]['properties'])), flush=True)
    total += add(first, blocks); start = PAGE
    with ThreadPoolExecutor(3) as ex:
        while len(first) == PAGE:
            got = list(ex.map(page, range(start, start + 3 * PAGE, PAGE))); start += 3 * PAGE
            for g in got: total += add(g, blocks)
            first = got[-1]; print(f'{total:,} photos', flush=True)
    print(dict(stats.most_common(14)))
    for k, v in samples.items(): print('sample', k, v)
    if stats['received'] < 650_000:
        sys.exit(f"Only {stats['received']:,} photos arrived, expected about 700,000")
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
