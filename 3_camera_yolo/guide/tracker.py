"""Tracker orang ala ByteTrack (Kalman + IoU, dua tahap asosiasi), ringan tanpa dependensi berat.

 - ID baru diberikan hanya setelah `min_hits` deteksi (kedipan sesaat tidak menghabiskan ID).
 - Track yang sementara tidak terdeteksi ("coasting") tetap dilaporkan dengan kotak prediksi hingga
   `coast_frames`, supaya kedipan detektor tidak langsung dianggap target hilang.
 - Track dibuang setelah `max_age` frame tanpa deteksi.
"""
from dataclasses import dataclass

import numpy as np
from scipy.optimize import linear_sum_assignment


def iou_matrix(a, b):
    """a: Nx4, b: Mx4 (xyxy) → NxM IoU."""
    if len(a) == 0 or len(b) == 0:
        return np.zeros((len(a), len(b)), np.float32)
    ix1 = np.maximum(a[:, None, 0], b[None, :, 0])
    iy1 = np.maximum(a[:, None, 1], b[None, :, 1])
    ix2 = np.minimum(a[:, None, 2], b[None, :, 2])
    iy2 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(ix2 - ix1, 0, None) * np.clip(iy2 - iy1, 0, None)
    area_a = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1])
    area_b = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / np.maximum(area_a[:, None] + area_b[None, :] - inter, 1e-9)


class _Kalman:
    """Keadaan [cx, cy, w, h, vx, vy, vw, vh], kecepatan konstan."""
    SP, SV = 1 / 20, 1 / 160

    def __init__(self, box):
        x1, y1, x2, y2 = box
        self.x = np.array([(x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1, 0, 0, 0, 0], np.float64)
        h = max(self.x[3], 1.0)
        self.P = np.diag(np.square([2 * self.SP * h] * 4 + [10 * self.SV * h] * 4))
        self.F = np.eye(8)
        self.F[:4, 4:] = np.eye(4)

    def predict(self):
        h = max(self.x[3], 1.0)
        Q = np.diag(np.square([self.SP * h] * 4 + [self.SV * h] * 4))
        self.x = self.F @ self.x
        self.P = self.F @ self.P @ self.F.T + Q
        self.x[2:4] = np.maximum(self.x[2:4], 1.0)

    def update(self, box):
        x1, y1, x2, y2 = box
        z = np.array([(x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1])
        h = max(self.x[3], 1.0)
        R = np.diag(np.square([self.SP * h] * 4))
        H = np.hstack([np.eye(4), np.zeros((4, 4))])
        S = H @ self.P @ H.T + R
        K = self.P @ H.T @ np.linalg.inv(S)
        self.x = self.x + K @ (z - H @ self.x)
        self.P = (np.eye(8) - K @ H) @ self.P

    @property
    def box(self):
        cx, cy, w, h = self.x[:4]
        return np.array([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], np.float32)


class _Track:
    def __init__(self, box, score):
        self.kf = _Kalman(box)
        self.hits, self.since = 1, 0
        self.gap = 0                 # berapa frame track ini sempat tak terdeteksi sebelum tersambung lagi
        self.score = score
        self.id = None

    def mark(self, box, score):
        self.gap = max(self.since - 1, 0)      # since sudah dinaikkan saat prediksi frame ini
        self.kf.update(box)
        self.hits += 1
        self.since = 0
        self.score = score


@dataclass
class Tracked:
    track_id: int
    box: tuple
    score: float
    coasting: bool      # True = tidak terdeteksi frame ini, kotak hasil prediksi
    gap: int = 0        # >0: track ini baru tersambung lagi setelah sekian frame hilang (bisa saja orang lain di posisi yang sama)


class Tracker:
    def __init__(self, conf_high=0.4, match_iou=0.3, low_match_iou=0.5, min_hits=2, max_age=30, coast_frames=3):
        self.conf_high, self.match_iou, self.low_match_iou = conf_high, match_iou, low_match_iou
        self.min_hits, self.max_age, self.coast = min_hits, max_age, coast_frames
        self.tracks: list[_Track] = []
        self._next = 1

    def _associate(self, tracks, boxes, thr):
        if not tracks or len(boxes) == 0:
            return [], list(range(len(tracks))), list(range(len(boxes)))
        tb = np.stack([t.kf.box for t in tracks])
        iou = iou_matrix(tb, boxes)
        # pemecah seri saat kotak saling menimpa: jarak pusat terhadap posisi prediksi (arah gerak)
        tc = np.stack([(tb[:, 0] + tb[:, 2]) / 2, (tb[:, 1] + tb[:, 3]) / 2], 1)
        dc = np.stack([(boxes[:, 0] + boxes[:, 2]) / 2, (boxes[:, 1] + boxes[:, 3]) / 2], 1)
        hh = np.maximum(tb[:, 3] - tb[:, 1], 1.0)[:, None]
        dist = np.clip(np.linalg.norm(tc[:, None] - dc[None], axis=2) / hh, 0, 1)
        cost = (1.0 - iou) + 0.3 * dist
        cost[iou < thr] = 1e6
        r, c = linear_sum_assignment(cost)
        pairs = [(i, j) for i, j in zip(r, c) if cost[i, j] < 1e6]
        mi, mj = {i for i, _ in pairs}, {j for _, j in pairs}
        return pairs, [i for i in range(len(tracks)) if i not in mi], [j for j in range(len(boxes)) if j not in mj]

    def update(self, boxes, scores) -> list[Tracked]:
        for t in self.tracks:
            t.kf.predict()
            t.since += 1
        high = scores >= self.conf_high
        hb, hs = boxes[high], scores[high]
        lb, ls = boxes[~high], scores[~high]

        pool = list(self.tracks)
        pairs, un_t, un_h = self._associate(pool, hb, self.match_iou)
        for i, j in pairs:
            pool[i].mark(hb[j], hs[j])
        # tahap 2: deteksi berskor rendah hanya untuk track yang sudah mapan & baru saja hilang
        rest = [pool[i] for i in un_t if pool[i].id is not None and pool[i].since <= 5]
        pairs2, _, _ = self._associate(rest, lb, self.low_match_iou)
        for i, j in pairs2:
            rest[i].mark(lb[j], ls[j])
        for j in un_h:
            self.tracks.append(_Track(hb[j], hs[j]))

        out = []
        alive = []
        for t in self.tracks:
            if t.id is None:
                if t.since > 0:                 # calon track yang tidak langsung terkonfirmasi: buang
                    continue
                if t.hits >= self.min_hits:
                    t.id, self._next = self._next, self._next + 1
            if t.since > self.max_age:
                continue
            alive.append(t)
            if t.id is not None and t.since <= self.coast:
                out.append(Tracked(t.id, tuple(int(round(v)) for v in t.kf.box), float(t.score), t.since > 0,
                           t.gap if t.since == 0 else 0))
        self.tracks = alive
        return out
