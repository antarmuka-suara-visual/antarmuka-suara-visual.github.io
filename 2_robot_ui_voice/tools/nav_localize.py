"""Titik awal robot otomatis: cocokkan scan LiDAR sekarang ke PETA NAVIGASI robot (yang dipakai AMCL/Nav2) untuk mengetahui robot sedang berada di mana.

Mengapa tidak langsung memakai /amcl_pose: AMCL robot ini diinisialisasi dari parameter (initial_pose) dan baru menerbitkan taksiran baru setelah robot bergerak
oleh Nav2. Pada robot yang baru dinyalakan atau dipindahkan tangan, /amcl_pose hanyalah posisi awal konfigurasi (kovarians 0), bukan posisi sebenarnya.

Metode (likelihood field, seperti pencocokan scan pada AMCL tetapi pencarian global): peta hunian -> jarak ke dinding terdekat -> kemungkinan exp(-d^2 / 2 sigma^2).
Skor pose = rata-rata kemungkinan titik-titik scan. Pencarian kasar di seluruh sel bebas (tiap 0,2 m, 5 derajat), lalu penyempurnaan lokal (0,05 m, 1 derajat) pada beberapa
kandidat terbaik. Hasil dinilai dari skor dan seberapa jelas pemenang dibanding kandidat lain di tempat yang berbeda (ruangan simetris = ambigu).

Murni numpy/scipy (tanpa ROS dan Qt) supaya mudah diuji. Tidak mengirim apa pun ke robot.
"""
import math
import os
import re
from dataclasses import dataclass
from typing import List, Optional, Tuple

import numpy as np

SIGMA = 0.15                  # m: ketelitian pencocokan dinding
MIN_RANGE, MAX_RANGE = 0.15, 4.5
N_POINTS = 120                # jumlah berkas scan yang dipakai
COARSE_STEP_CELLS, COARSE_DEG = 4, 5.0
MIN_SCORE = 0.55              # di bawah ini = tidak cocok dengan peta
MIN_MARGIN = 0.05             # pemenang harus unggul dari kandidat di tempat lain minimal sekian
RAY_WEIGHT = 0.3              # bobot hukuman sinar yang menembus dinding peta (peta bisa berisi derau, jadi tidak terlalu besar)
RAY_FRACTIONS = (0.4, 0.65, 0.85)


@dataclass
class NavMap:
    name: str
    res: float
    ox: float
    oy: float
    occ: np.ndarray            # (H, W) bool, baris 0 = y terkecil
    free: np.ndarray           # (H, W) bool
    field: np.ndarray          # (H, W) float32 kemungkinan 0..1


@dataclass
class Candidate:
    x: float
    y: float
    yaw: float
    score: float               # kecocokan titik scan dengan dinding peta (0..1)
    ray: float                 # bagian berkas yang sinarnya menembus dinding peta (0..1; makin kecil makin baik)

    @property
    def combined(self) -> float:
        return self.score - RAY_WEIGHT * self.ray


@dataclass
class Fix:
    x: float
    y: float
    yaw: float
    score: float
    runner_up: float           # skor kandidat terbaik di tempat lain (0 bila tidak ada)
    method: str                # 'AMCL (diverifikasi scan)' | 'pencarian global'
    ok: bool
    note: str
    alts: Optional[List['Candidate']] = None     # kandidat terbaik di tempat berbeda (untuk dipilih pengguna bila ambigu)
    ctx: Optional[Tuple['NavMap', np.ndarray]] = None   # (peta, titik scan) yang dipakai: untuk menggambar kandidat


def _read_pgm(path: str) -> np.ndarray:
    with open(path, 'rb') as f:
        data = f.read()
    m = re.match(rb'(P[25])\s+(?:#[^\n]*\s+)*(\d+)\s+(\d+)\s+(\d+)\s', data)
    if not m:
        raise ValueError('berkas PGM tidak valid')
    kind, w, h, mx = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))
    body = data[m.end():]
    if kind == b'P5':
        if mx > 255:
            raise ValueError('PGM 16-bit tidak didukung')
        arr = np.frombuffer(body, dtype=np.uint8, count=w * h)
    else:
        arr = np.array(body.split()[:w * h], dtype=np.uint8)
    if arr.size != w * h:
        raise ValueError('ukuran PGM tidak cocok')
    return arr.reshape(h, w)


