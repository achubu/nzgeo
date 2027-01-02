"""Line Retrolens photos up with the map automatically, and keep the result as a database of matched points.

Usage: LINZ_BASEMAPS_KEY=... python3 tools/align.py "-41.15839,174.81938" ["lat,lng" or "address" ...]

For each photo around a site: find the rough turn and scale against the closest-dated aligned image
(LightGlue, then LoFTR if that fails), match again in detail, drop points that disagree with their
neighbours, and save what is left to data/aligned/NAME.json. The app fits each photo around whatever
address is being viewed, which copes with hills far better than one fit for the whole photo.

Models: DISK + LightGlue and LoFTR, all Apache-2.0, through kornia (Apache-2.0).
"""
import base64, collections, io, json, math, os, pathlib, re, sys, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
import cv2, numpy as np
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from photo_index import nztm

ROOT = pathlib.Path(__file__).parent.parent
DB = ROOT / 'data/aligned'
SITE = os.environ.get('SITE_URL', 'https://achubu.github.io/nzgeo/')
KEY = os.environ.get('LINZ_BASEMAPS_KEY', '').strip().lower()
EARTH = 40075016.686
UA = {'User-Agent': 'nzgeo photo alignment (github.com/achubu/nzgeo)'}


def get(url, timeout=60, tries=3):
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404): return None
        except Exception:
            pass
        time.sleep(2 * k + 1)
    return None


def world(lat, lng):
    r = math.radians(lat)
    return np.array([(lng + 180) / 360, (1 - math.log(math.tan(r) + 1 / math.cos(r)) / math.pi) / 2])


def geocode(text):
    m = re.fullmatch(r'\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*', text)
    if m: return float(m[1]), float(m[2])
    b = get('https://nominatim.openstreetmap.org/search?' + urllib.parse.urlencode({'format': 'jsonv2', 'countrycodes': 'nz', 'limit': 1, 'q': text}))
    r = json.loads(b) if b else []
    return (float(r[0]['lat']), float(r[0]['lon'])) if r else None


# ---------- images on the map ----------
def gray(img):
    return cv2.createCLAHE(3, (8, 8)).apply(img)


