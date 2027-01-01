"""Build index.html from src/, vendor/ and data/. Set LINZ_BASEMAPS_KEY to bake in a key."""
import json, os, pathlib, re, sys
R = pathlib.Path(__file__).parent
read = lambda p: (R / p).read_text(encoding='utf-8')
out = R / (sys.argv[1] if len(sys.argv) > 1 else 'index.html')
html = read('src/app.html')
key = os.environ.get('LINZ_BASEMAPS_KEY', '').strip()
if key and not key.replace('-', '').replace('_', '').isalnum():
    sys.exit('LINZ_BASEMAPS_KEY should be the key alone, not a link')
for mark, text in {
    '/*LEAFLET_CSS*/': read('vendor/leaflet.css'),
    '/*LEAFLET_JS*/': read('vendor/leaflet.js').replace('//# sourceMappingURL=leaflet.js.map', ''),
    '/*DATA*/': read('data/surveys.json'),
    '/*FOOT*/': read('data/film-surveys.b64').strip(),
    "const ALIGN_SERVICE=''": 'const ALIGN_SERVICE=' + json.dumps(read('data/service.txt').strip().rstrip('/')),
    "const BUILT_IN_KEY=''": 'const BUILT_IN_KEY=' + json.dumps(key),
}.items():
    if html.count(mark) != 1:
        sys.exit(f'Expected one {mark} in src/app.html')
    html = html.replace(mark, text)
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(html, encoding='utf-8')
if key and not re.fullmatch(r'[cd][0-9a-hjkmnp-tv-z]{26}', key.lower()):
    print('WARNING: this does not look like a LINZ Basemaps key, which is c or d followed by 26 letters and digits')
print(f'{out}: {len(html):,} characters, key {"included" if key else "not set"}')