def _distance_to_occupied(occ: np.ndarray) -> np.ndarray:
    """Jarak (sel) ke sel terisi terdekat. Memakai scipy bila ada; cadangan: transformasi chamfer dua-lintasan."""
    try:
        from scipy.ndimage import distance_transform_edt
        return distance_transform_edt(~occ).astype(np.float32)
    except Exception:  # noqa: BLE001
        h, w = occ.shape; big = 1e6
        d = np.where(occ, 0.0, big).astype(np.float64)
        for y in range(h):
            for x in range(w):
                v = d[y, x]
                if y > 0: v = min(v, d[y - 1, x] + 1, d[y - 1, x - 1] + 1.4142 if x > 0 else big, d[y - 1, x + 1] + 1.4142 if x < w - 1 else big)
                if x > 0: v = min(v, d[y, x - 1] + 1)
                d[y, x] = v
        for y in range(h - 1, -1, -1):
            for x in range(w - 1, -1, -1):
                v = d[y, x]
                if y < h - 1: v = min(v, d[y + 1, x] + 1, d[y + 1, x - 1] + 1.4142 if x > 0 else big, d[y + 1, x + 1] + 1.4142 if x < w - 1 else big)
                if x < w - 1: v = min(v, d[y, x + 1] + 1)
                d[y, x] = v
        return d.astype(np.float32)


def load_nav_map(yaml_path: str) -> NavMap:
    import yaml
    with open(yaml_path, encoding='utf-8') as f:
        meta = yaml.safe_load(f)
    img = _read_pgm(os.path.join(os.path.dirname(yaml_path), str(meta['image'])))
    res = float(meta['resolution']); origin = meta.get('origin', [0.0, 0.0, 0.0])
    p = img.astype(np.float32) / 255.0
    p = p if int(meta.get('negate', 0)) else 1.0 - p                     # peluang terisi (negate 0: putih = bebas)
    occ = p > float(meta.get('occupied_thresh', 0.65)); free = p < float(meta.get('free_thresh', 0.25))
    occ, free = occ[::-1].copy(), free[::-1].copy()                      # baris 0 = y terkecil
    d = _distance_to_occupied(occ) * res
    field = np.exp(-(d ** 2) / (2 * SIGMA ** 2)).astype(np.float32)
    return NavMap(os.path.splitext(os.path.basename(yaml_path))[0], res, float(origin[0]), float(origin[1]), occ, free, field)


def scan_points(ranges, angle_min: float, angle_inc: float, laser_xy_yaw: Tuple[float, float, float] = (0.0, 0.0, 0.0),
                min_r: float = MIN_RANGE, max_r: float = MAX_RANGE, n: int = N_POINTS) -> np.ndarray:
    """Titik scan dalam kerangka badan robot (N, 2): berkas valid, disebar rata sebanyak n. laser_xy_yaw = pose LiDAR di kerangka badan robot (dari TF)."""
    r = np.asarray(ranges, dtype=np.float64)
    ang = angle_min + np.arange(len(r)) * angle_inc
    ok = np.isfinite(r) & (r >= min_r) & (r <= max_r)
    r, ang = r[ok], ang[ok]
    if len(r) > n:
        idx = np.linspace(0, len(r) - 1, n).astype(int); r, ang = r[idx], ang[idx]
    lx, ly, lyaw = laser_xy_yaw
    px, py = r * np.cos(ang), r * np.sin(ang)
    c, s = math.cos(lyaw), math.sin(lyaw)
    return np.stack([lx + c * px - s * py, ly + s * px + c * py], axis=1)


