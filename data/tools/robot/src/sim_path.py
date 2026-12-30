"""Jalur untuk mode SIMULASI: A* pada peta occupancy agar robot di layar mengikuti lorong dan tidak menembus dinding.
Hanya untuk tampilan/uji tanpa robot; navigasi nyata tetap Nav2. Perlu numpy saja."""
import heapq
import math
import re
from pathlib import Path

import numpy as np

from nav_map import read_pgm

RADII = (0.30, 0.24, 0.18, 0.10, 0.05)     # jarak minimum ke dinding (m); dikecilkan hanya bila tidak ada jalur
_cache = {}


def _grow(m, r):
    out = m.copy()
    h, w = m.shape
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if dx * dx + dy * dy <= r * r and (dx or dy):
                out[max(0, dy):h + min(0, dy), max(0, dx):w + min(0, dx)] |= m[max(0, -dy):h + min(0, -dy), max(0, -dx):w + min(0, -dx)]
    return out


class Peta:
    def __init__(self, yaml_path):
        text = Path(yaml_path).read_text()
        self.res = float(re.search(r'^resolution:\s*([-\d.eE]+)', text, re.M).group(1))
        self.ox, self.oy = (float(v) for v in re.search(r'^origin:\s*\[\s*([-\d.eE]+)\s*,\s*([-\d.eE]+)', text, re.M).groups())
        img = np.asarray(read_pgm(Path(yaml_path).parent / re.search(r'^image:\s*(\S+)', text, re.M).group(1)))
        img = img[0] if img.ndim != 2 else img
        self.free = np.flipud(img) >= 230                    # abu-abu (tidak diketahui) dan hitam = terlarang
        self.h, self.w = self.free.shape
        self.blocked = {r: _grow(~self.free, int(round(r / self.res))) for r in RADII}
        near = np.zeros(self.free.shape)                     # biaya tambahan dekat dinding supaya jalur di tengah lorong
        for d, c in ((0.75, 0.4), (0.55, 0.8), (0.40, 1.6)):
            near[_grow(~self.free, int(round(d / self.res)))] = c
        self.near = near

    def cell(self, x, y):
        return int((x - self.ox) / self.res), int((y - self.oy) / self.res)

    def xy(self, c, r):
        return self.ox + (c + 0.5) * self.res, self.oy + (r + 0.5) * self.res

    def _snap(self, blocked, c, r, maks=1.0):
        best = None
        n = int(maks / self.res)
        for dy in range(-n, n + 1):
            for dx in range(-n, n + 1):
                x, y = c + dx, r + dy
                if 0 <= x < self.w and 0 <= y < self.h and not blocked[y, x]:
                    d = dx * dx + dy * dy
                    if best is None or d < best[0]:
                        best = (d, x, y)
        return None if best is None else best[1:]

    def _lihat(self, blocked, a, b):
        n = int(max(abs(b[0] - a[0]), abs(b[1] - a[1])) * 2) + 1
        t = np.linspace(0, 1, n + 1)
        x = np.round(a[0] + (b[0] - a[0]) * t).astype(int)
        y = np.round(a[1] + (b[1] - a[1]) * t).astype(int)
        return not blocked[y, x].any(), x, y

    def _astar(self, blocked, s, g):
        w = self.w
        dist = {s: 0.0}
        asal = {}
        q = [(math.dist(s, g), 0.0, s)]
        while q:
            _, d, p = heapq.heappop(q)
            if p == g:
                jalur = [p]
                while p in asal:
                    p = asal[p]
                    jalur.append(p)
                return jalur[::-1]
            if d > dist[p]:
                continue
            for dx, dy, c in ((1, 0, 1), (-1, 0, 1), (0, 1, 1), (0, -1, 1), (1, 1, 1.4142), (1, -1, 1.4142), (-1, 1, 1.4142), (-1, -1, 1.4142)):
                x, y = p[0] + dx, p[1] + dy
                if not (0 <= x < w and 0 <= y < self.h) or blocked[y, x]:
                    continue
                nd = d + c * (1.0 + self.near[y, x])
                if nd < dist.get((x, y), 1e18):
                    dist[(x, y)] = nd
                    asal[(x, y)] = p
                    heapq.heappush(q, (nd + math.dist((x, y), g), nd, (x, y)))
        return None

    def jalur(self, mulai, tujuan, langkah=0.10):
        """-> daftar [x, y] dari mulai ke tujuan yang tidak melewati dinding, atau None."""
        for r in RADII:
            bl = self.blocked[r]
            s = self._snap(bl, *self.cell(*mulai))
            g = self._snap(bl, *self.cell(*tujuan))
            if s is None or g is None:
                continue
            p = self._astar(bl, s, g)
            if p is None:
                continue
            ringkas, i = [p[0]], 0                            # potong zig-zag selama garis lurus tetap aman dan tidak lebih dekat ke dinding
            while i < len(p) - 1:
                j = len(p) - 1
                while j > i + 1:
                    ok, x, y = self._lihat(bl, p[i], p[j])
                    if ok and self.near[y, x].max() <= max(self.near[p[k][1], p[k][0]] for k in range(i, j + 1)) and j - i <= 60:
                        break
                    j -= 1
                ringkas.append(p[j])
                i = j
            pts = [self.xy(*c) for c in ringkas]
            out = [pts[0]]
            for a, b in zip(pts, pts[1:]):
                n = max(1, int(math.dist(a, b) / langkah))
                out += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(1, n + 1)]
            return [[round(x, 3), round(y, 3)] for x, y in out]
        return None


def muat(yaml_path):
    key = (str(yaml_path), Path(yaml_path).stat().st_mtime)
    if _cache.get('key') != key:
        _cache.update(key=key, peta=Peta(yaml_path))
    return _cache['peta']
