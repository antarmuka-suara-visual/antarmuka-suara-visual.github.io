"""Deskriptor pakaian eksplisit: warna + pola/tekstur untuk atasan dan bawahan.

Warna memakai hue (soft-binning) untuk piksel berwarna dan tiga kelas tak-berwarna (hitam/abu/putih),
sehingga lebih tahan perubahan cahaya daripada histogram V. Pola memakai histogram orientasi tepi
(garis-garis/kotak-kotak) dan kerapatan tepi. Bawahan dilewati bila badan terpotong batas bawah frame.
"""
from typing import NamedTuple

import cv2
import numpy as np

HUE_BINS = 12
_SIDE = 64


class Region(NamedTuple):
    color: np.ndarray      # HUE_BINS + 3 (hitam, abu, putih), L1-normalisasi
    orient: np.ndarray     # 8 bin orientasi tepi, L2-normalisasi
    edge: float            # kerapatan tepi 0..1


def _region(bgr):
    if bgr.size == 0 or bgr.shape[0] < 12 or bgr.shape[1] < 12:
        return None
    img = cv2.resize(bgr, (_SIDE, _SIDE), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0].astype(np.float32) * 2.0, hsv[..., 1], hsv[..., 2]
    chroma = (s >= 50) & (v >= 50)
    hist = np.zeros(HUE_BINS + 3, np.float32)
    if chroma.any():
        pos = h[chroma] / (360.0 / HUE_BINS)
        lo = np.floor(pos).astype(int)
        frac = pos - lo
        np.add.at(hist, lo % HUE_BINS, 1 - frac)
        np.add.at(hist, (lo + 1) % HUE_BINS, frac)
    ach = ~chroma
    if ach.any():
        # kelas tak-berwarna dengan pembobotan lembut (hitam≈30, abu≈100, putih≈200) agar perubahan eksposur
        # tidak memindahkan piksel secara drastis antar kelas
        vv = v[ach].astype(np.float32)
        w_black = np.interp(vv, [30, 100], [1, 0])
        w_white = np.interp(vv, [100, 200], [0, 1])
        hist[HUE_BINS] = w_black.sum()
        hist[HUE_BINS + 1] = np.clip(1 - w_black - w_white, 0, 1).sum()
        hist[HUE_BINS + 2] = w_white.sum()
    hist /= max(float(hist.sum()), 1.0)

    g = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (3, 3), 0).astype(np.float32)
    gx, gy = cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1)
    mag = np.hypot(gx, gy)
    ang = (np.arctan2(gy, gx) % np.pi) / np.pi * 8.0
    strong = mag > 40
    orient = np.bincount(np.minimum(ang[strong].astype(int), 7), weights=mag[strong], minlength=8).astype(np.float32)
    n = np.linalg.norm(orient)
    orient = orient / n if n > 0 else orient
    return Region(hist, orient, float(strong.mean()))


def clothing_descriptor(frame, box, frame_h):
    """{'up': Region|None, 'lo': Region|None}. None bila region terlalu kecil / tidak terlihat."""
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    if w < 20 or h < 60:
        return None
    cx1, cx2 = max(x1 + int(w * 0.22), 0), x1 + int(w * 0.78)
    truncated = y2 >= frame_h - 5          # kaki tidak terlihat
    if truncated and h / w < 1.8:
        # pengunjung dekat: hanya kepala+bahu yang masuk bingkai; baju ada di bagian BAWAH kotak (bagian atas = wajah/leher)
        top, bot = 0.58, 0.97
    else:
        top, bot = 0.22, 0.50
    up = _region(frame[max(y1 + int(h * top), 0):max(y1 + int(h * bot), 0), cx1:cx2])
    lo = None if truncated else _region(frame[max(y1 + int(h * 0.56), 0):max(y1 + int(h * 0.92), 0), cx1:cx2])
    if up is None and lo is None:
        return None
    return {"up": up, "lo": lo}


def _bc(p, q):
    return float(np.sqrt(p * q).sum())


def _tex(a: Region, b: Region):
    cos = float(a.orient @ b.orient) if a.orient.any() and b.orient.any() else 0.5
    ed = 1.0 - min(1.0, abs(a.edge - b.edge) / (a.edge + b.edge + 1e-3))
    return 0.6 * cos + 0.4 * ed


def clothing_similarity(a, b):
    """0..1 (1 = pakaian sama); None bila tidak ada region yang bisa dibandingkan."""
    if a is None or b is None:
        return None
    tot, wsum = 0.0, 0.0
    for k, w in (("up", 0.55), ("lo", 0.45)):
        ra, rb = a.get(k), b.get(k)
        if ra is None or rb is None:
            continue
        tot += w * (0.75 * _bc(ra.color, rb.color) + 0.25 * _tex(ra, rb))
        wsum += w
    return tot / wsum if wsum else None
