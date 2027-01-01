"""One-time look at the Retrolens home page: its terms and how it loads photos."""
import re, collections
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(viewport={'width': 1400, 'height': 900}); log = []; js = {}
    def got(r):
        log.append((r.status, r.request.resource_type, r.url, r.headers.get('access-control-allow-origin'), r.headers.get('content-type')))
        if r.request.resource_type == 'script' and 'retrolens' in r.url:
            try: js[r.url] = r.text()
            except Exception: pass
    pg.on('response', got)
    r = pg.goto('https://retrolens.co.nz/', wait_until='load', timeout=60000); print('## home', r.status)
    pg.wait_for_timeout(10000); print(pg.inner_text('body')[:3000])
    print('## links'); print('\n'.join(pg.evaluate("[...document.querySelectorAll('a,button')].map(e=>(e.innerText||e.title||e.ariaLabel||'').trim().slice(0,60)+' -> '+(e.href||'')).slice(0,60)")))
    print('## requests'); seen = collections.Counter()
    for s, t, u, c, ct in log:
        k = re.sub(r'\d+', 'N', u.split('?')[0]); seen[k] += 1
        if seen[k] <= 2: print(s, t, c, ct, u.split('?')[0][:240])
    for u, t in js.items():
        print('## script', u, len(t))
        for m in sorted(set(re.findall(r'https?://[^\s"\'`\\<>)?]{8,200}', t))):
            if not re.search(r'w3\.org|react|github\.com|mozilla|jsapi', m): print('  ', m)
        for m in re.finditer(r'(?i)[^"`{}]{0,120}(terms of use|terms and conditions|licen[cs]ed|creative commons|permission)[^"`{}]{10,300}', t): print('  TEXT', m[0][:420])
