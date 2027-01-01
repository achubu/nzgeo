"""How much smaller could the stored photos be with no change to any pixel? Needs jpegtran (libjpeg-turbo-progs) and Pillow."""
import io, json, pathlib, subprocess, urllib.request
from PIL import Image, ImageChops
ROOT = pathlib.Path(__file__).parent.parent
SERVICE = (ROOT / 'data/service.txt').read_text().strip()
UA = {'User-Agent': 'nzgeo photo copy'}
names = sorted(json.loads((ROOT / 'data/aligned/index.json').read_text())['photos']); names = names[::max(1, len(names) // 12)][:12]
tot = [0, 0, 0, 0]
for n in names:
    b = urllib.request.urlopen(urllib.request.Request(f'{SERVICE}/photo/{n}', headers=UA), timeout=60).read(); im = Image.open(io.BytesIO(b))
    run = lambda *a: subprocess.run(['jpegtran', '-copy', 'none', '-optimize', '-progressive', *a], input=b, capture_output=True, check=True).stdout
    small = run(); gray = im.mode == 'L'
    if im.mode == 'RGB':
        r, g, c = im.split(); gray = max(ImageChops.difference(r, g).getextrema()[1], ImageChops.difference(g, c).getextrema()[1]) <= 2
    best = min([small] + ([run('-grayscale')] if gray and im.mode != 'L' else []), key=len)
    same = ImageChops.difference(Image.open(io.BytesIO(best)).convert('L'), im.convert('L')).getextrema()[1]
    hi = '?'
    if len(names) and names.index(n) % 3 == 0:
        try:
            with urllib.request.urlopen(urllib.request.Request(f"https://files.interpret.co.nz/Retrolens/Imagery/SN{n.split('_')[1]}/{n}/High.jpg", headers=UA, method='HEAD'), timeout=60) as r: hi = f"{int(r.headers['Content-Length']) / 1e6:.1f} MB"; tot[2] += int(r.headers['Content-Length']); tot[3] += len(b)
        except Exception as e: hi = type(e).__name__
    tot[0] += len(b); tot[1] += len(best)
    print(f'{n}: {im.size[0]}x{im.size[1]} {im.mode} {len(b) / 1e6:.2f} MB -> {len(best) / 1e6:.2f} MB, largest pixel change {same}, first table value {im.quantization[0][0]}, High version {hi}')
print(f'MEASURED {len(names)} photos: {tot[0] / 1e6:.1f} MB -> {tot[1] / 1e6:.1f} MB ({100 - 100 * tot[1] / tot[0]:.0f}% smaller). High is {tot[2] / max(1, tot[3]):.1f} times the size')
