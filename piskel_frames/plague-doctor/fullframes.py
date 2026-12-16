#!/usr/bin/env python3
"""
Rewrite a delta-cropped frames.js as FULL-CANVAS layers, pixel for pixel.

Why: the delta crops started on different rows (y = 0, 7, 1, 1, 15, 9). GitHub
shows the banner at about 846px wide, a 1.65x scale, so each crop's top and bottom
edge fell between device pixels and nearest-neighbour sampling rounded it
differently from the layer underneath. Every time a layer switched on, a thin
horizontal line jumped -- measured in Chrome mostly on native row 9, the top edge
of the last layer. Layers that all start at (0,0) and span the canvas share one
sampling grid, so there is no edge left to land between pixels.

Each output layer is exactly what the renderer used to composite at native size
(frame 0, then every crop pasted over it in order), so nothing about the picture
changes. Re-encoded as palette PNGs on the same shared palette: no new colours,
no dithering, fully opaque -- the export contract still holds.

    python3 fullframes.py ../../lib/plague-frames.js   # rewrites it in place
"""
import base64, io, json, re, sys
import numpy as np
from PIL import Image

path = sys.argv[1]
src = open(path).read()
m = re.search(r'export const LAYERS = (\[.*\]);\s*$', src, re.S)
layers = json.loads(m.group(1))
W = int(re.search(r'ART_W = (\d+)', src).group(1))
H = int(re.search(r'ART_H = (\d+)', src).group(1))

base = Image.open(io.BytesIO(base64.b64decode(layers[0]['data'])))
assert base.mode == 'P' and base.size == (W, H), (base.mode, base.size)
palette = base.getpalette()

canvas = np.array(base.convert('RGB'))
out = []
for i, l in enumerate(layers):
    if l is None:
        continue
    im = np.array(Image.open(io.BytesIO(base64.b64decode(l['data']))).convert('RGB'))
    canvas = canvas.copy()
    canvas[l['y']:l['y'] + l['h'], l['x']:l['x'] + l['w']] = im
    #  Map back onto the shared palette exactly: every pixel already is a palette
    #  colour, so this is a lookup, not a requantisation.
    pal = np.array(palette, dtype=np.uint8).reshape(-1, 3)
    key = lambda a: (a[..., 0].astype(np.int64) << 16) | (a[..., 1].astype(np.int64) << 8) | a[..., 2]
    lut = {int(k): n for n, k in reversed(list(enumerate(key(pal))))}
    idx = np.vectorize(lut.__getitem__, otypes=[np.uint8])(key(canvas))
    q = Image.fromarray(idx, 'P'); q.putpalette(palette)
    assert np.array_equal(np.array(q.convert('RGB')), canvas), 'palette round-trip changed pixels'
    buf = io.BytesIO(); q.save(buf, 'PNG', optimize=True)
    out.append({'x': 0, 'y': 0, 'w': W, 'h': H, 'data': base64.b64encode(buf.getvalue()).decode()})

head = src[:m.start()]
head = head.replace(
    '// Layers after the first are DELTA-CROPPED: each carries only the rectangle\n'
    '// that changed, and the renderer stacks them with cumulative opacity so\n'
    '// earlier layers show through.\n',
    '// Every layer is FULL-CANVAS at (0,0). They used to be delta-cropped, and the\n'
    '// crop edges shimmered at GitHub\'s fractional display scale; see fullframes.py.\n')
open(path, 'w').write(head + 'export const LAYERS = ' + json.dumps(out, separators=(',', ':')) + ';\n')
raw = sum(len(base64.b64decode(l['data'])) for l in out)
print('%d full layers, %.0f KB raw, %.0f KB base64' % (len(out), raw / 1024, raw * 4 / 3 / 1024))