def _score_many(nm: NavMap, pts: np.ndarray, xs: np.ndarray, ys: np.ndarray, yaw: float) -> np.ndarray:
    """Skor (rata-rata kemungkinan) untuk banyak posisi (xs, ys) pada satu arah `yaw`."""
    c, s = math.cos(yaw), math.sin(yaw)
    wx = xs[:, None] + c * pts[None, :, 0] - s * pts[None, :, 1]
    wy = ys[:, None] + s * pts[None, :, 0] + c * pts[None, :, 1]
    ix = np.floor((wx - nm.ox) / nm.res).astype(np.int64); iy = np.floor((wy - nm.oy) / nm.res).astype(np.int64)
    h, w = nm.field.shape
    inside = (ix >= 0) & (ix < w) & (iy >= 0) & (iy < h)
    vals = np.where(inside, nm.field[np.clip(iy, 0, h - 1), np.clip(ix, 0, w - 1)], 0.0)
    return vals.mean(axis=1)


def ray_penalty(nm: NavMap, pts: np.ndarray, x: float, y: float, yaw: float) -> float:
    """Bagian berkas yang sinarnya (di 40/65/85% jarak) melewati sel TERISI di peta: pada pose yang benar sinar sampai ke titik ujungnya lewat ruang bebas."""
    c, s = math.cos(yaw), math.sin(yaw); h, w = nm.occ.shape; bad = np.zeros(len(pts), bool)
    for f in RAY_FRACTIONS:
        px, py = pts[:, 0] * f, pts[:, 1] * f
        ix = np.floor((x + c * px - s * py - nm.ox) / nm.res).astype(np.int64); iy = np.floor((y + s * px + c * py - nm.oy) / nm.res).astype(np.int64)
        inside = (ix >= 0) & (ix < w) & (iy >= 0) & (iy < h)
        bad |= inside & nm.occ[np.clip(iy, 0, h - 1), np.clip(ix, 0, w - 1)]
    return float(bad.mean())


def score_pose(nm: NavMap, pts: np.ndarray, x: float, y: float, yaw: float) -> float:
    return float(_score_many(nm, pts, np.array([x]), np.array([y]), yaw)[0])


def _refine(nm: NavMap, pts: np.ndarray, x0: float, y0: float, yaw0: float, span: float = 0.2, dspan_deg: float = 6.0) -> Tuple[float, float, float, float]:
    best = (-1.0, x0, y0, yaw0)
    for step, dstep in ((0.05, math.radians(1.0)), (0.02, math.radians(0.4))):
        xs = x0 + np.arange(-span, span + 1e-9, step); ys = y0 + np.arange(-span, span + 1e-9, step)
        gx, gy = np.meshgrid(xs, ys); gx, gy = gx.ravel(), gy.ravel()
        for dyaw in np.arange(-math.radians(dspan_deg), math.radians(dspan_deg) + 1e-9, dstep):
            sc = _score_many(nm, pts, gx, gy, yaw0 + dyaw); i = int(np.argmax(sc))
            if sc[i] > best[0]:
                best = (float(sc[i]), float(gx[i]), float(gy[i]), yaw0 + float(dyaw))
        _, x0, y0, yaw0 = best; span, dspan_deg = step * 2, math.degrees(dstep) * 2
    return best[0], best[1], best[2], (best[3] + math.pi) % (2 * math.pi) - math.pi