class Ortho:
    """A LINZ survey that is already lined up."""
    tiles = {}

    def __init__(self, row):
        self.id, self.name, self.start, self.end, self.gsd = row[:5]

    def tile(self, z, x, y):
        k = (self.id, z, x, y)
        if k not in self.tiles:
            b = get(f'https://basemaps.linz.govt.nz/v1/tiles/{self.id}/WebMercatorQuad/{z}/{x}/{y}.png?api={KEY}')
            im = cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_UNCHANGED) if b else None
            if im is None: out = None
            elif im.ndim == 2: out = (im, np.full(im.shape, 255, np.uint8))
            else: out = (cv2.cvtColor(im[:, :, :3], cv2.COLOR_BGR2GRAY), im[:, :, 3] if im.shape[2] == 4 else np.full(im.shape[:2], 255, np.uint8))
            self.tiles[k] = out
        return self.tiles[k]

    def render(self, x0, y0, w, h, z):
        """Window with its top left at world pixel x0, y0 of zoom z."""
        x0, y0 = int(x0), int(y0); img, mask = np.zeros((h, w), np.uint8), np.zeros((h, w), np.uint8)
        todo = [(x, y) for x in range(x0 // 256, (x0 + w - 1) // 256 + 1) for y in range(y0 // 256, (y0 + h - 1) // 256 + 1)]
        with ThreadPoolExecutor(8) as ex: got = list(ex.map(lambda t: self.tile(z, *t), todo))
        for (x, y), t in zip(todo, got):
            if t is None: continue
            a, b = x * 256 - x0, y * 256 - y0
            X0, Y0, X1, Y1 = max(a, 0), max(b, 0), min(a + 256, w), min(b + 256, h)
            for dst, src in ((img, t[0]), (mask, t[1])): dst[Y0:Y1, X0:X1] = src[Y0 - b:Y1 - b, X0 - a:X1 - a]
        return img, mask


class Film:
    """A scan from Retrolens. tie = [[image x, image y, world x, world y], ...] once aligned."""

    def __init__(self, info, img):
        self.__dict__.update(info); self.img = gray(img); self.h, self.w = img.shape; self.tie = None; self.name = info['stem']
        self.start = self.end = info['date']
        self.mask = np.zeros_like(img); b = int(min(img.shape) * .05); self.mask[b:-b, b:-b] = 255

    def render(self, x0, y0, w, h, z):
        x0, y0 = int(x0), int(y0); S = 256 * 2 ** z
        M = local_fit(self.tie, np.array([(x0 + w / 2) / S, (y0 + h / 2) / S]), self.lat)[0]
        return warp(self, M, x0, y0, w, h, z)


def warp(f, M, x0, y0, w, h, z):
    A = M * 256 * 2 ** z; A = A.copy(); A[0, 2] -= x0; A[1, 2] -= y0
    return cv2.warpAffine(f.img, A, (w, h), flags=cv2.INTER_AREA), cv2.warpAffine(f.mask, A, (w, h), flags=cv2.INTER_NEAREST)


# ---------- fitting ----------
def affine(src, dst, w=None):
    o, u = src.mean(0), dst.mean(0); s, t = np.abs(src - o).max() or 1, np.abs(dst - u).max() or 1
    A = np.c_[(src - o) / s, np.ones(len(src))]; B = (dst - u) / t
    if w is not None: q = np.sqrt(w)[:, None]; A, B = A * q, B * q
    X = np.linalg.lstsq(A, B, rcond=None)[0].T * t
    M = np.c_[X[:, :2] / s, X[:, 2]]; M[:, 2] += u - M[:, :2] @ o
    return M


def apply(M, p): return p @ M[:, :2].T + M[:, 2]


def local_fit(tie, at, lat, skip=None):
    """Affine fit weighted towards the ground around `at`. The app does the same sum."""
    T = np.asarray(tie, float); m = EARTH * math.cos(math.radians(lat)); d = np.hypot(*(T[:, 2:] - at).T) * m
    if skip is not None: d = np.where(skip, np.inf, d)
    keep = np.argsort(d)[:40]; keep = keep[np.isfinite(d[keep])]; s = max(250, d[keep][min(19, len(keep) - 1)])
    w = np.exp(-(d[keep] / s) ** 2); M = affine(T[keep, :2], T[keep, 2:], w)
    e = np.hypot(*(apply(M, T[keep, :2]) - T[keep, 2:]).T) * m
    return M, float(np.sqrt((w * e * e).sum() / w.sum()))


# ---------- matchers ----------
class Matchers:
    def __init__(self):
        import torch, kornia.feature as KF
        self.t, self.KF = torch, KF; torch.set_grad_enabled(False)
        self.disk = KF.DISK.from_pretrained('depth').eval(); self.lg = KF.LightGlueMatcher('disk').eval(); self.loftr = None

    def feats(self, img, mask, n=2048):
        im = self.t.from_numpy(gray(img)).float()[None, None].repeat(1, 3, 1, 1) / 255
        f = self.disk(im, n, window_size=5, score_threshold=0., pad_if_not_divisible=True)[0]; k = f.keypoints.numpy()
        ok = cv2.erode(mask, np.ones((9, 9), np.uint8))[np.clip(k[:, 1].astype(int), 0, mask.shape[0] - 1), np.clip(k[:, 0].astype(int), 0, mask.shape[1] - 1)] > 0
        return k[ok], f.descriptors[self.t.from_numpy(ok)], img.shape

    def glue(self, a, b):
        if min(len(a[0]), len(b[0])) < 16: return np.zeros((0, 4))
        L = lambda k: self.KF.laf_from_center_scale_ori(self.t.from_numpy(k)[None].float(), self.t.ones(1, len(k), 1, 1))
        _, i = self.lg(a[1], b[1], L(a[0]), L(b[0]), hw1=self.t.tensor(a[2]), hw2=self.t.tensor(b[2])); i = i.numpy()
        return np.c_[a[0][i[:, 0]], b[0][i[:, 1]]]

    def dense(self, a, am, b, bm):
        if self.loftr is None: self.loftr = self.KF.LoFTR(pretrained='outdoor').eval()
        s = min(1, 640 / max(*a.shape, *b.shape)); F = lambda i: self.t.from_numpy(gray(cv2.resize(i, None, fx=s, fy=s, interpolation=cv2.INTER_AREA))[:int(i.shape[0] * s) // 8 * 8, :int(i.shape[1] * s) // 8 * 8]).float()[None, None] / 255
        r = self.loftr({'image0': F(a), 'image1': F(b)}); c = r['confidence'].numpy() > .4
        P = np.c_[r['keypoints0'].numpy()[c], r['keypoints1'].numpy()[c]] / s
        at = lambda m, p: m[np.clip(p[:, 1].astype(int), 0, m.shape[0] - 1), np.clip(p[:, 0].astype(int), 0, m.shape[1] - 1)] > 0
        return P[at(am, P[:, :2]) & at(bm, P[:, 2:])]


def ground(f):
    """Window, zoom and the eight turned copies of a photo. Worked out once, then reused for every reference."""
    if not hasattr(f, 'turned'):
        mlat = math.cos(math.radians(f.lat)); span = f.span * 1.3; z = int(np.clip(math.floor(math.log2(EARTH * mlat / 256 / (span / 900))), 11, 17))
        S = 256 * 2 ** z; mpp = EARTH * mlat / S; n = int(span / mpp); x0, y0 = (f.centre * S - n / 2).astype(int); k = f.span / min(f.w, f.h) / mpp
        f.win, f.turned = (x0, y0, n, z, S, mpp), []
        for deg in range(0, 360, 45):
            a = math.radians(deg); s = int(math.hypot(f.w, f.h) * k) + 2; A = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]]) * k
            A = np.c_[A, s / 2 - A @ [f.w / 2, f.h / 2]]; f.turned.append([A, cv2.warpAffine(f.img, A, (s, s), flags=cv2.INTER_AREA), cv2.warpAffine(f.mask, A, (s, s), flags=cv2.INTER_NEAREST), None])
    return f.win


def coarse(mt, f, ref, log, dense=False):
    """Rough placement: try eight turns of the photo against the reference around its expected ground."""
    x0, y0, n, z, S, mpp = ground(f); R, rm = ref.render(x0, y0, n, n, z); best = (0, None)
    if (rm > 0).mean() < .35: return best
    rf = None if dense else mt.feats(R, rm)
    for t in f.turned:
        if dense: P = mt.dense(t[1], t[2], R, rm)
        else:
            if t[3] is None: t[3] = mt.feats(t[1], t[2])
            P = mt.glue(t[3], rf)
        best = max(best, rough(P, t[0], mpp, x0, y0, S), key=lambda r: r[0])
        if best[0] >= 120: break
    log.append(f"{ref.name[:34]}: {best[0]}{' LoFTR' if dense else ''}")
    return best


def rough(P, A, mpp, x0, y0, S):
    if len(P) < 8: return 0, None
    M, ok = cv2.estimateAffinePartial2D(P[:, :2].astype(np.float32), P[:, 2:].astype(np.float32), ransacReprojThreshold=max(3, 45 / mpp), maxIters=5000, confidence=.999)
    if M is None or not .6 < math.hypot(M[0, 0], M[1, 0]) < 1.65: return 0, None
    i = ok.ravel() > 0; q = P[i, 2:]; cells = len({tuple(c) for c in (q // (S and max(40, 450 / mpp))).astype(int)})
    if cells < 4: return 0, None
    src = (q * 0 + P[i, :2] - A[:, 2]) @ np.linalg.inv(A[:, :2]).T
    sim = cv2.estimateAffinePartial2D(src.astype(np.float32), q.astype(np.float32), ransacReprojThreshold=1e6)[0].astype(float)
    sim[:, 2] += [x0, y0]
    return int(i.sum()), sim / S


def fine(mt, f, ref, M, site):
    """Match in detail over tiles of ground, working outwards from the rough placement."""
    mlat = math.cos(math.radians(f.lat)); g = math.hypot(M[0, 0], M[1, 0]) * EARTH * mlat
    z = int(np.clip(round(math.log2(EARTH * mlat / 256 / g)), 12, 18)); S = 256 * 2 ** z; mpp = EARTH * mlat / S; T = 768
    box = apply(M, np.array([[0, 0], [f.w, 0], [f.w, f.h], [0, f.h]], float)) * S; lo, hi = box.min(0), box.max(0)
    nx, ny = (max(1, min(2, math.ceil(v / T))) for v in hi - lo); mids = [lo + (hi - lo) * [(i + .5) / nx, (j + .5) / ny] for i in range(nx) for j in range(ny)]
    mids.insert(0, np.clip(site * S, lo + T / 3, hi - T / 3)); out = []
    for c in mids:
        x0, y0 = (c - T / 2).astype(int); R, rm = ref.render(x0, y0, T, T, z); I, m = warp(f, M, x0, y0, T, T, z)
        if (rm > 0).mean() < .2 or (m > 0).mean() < .2: continue
        P = mt.glue(mt.feats(I, m), mt.feats(R, rm))
        if len(P) < 12: P = np.r_[P, mt.dense(I, m, R, rm)]
        if len(P): out.append(np.c_[apply(invert(M), (P[:, :2] + [x0, y0]) / S), (P[:, 2:] + [x0, y0]) / S])
    if not out: return None, 'no detail matches'
    P = np.concatenate(out); k = EARTH * mlat
    e = np.hypot(*(apply(M, P[:, :2]) - P[:, 2:]).T) * k; P = P[e < max(150, .06 * f.span)]
    for reach in (60, 25, 12): # each point must agree with the ground around it
        if len(P) < 30: return None, f'only {len(P)} points agree'
        D = np.hypot(*(P[:, None, 2:] - P[None, :, 2:]).transpose(2, 0, 1)) * k; near = np.argsort(D, 1)[:, 1:13]; B = affine(P[:, :2], P[:, 2:]); r = (P[:, 2:] - apply(B, P[:, :2])) * k
        P = P[np.hypot(*(r - np.median(r[near], 1)).T) < max(reach, 2.5 * g)]
    if len(P) < 30: return None, f'only {len(P)} points agree'
    B = affine(P[:, :2], P[:, 2:]); sv = np.linalg.svd(B[:, :2])[1]
    if sv[0] / sv[1] > 1.15 or np.linalg.det(B[:, :2]) <= 0: return None, 'shape is not believable'
    if len({tuple(c) for c in ((P[:, 2:] * S - lo) // ((hi - lo) / 4)).astype(int)}) < 4: return None, 'points are all in one corner'
    return thin(P, site, k), ''


def invert(M):
    R = np.linalg.inv(M[:, :2]); return np.c_[R, -R @ M[:, 2]]


def thin(P, site, k, most=400):
    """Spread the points out: at most three per cell, with smaller cells near the site."""
    seen, out = collections.Counter(), []
    for p in P[np.random.default_rng(1).permutation(len(P))]:
        c = 80 if math.hypot(*(p[2:] - site)) * k < 1000 else 250; q = (c, int(p[2] * k // c), int(p[3] * k // c)); seen[q] += 1
        if seen[q] <= 3: out.append(p)
    return np.array(out[:most])


def check(tie, site, lat):
    """Typical miss near the site, predicting each point from the others."""
    k = EARTH * math.cos(math.radians(lat)); d = np.hypot(*(tie[:, 2:] - site).T) * k; miss = []
    for i in np.argsort(d)[:25]:
        M = local_fit(tie, tie[i, 2:], lat, np.arange(len(tie)) == i)[0]; miss.append(math.hypot(*(apply(M, tie[i:i + 1, :2])[0] - tie[i, 2:])) * k)
    return float(np.median(miss)), float(np.sort(d)[min(14, len(d) - 1)])


# ---------- which photos ----------
def photos_near(lat, lng):
    e, n = nztm(lat, lng); b = get(f'{SITE}photos/{int((e - 1e6) // 16000)}_{int((6.25e6 - n) // 16000)}.json')
    best = collections.defaultdict(list)
    for sn, scale, date, rows in json.loads(b) if b else []:
        for run, no, link, x, y, *d in rows:
            if not link or not date: continue
            P = np.array([[x, y]] + [[x + d[i], y + d[i + 1]] for i in range(0, len(d), 2)], np.float32)
            edge = cv2.pointPolygonTest(P.reshape(-1, 1, 2), (float(e), float(n)), True)
            if edge < -1000: continue
            c = P.mean(0); key = (edge < 0, math.hypot(c[0] - e, c[1] - n)); stem = f'Crown_{sn[2:]}_{run}_{no}' if link == 1 else re.sub('^CROWN_', 'Crown_', link)
            size = cv2.minAreaRect(P)[1]; best[sn].append((key, stem, dict(site=f'{lat:.3f},{lng:.3f}', stem=stem, sn=sn, date=date, scale=scale, span=float(min(size)), lat=lat, off=(float(c[0] - e), float(c[1] - n)))))
    out = []
    k = EARTH * math.cos(math.radians(lat))
    for l in best.values():
        l = [v for _, _, v in sorted(l, key=lambda q: q[:2])[:4 if not min(l, key=lambda q: q[:2])[0][0] else 1]]
        for v in l: v['centre'] = world(lat, lng) + np.array([v['off'][0], -v['off'][1]]) / k
        out.append(l)
    return out


def corners(d):
    """True ground corners of an aligned photo, inside its border and data strip."""
    T = np.array(d['tie'], float); w, h = d['w'], d['h']; b = min(w, h) * .09
    return apply(affine(T[:, :2], T[:, 2:] / 1e9), np.array([[b, b], [w - b, b], [w - b, h - b], [b, h - b]]))


def holds(d, site):
    return cv2.pointPolygonTest(((corners(d) - site) * 1e6).astype(np.float32).reshape(-1, 1, 2), (0., 0.), False) >= 0


def scan(stem, own=False):
    service = (ROOT / 'data/service.txt').read_text().strip()
    b = (own and service and get(f'{service}/photo/{stem}', tries=1)) or get(f"https://files.interpret.co.nz/Retrolens/Imagery/SN{stem.split('_')[1]}/{stem}/Med.jpg")
    return cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_GRAYSCALE) if b and b[:2] == b'\xff\xd8' else None


def days(a, b): return abs(time.mktime(time.strptime(a, '%Y-%m-%d')) - time.mktime(time.strptime(b, '%Y-%m-%d'))) / 86400 if a > '1902' and b > '1902' else 1e9


def load(stem):
    p = DB / f'{stem}.json'; return json.loads(p.read_text()) if p.exists() else None


def attempt(mt, f, refs, near, site, lat):
    """Place one photo against the best of `refs`. Returns True if it worked, and prints why if not."""
    log, tries, why, t = [], [], 'no image agrees', time.time()
    for r in refs:
        n, M = coarse(mt, f, r, log)
        if n >= 14: tries.append((n, M, r))
        if n >= 50: break
    if not tries and refs:
        n, M = coarse(mt, f, refs[0], log, dense=True)
        if n >= 25: tries.append((n, M, refs[0]))
    for n, M, r in sorted(tries, key=lambda q: -q[0])[:2]:
        # detail from a true aligned survey is better than from another aligned photo
        for ref in ([] if isinstance(r, Ortho) else near[:1]) + [r]:
            tie, why = fine(mt, f, ref, M, site)
            if tie is None: continue
            miss, reach = check(tie, site, lat)
            if miss > 12 or reach > 1500: why = f'not steady near the site ({miss:.0f} m)'; continue
            f.tie = tie; save(f, ref)
            print(f'{f.date} {f.stem}: ALIGNED, {len(tie)} points, about {miss:.1f} m, to {ref.name[:40]} [{"; ".join(log)}] {time.time() - t:.0f}s', flush=True)
            return True
    print(f'{f.date} {f.stem}: not aligned, {why} [{"; ".join(log)}] {time.time() - t:.0f}s', flush=True)
    return False


def save(f, ref):
    DB.mkdir(parents=True, exist_ok=True)
    (DB / f'{f.stem}.json').write_text(json.dumps(dict(w=f.w, h=f.h, date=f.date, site=f.site, ref=ref.name, tie=[[round(a, 1), round(b, 1), round(X * 1e9), round(Y * 1e9)] for a, b, X, Y in f.tie.tolist()]), separators=(',', ':')))


def fail(stem, w=0, h=0):
    DB.mkdir(parents=True, exist_ok=True); (DB / f'{stem}.json').write_text(json.dumps(dict(w=w, h=h, failed=1)))


def run(place, mt, shard, shards):
    """With shards, match a share of the photos to LINZ surveys. Without, try the leftovers against the photos already done."""
    at = geocode(place)
    if not at: return print(f'Could not find {place}')
    lat, lng = at; site = world(lat, lng); print(f'== {place} at {lat:.5f},{lng:.5f}', flush=True)
    rows = [r for r in json.loads((ROOT / 'data/surveys.json').read_text()) if r[4] <= 1.1 and r[6] != 's' and r[5][1] <= lat <= r[5][3] and r[5][0] <= lng <= r[5][2]]
    refs = []
    for r in rows:
        o = Ortho(r); S = 256 * 2 ** 16; x, y = (site * S).astype(int)
        if (o.render(x - 256, y - 256, 512, 512, 16)[1] > 0).mean() > .5: refs.append(o)
    print('aligned images to match against:', ', '.join(o.start[:4] for o in refs), flush=True)
    num = lambda t: (re.search(r'SNC?\s?(\d+)', t, re.I) or [0, t])[1]; skip = {num(o.name) for o in refs}
    near = lambda f, pool: sorted(pool, key=lambda r: days(f.date, r.start))
    todo, done = [], []; mine = sorted((l for l in photos_near(lat, lng) if num(l[0]['sn']) not in skip), key=lambda l: l[0]['date'])

    def film(v, old=None):
        im = scan(v['stem'], bool(old))
        if im is None: return None
        f = Film(v, im)
        if old: f.tie = np.array([[a, b, X / 1e9, Y / 1e9] for a, b, X, Y in old['tie']])
        return f

    for k, l in enumerate(mine):
        if shards and k % shards != shard: continue
        first = None
        for v in l: # LINZ outlines are approximate, so keep going until a photo really holds the site
            old = load(v['stem'])
            if old and old.get('failed') and not (not shards and (ROOT / f"parts/{v['stem']}.json").exists()): continue
            if old and not old.get('failed'):
                if not shards: done.append(film(v, old))
                if holds(old, site): first = None; break
                continue
            f = film(v)
            if f is None:
                if shards: fail(v['stem'])
                continue
            if not shards: first = first or f; continue
            if not attempt(mt, f, near(f, refs)[:3], [], site, lat): fail(f.stem, f.w, f.h)
            elif holds(load(f.stem), site): break
            else: print(f'{f.date} {f.stem}: true position misses the site', flush=True)
        if first is not None: todo.append(first)
    if shards: return
    done = [f for f in done if f]
    stop = time.time() + 240; moved = True
    while moved and todo and done: # each success can help its neighbours in time
        moved = False
        for f in near_first(todo, done):
            if time.time() > stop: break
            new = [r for r in near(f, done)[:3] if r.stem not in f.__dict__.setdefault('tried', set())]; f.tried |= {r.stem for r in new}
            if new and attempt(mt, f, new, near(f, refs), site, lat): todo.remove(f); done.append(f); moved = True
    on = [f for f in done if holds(load(f.stem), site)]
    print(f'RESULT {place}: {len(on)} old photos of the site lined up, plus {len(done) - len(on)} of the ground beside it. {len(todo)} could not be matched')
    sheet(on, refs, site, lat)


def near_first(todo, done): return sorted(todo, key=lambda f: min(days(f.date, d.start) for d in done))


def sheet(done, refs, site, lat):
    """Small side-by-side pictures of the site for checking by eye."""
    if not done or not refs: return
    z = 17; S = 256 * 2 ** z; n = 300; x, y = (site * S - n / 2).astype(int); cells = []
    grid = lambda i: [cv2.line(i, *l, 255, 1) for l in (((100, 0), (100, n)), ((200, 0), (200, n)), ((0, 100), (n, 100)), ((0, 200), (n, 200)))][-1]
    for name, src in [(o.start[:4] + ' LINZ', o) for o in sorted(refs, key=lambda r: r.start)[:3]] + [(f.date[:4] + ' ' + f.sn, f) for f in sorted(done, key=lambda f: f.date)]:
        i = grid(src.render(x, y, n, n, z)[0].copy()); cv2.putText(i, name, (6, 18), 0, .55, 0, 4); cv2.putText(i, name, (6, 18), 0, .55, 255, 1); cells.append(i)
    while len(cells) % 5: cells.append(np.zeros((n, n), np.uint8))
    img = np.vstack([np.hstack(cells[i:i + 5]) for i in range(0, len(cells), 5)]); b = base64.b64encode(cv2.imencode('.jpg', img, [1, 45])[1].tobytes()).decode()
    for i in range(0, len(b), 30000): print('SHEET', b[i:i + 30000])


def index():
    """List every photo with its true ground corners, and those that could not be matched."""
    ok, bad = {}, []
    for q in sorted(DB.glob('*.json')):
        if q.name == 'index.json': continue
        d = json.loads(q.read_text())
        if d.get('failed'): bad.append(q.stem)
        else: ok[q.stem] = [round(v * 1e8) for v in corners(d).ravel()]
    (DB / 'index.json').write_text(json.dumps(dict(photos=ok, failed=bad), separators=(',', ':')))


if __name__ == '__main__':
    if sys.argv[1:] == ['--index']: sys.exit(index())
    if not KEY: sys.exit('No LINZ Basemaps key')
    a = sys.argv[1:]; shard, shards = (int(v) for v in a.pop(0)[8:].split('/')) if a and a[0].startswith('--shard=') else (0, 0)
    m = Matchers()
    for p in a: run(p, m, shard, shards)
    if not shards: index()
