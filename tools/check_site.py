"""Open the published site in a real browser and report what loads. Keys are removed from the output."""
import base64, collections, pathlib, re, sys, urllib.request
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
SITE = sys.argv[1]
hide = lambda t: re.sub(r'(api|key)=[^&\s"\']+', r'\1=HIDDEN', str(t))
service = (pathlib.Path(__file__).parent.parent / 'data/service.txt').read_text().strip()
if service:
    try:
        with urllib.request.urlopen(urllib.request.Request(service + '/', headers={'User-Agent': 'nzgeo check'}), timeout=30) as r: print('service:', r.status, r.read(200).decode())
    except Exception as e: print('service:', e)
with sync_playwright() as p:
    b = p.chromium.launch()
    for name, spot in {'Porirua': '-41.15839,174.81938', 'Auckland': '-36.8485,174.7633', 'Christchurch': '-43.5321,172.6362', 'Dunedin': '-45.8742,170.5036'}.items():
        pg = b.new_page(viewport={'width': 390, 'height': 844})
        seen, notes, ok, bad = collections.Counter(), [], [], []
        def done(r):
            k = (urlsplit(r.url).hostname, r.status); seen[k] += 1
            if '/Imagery/' in r.url and 'interpret' in r.url: (ok if r.status == 200 else bad).append(r.url)
            if r.status >= 400 and seen[k] <= 2:
                try: body = r.text()[:160]
                except Exception: body = ''
                notes.append(f'{r.status} {hide(r.url)[:230]} {body}')
        def fail(r):
            k = (urlsplit(r.url).hostname, r.failure); seen[k] += 1
            if '/Imagery/' in r.url and 'interpret' in r.url: bad.append(r.url)
            if seen[k] <= 2: notes.append(f'FAILED {r.failure} {hide(r.url)[:230]}')
        pg.on('response', done); pg.on('requestfailed', fail)
        pg.on('pageerror', lambda e: notes.append('PAGE ERROR ' + hide(e)))
        pg.on('console', lambda m: m.type == 'error' and len(notes) < 25 and notes.append('CONSOLE ' + hide(m.text)[:200]))
        pg.goto(f'{SITE}#{spot}')
        try: pg.wait_for_function("/^\\d+ images?$/.test(document.querySelector('#status').textContent)", timeout=120000)
        except Exception: notes.append('search did not finish')
        pg.wait_for_timeout(5000)
        print(f'=== {name}: {pg.inner_text("#status")}'); print('message:', pg.inner_text('#msg') if pg.is_visible('#msg') else 'none')
        print('timeline:', ' | '.join(pg.locator('#strip button').evaluate_all("b=>b.map(x=>x.innerText.replace(/\\n+/g,' '))")))
        for k, v in sorted(seen.items(), key=str): print('  ', *k, 'x', v)
        for n in notes[:12]: print('   -', n)
        print('SHOT', name, base64.b64encode(pg.screenshot(type='jpeg', quality=35)).decode())
        print('ask:', pg.inner_text('#ask').replace('\n', ' ') if pg.is_visible('#ask') else 'none')
        auto = pg.locator('#strip button', has_text='Retrolens')
        print('film aligned:', auto.count())
        if name == 'Porirua' and auto.count() > 2:
            auto.nth(2).click(); pg.wait_for_timeout(9000); pg.click('#map .leaflet-control-zoom-in'); pg.wait_for_timeout(4000)
            print('SHOT medium', base64.b64encode(pg.screenshot(type='jpeg', quality=55)).decode())
            pg.click('#filmHi')
            try: pg.wait_for_function("/is on/.test(document.querySelector('#filmHi').textContent)", timeout=200000)
            except Exception: pass
            pg.wait_for_timeout(5000); print('film full detail:', pg.inner_text('#filmHi'), '|', pg.inner_text('#msg') if pg.is_visible('#msg') else '')
            print('SHOT high', base64.b64encode(pg.screenshot(type='jpeg', quality=55)).decode())
        for k in range(min(auto.count(), 3)):
            auto.nth(k).click(); pg.wait_for_timeout(9000); print('film auto view:', pg.inner_text('#tagA').replace('\n', ' '))
            print(f'SHOT auto{name}{k}', base64.b64encode(pg.screenshot(type='jpeg', quality=35)).decode())
        film = pg.locator('#strip button', has_text='Film')
        print('film photos:', film.count(), '| scans that loaded:', sorted({u.split('/Imagery/')[1] for u in ok})[:45])
        print('missing:', sorted({u.split('/Imagery/')[1] for u in bad})[:60])
        if film.count():
            film.first.click(); pg.wait_for_timeout(25000); print('film view:', pg.inner_text('#tagA').replace('\n', ' '), '| scan', pg.evaluate("(e=>e?e.src.split('/').slice(-3).join('/')+' '+e.naturalWidth+'x'+e.naturalHeight:'none')(document.querySelector('#film img.leaflet-image-layer'))"), '|', pg.inner_text('#msg') if pg.is_visible('#msg') else '')
            print('SHOT film' + name, base64.b64encode(pg.screenshot(type='jpeg', quality=35)).decode())
            for k, v in sorted(seen.items(), key=str):
                if 'interpret' in str(k): print('  ', *k, 'x', v)
        pg.click('#retro'); pg.wait_for_timeout(6000); print('retrolens:', pg.inner_text('#rMsg')); print('   ', ' | '.join(pg.locator('#rList > div').evaluate_all("b=>b.map(x=>x.innerText.replace(/\\n+/g,' '))")))
        pg.close()
    b.close()
