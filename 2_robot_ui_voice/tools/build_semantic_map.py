#!/usr/bin/env python3
"""Buat berkas semantik ramping untuk layar peta dari ekspor LTC Mapping GUI (<peta>_objek.json, bisa 5 MB+).

Pakai: python3 tools/build_semantic_map.py <peta>_objek.json <nama_peta>
Hasil: config/semantic/<nama_peta>.json  (objek: kelas, pusat, ukuran kotak berorientasi, sudut). Hanya stdlib.
"""
import json
import math
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
MIN_PROB = 0.5


def hull(points):
    """Lambung cembung (monotone chain)."""
    pts = sorted(set((round(float(x), 4), round(float(y), 4)) for x, y in points))
    if len(pts) <= 2:
        return pts
    cross = lambda o, a, b: (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, up = [], []
    for p in pts:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], p) <= 0:
            lo.pop()
        lo.append(p)
    for p in reversed(pts):
        while len(up) >= 2 and cross(up[-2], up[-1], p) <= 0:
            up.pop()
        up.append(p)
    return lo[:-1] + up[:-1]


def min_rect(points):
    """Kotak berorientasi luas terkecil dari poligon footprint -> (cx, cy, panjang, lebar, sudut_derajat), atau None."""
    h = hull(points)
    if len(h) < 3:
        return None
    best = None
    for i in range(len(h)):
        (x1, y1), (x2, y2) = h[i], h[(i + 1) % len(h)]
        ang = math.atan2(y2 - y1, x2 - x1)
        c, s = math.cos(-ang), math.sin(-ang)
        rx = [c * x - s * y for x, y in h]
        ry = [s * x + c * y for x, y in h]
        w, d = max(rx) - min(rx), max(ry) - min(ry)
        if best is None or w * d < best[0]:
            mx, my = (max(rx) + min(rx)) / 2, (max(ry) + min(ry)) / 2
            cx, cy = c * mx + s * my, -s * mx + c * my      # balik putar ke kerangka peta
            best = (w * d, cx, cy, w, d, math.degrees(ang))
    return best[1:]


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    src, name = Path(sys.argv[1]), sys.argv[2]
    d = json.loads(src.read_text())
    objs, koreksi = [], 0
    for o in d.get('objects', []):
        obb, prob = o.get('obb_map') or {}, float(o.get('existence_prob', 1.0))
        if prob < MIN_PROB:
            continue
        # footprint_map adalah yang dipakai peta semantik GUI/Nav2 (sudah memuat geseran/putaran di GUI); obb_map bisa basi (kerangka lama) sehingga objek 'hantu' muncul di tempat lain.
        fp = o.get('footprint_map')
        rect = min_rect(fp) if isinstance(fp, list) and len(fp) >= 3 else None
        if rect:
            cx, cy, w, h, ang = rect
            if obb.get('center') and math.hypot(cx - obb['center'][0], cy - obb['center'][1]) > 0.4:
                koreksi += 1
                print(f"  koreksi: {o.get('class_name')} id {o.get('global_id')}: obb ({obb['center'][0]:.2f}, {obb['center'][1]:.2f}) basi -> footprint ({cx:.2f}, {cy:.2f})")
            objs.append({'c': o.get('class_name', '?'), 'o': [round(cx, 3), round(cy, 3)], 's': [round(w, 3), round(h, 3)], 'a': round(ang % 180.0, 1), 'p': round(prob, 2)})
        elif obb.get('center') and obb.get('size'):
            objs.append({'c': o.get('class_name', '?'), 'o': [round(obb['center'][0], 3), round(obb['center'][1], 3)],
                         's': [round(obb['size'][0], 3), round(obb['size'][1], 3)], 'a': round(float(obb.get('yaw_deg', 0.0)), 1),
                         'p': round(prob, 2)})
    out = BASE / 'config' / 'semantic'
    out.mkdir(parents=True, exist_ok=True)
    (out / f'{name}.json').write_text(json.dumps({'peta': name, 'dibuat': time.strftime('%F %T'), 'sumber': src.name, 'objects': objs},
                                                 ensure_ascii=False, separators=(',', ':')))
    kinds = {}
    for o in objs:
        kinds[o['c']] = kinds.get(o['c'], 0) + 1
    print(f'{len(objs)} objek -> config/semantic/{name}.json', kinds, f'(dikoreksi dari footprint: {koreksi})')


if __name__ == '__main__':
    main()
