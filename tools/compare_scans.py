"""How does Retrolens's High scan line up with its Med scan? Prints sizes, and the fit from High pixels to Med pixels."""
import urllib.request, sys, numpy as np, cv2
UA = {'User-Agent': 'nzgeo photo copy'}
def get(n, s):
    b = urllib.request.urlopen(urllib.request.Request(f"https://files.interpret.co.nz/Retrolens/Imagery/SN{n.split('_')[1]}/{n}/{s}.jpg", headers=UA), timeout=180).read()
    return len(b), cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_GRAYSCALE)
for n in sys.argv[1:]:
    try:
        bm, m = get(n, 'Med'); bh, h = get(n, 'High'); k = 1600 / max(h.shape); s = cv2.resize(h, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        o = cv2.SIFT_create(6000); a, da = o.detectAndCompute(s, None); b, db = o.detectAndCompute(m, None); g = [x for x, y in cv2.BFMatcher().knnMatch(da, db, k=2) if x.distance < .7 * y.distance]
        P = np.float32([a[x.queryIdx].pt for x in g]); Q = np.float32([b[x.trainIdx].pt for x in g]); M, ok = cv2.estimateAffine2D(P, Q, ransacReprojThreshold=1.5)
        M = M.copy(); M[:, :2] *= k; e = np.hypot(*((P / k) @ M[:, :2].T + M[:, 2] - Q)[ok.ravel() > 0].T); c = np.array([[0, 0], [h.shape[1], h.shape[0]]]) @ M[:, :2].T + M[:, 2]
        print(f'COMPARE {n}: med {m.shape[1]}x{m.shape[0]} {bm / 1e6:.1f} MB, high {h.shape[1]}x{h.shape[0]} {bh / 1e6:.1f} MB, scale {1 / M[0, 0]:.3f} {1 / M[1, 1]:.3f}, turn {M[0, 1] * 1e3:.3f}, high covers med x {c[0, 0]:.1f}..{c[1, 0]:.1f}, y {c[0, 1]:.1f}..{c[1, 1]:.1f}, {int(ok.sum())} points, miss {np.median(e):.2f} px')
    except Exception as e: print('COMPARE', n, type(e).__name__, e)