def localize(nm: NavMap, pts: np.ndarray, prior: Optional[Tuple[float, float, float]] = None) -> Fix:
    """Posisi robot di peta navigasi. `prior` (mis. /amcl_pose) dipakai sebagai petunjuk: dipilih bila pasti cocok dengan scan; selain itu pencarian global."""
    if len(pts) < 20:
        return Fix(0, 0, 0, 0.0, 0.0, '-', False, 'scan terlalu sedikit titik valid (LiDAR tertutup/di luar jangkauan?)')
    # 1) pencarian global kasar
    fy, fx = np.nonzero(nm.free[::COARSE_STEP_CELLS, ::COARSE_STEP_CELLS]); fy, fx = fy * COARSE_STEP_CELLS, fx * COARSE_STEP_CELLS
    xs, ys = nm.ox + (fx + 0.5) * nm.res, nm.oy + (fy + 0.5) * nm.res
    if len(xs) == 0:
        return Fix(0, 0, 0, 0.0, 0.0, '-', False, 'peta navigasi tidak punya sel bebas')
    cands: List[Tuple[float, float, float, float]] = []
    for yaw in np.arange(-math.pi, math.pi, math.radians(COARSE_DEG)):
        sc = _score_many(nm, pts, xs, ys, float(yaw))
        for i in np.argsort(sc)[-6:]:
            cands.append((float(sc[i]), float(xs[i]), float(ys[i]), float(yaw)))
    cands.sort(reverse=True)
    picked: List[Tuple[float, float, float, float]] = []
    for c in cands:                                                       # tekan kandidat yang berdekatan; sisakan beberapa yang berbeda
        if all(math.hypot(c[1] - p[1], c[2] - p[2]) > 0.4 or abs((c[3] - p[3] + math.pi) % (2 * math.pi) - math.pi) > math.radians(25) for p in picked):
            picked.append(c)
        if len(picked) >= 10:
            break
    cand = [Candidate(r[1], r[2], r[3], r[0], ray_penalty(nm, pts, r[1], r[2], r[3])) for r in (_refine(nm, pts, c[1], c[2], c[3]) for c in picked)]
    cand.sort(key=lambda c: c.combined, reverse=True)
    best = cand[0]

    def far(a: Candidate, b: Candidate) -> bool:
        return math.hypot(a.x - b.x, a.y - b.y) > 0.6 or abs((a.yaw - b.yaw + math.pi) % (2 * math.pi) - math.pi) > math.radians(25)
    runner = max((c.combined for c in cand[1:] if far(c, best)), default=0.0)
    alts: List[Candidate] = []
    for c in cand:
        if c.score >= MIN_SCORE - 0.1 and all(far(c, a) for a in alts):
            alts.append(c)
        if len(alts) >= 3:
            break
    method = 'pencarian global'
    # 2) petunjuk (AMCL): bila di sekitarnya ada pose yang hampir sebaik pemenang global, pilih itu (menghilangkan ambiguitas ruangan simetris)
    if prior is not None:
        r = _refine(nm, pts, prior[0], prior[1], prior[2], span=0.5, dspan_deg=15.0)
        pc = Candidate(r[1], r[2], r[3], r[0], ray_penalty(nm, pts, r[1], r[2], r[3]))
        if pc.score >= MIN_SCORE and pc.combined >= best.combined - 0.03:
            if far(pc, best):
                runner = max(runner, best.combined)
            best, method = pc, 'AMCL (diverifikasi scan)'
    score = best.combined
    # petunjuk AMCL yang terbukti cocok dengan scan boleh memilih di antara kandidat yang sama bagusnya (ruang simetris); tanpa itu, pemenang harus jelas unggul
    ok = best.score >= MIN_SCORE and ((score - runner) >= MIN_MARGIN or method.startswith('AMCL'))
    note = (f'cocok dengan peta navigasi {nm.name} (skor {score:.2f}' + (f', kandidat lain {runner:.2f}' if runner else '') +
            (', dipilih yang paling dekat dengan /amcl_pose' if method.startswith('AMCL') and (score - runner) < MIN_MARGIN else '') + ')') if ok else \
        (f'skor terlalu rendah ({best.score:.2f} < {MIN_SCORE}): scan tidak cocok dengan peta navigasi (robot di luar peta?)' if best.score < MIN_SCORE
         else f'ambigu: ada tempat lain yang hampir sama cocok (skor {score:.2f} vs {runner:.2f}); pilih yang benar dari gambar kandidat, atau isi manual')
    return Fix(best.x, best.y, best.yaw, score, runner, method, ok, note, alts, (nm, pts))
