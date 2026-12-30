"""Data peta untuk layar 'Sedang Mengantar': gambar peta (PNG anti-alias) + objek semantik + titik tujuan.

Server hanya menyiapkan data; menggambar (objek, jalur, robot, animasi) dilakukan di browser (ui/nav_map.js).
Hanya butuh numpy + pustaka standar (tanpa PIL).
"""
from __future__ import annotations

import base64
import json
import re
import struct
import zlib
from pathlib import Path

import numpy as np

SCALE = 4              # piksel gambar per sel peta (0,05 m) -> tajam di layar 1920x1200
MARGIN_CELLS = 8       # ruang kosong di sekeliling area yang dikenal peta (0,4 m)
FLOOR = (245, 249, 253)
WALL = (28, 62, 102)
_cache: dict = {}


def read_pgm(path):
    with open(path, 'rb') as f:
        if f.readline().strip() != b'P5':
            raise ValueError('peta harus PGM biner (P5)')
        line = f.readline()
        while line.startswith(b'#'):
            line = f.readline()
        w, h = map(int, line.split())
        f.readline()
        data = np.frombuffer(f.read(w * h), dtype=np.uint8).reshape(h, w)
    return data


def read_yaml(path):
    txt = Path(path).read_text()
    res = float(re.search(r'^resolution:\s*([-\d.eE]+)', txt, re.M).group(1))
    ox, oy = (float(v) for v in re.search(r'^origin:\s*\[\s*([-\d.eE]+)\s*,\s*([-\d.eE]+)', txt, re.M).groups())
    image = Path(path).parent / re.search(r'^image:\s*(\S+)', txt, re.M).group(1)
    return res, ox, oy, image


def box_blur(a, r):
    """Blur kotak (rata-rata jendela (2r+1)^2) lewat citra integral; tepi diperlakukan sebagai kosong."""
    if r <= 0:
        return a
    p = np.pad(a, r + 1, mode='constant')
    c = p.cumsum(0).cumsum(1)
    k = 2 * r + 1
    out = c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]
    return (out / (k * k))[: a.shape[0], : a.shape[1]]


def png_bytes(rgba):
    h, w, _ = rgba.shape
    raw = b''.join(b'\x00' + rgba[y].tobytes() for y in range(h))

    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b''))


def render_image(yaml_path):
    """(png_bytes, meta). meta.bounds = [xmin, ymin, xmax, ymax] dunia (meter) yang dicakup gambar."""
    res, ox, oy, image = read_yaml(yaml_path)
    g = read_pgm(image)
    h, w = g.shape
    occ = g < 100
    free = g > 250
    known = occ | free
    if not known.any():
        raise ValueError('peta kosong')
    ys, xs = np.nonzero(known)
    r0, r1 = max(ys.min() - MARGIN_CELLS, 0), min(ys.max() + MARGIN_CELLS + 1, h)
    c0, c1 = max(xs.min() - MARGIN_CELLS, 0), min(xs.max() + MARGIN_CELLS + 1, w)
    occ, known = occ[r0:r1, c0:c1], known[r0:r1, c0:c1]
    # bintik sel terisi tunggal (derau LiDAR) tidak digambar sebagai dinding; benda nyata sudah tampil sebagai objek semantik
    n = np.zeros(occ.shape, np.int8)
    o8 = occ.astype(np.int8)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy or dx:
                n += np.roll(np.roll(o8, dy, 0), dx, 1)
    occ = occ & (n > 0)
    up = lambda m: np.kron(m.astype(np.float32), np.ones((SCALE, SCALE), np.float32))
    floor_a = np.clip((box_blur(up(known), SCALE // 2 + 1) - 0.3) / 0.4, 0, 1)
    # dua kali blur kotak (~gauss) menyambung titik-titik LiDAR yang berdekatan; ambang menjaga garis tetap ramping & tepi halus
    wall_a = np.clip((box_blur(box_blur(up(occ), 3), 3) - 0.27) / 0.16, 0, 1)
    H, W = floor_a.shape
    rgb = np.zeros((H, W, 3), np.float32)
    rgb[:] = FLOOR
    alpha = floor_a
    # komposit dinding di atas lantai
    for i in range(3):
        rgb[..., i] = rgb[..., i] * (1 - wall_a) + WALL[i] * wall_a
    alpha = alpha + wall_a * (1 - alpha)
    rgba = np.dstack([rgb, alpha * 255]).clip(0, 255).astype(np.uint8)
    bounds = [ox + c0 * res, oy + (h - r1) * res, ox + c1 * res, oy + (h - r0) * res]
    return png_bytes(rgba), {'size': [int(W), int(H)], 'bounds': [round(b, 4) for b in bounds], 'resolution': res}


def load_objects(path):
    """Objek semantik ramping (hasil tools/build_semantic_map.py): [{c, o:[x,y], s:[w,h], a:derajat}]."""
    try:
        d = json.loads(Path(path).read_text())
        return [o for o in d.get('objects', []) if isinstance(o.get('o'), list) and isinstance(o.get('s'), list)]
    except Exception:
        return []


def load_points(waypoints_path):
    """Titik untuk ditandai di peta: dosen yang sudah punya titik + Lobi."""
    out = []
    try:
        d = json.loads(Path(waypoints_path).read_text())
    except Exception:
        return out
    ok = lambda w: all(isinstance((w or {}).get(k), (int, float)) for k in ('x', 'y'))
    lobi = (d.get('waypoints') or {}).get('wp_lobi')
    if ok(lobi):
        out.append({'n': 'Lobi', 'k': 'lobi', 'x': lobi['x'], 'y': lobi['y']})
    for name, w in (d.get('dosen') or {}).items():
        if ok(w):
            out.append({'n': name, 'k': 'dosen', 'x': w['x'], 'y': w['y']})
    return out


def build_bundle(yaml_path, semantic_path, waypoints_path):
    """Paket untuk /api/nav_map. Gambar & objek di-cache menurut waktu ubah berkas; titik dibaca ulang tiap permintaan."""
    yaml_path = Path(yaml_path)
    sem = Path(semantic_path)
    key = (str(yaml_path), yaml_path.stat().st_mtime, sem.stat().st_mtime if sem.exists() else 0)
    if _cache.get('key') != key:
        png, meta = render_image(yaml_path)
        _cache.update(key=key, png=base64.b64encode(png).decode(), meta=meta, objects=load_objects(sem))
    return {'name': yaml_path.stem, 'image': 'data:image/png;base64,' + _cache['png'], **_cache['meta'],
            'objects': _cache['objects'], 'points': load_points(waypoints_path)}
