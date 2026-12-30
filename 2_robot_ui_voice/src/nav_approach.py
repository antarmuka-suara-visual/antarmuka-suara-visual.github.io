"""Titik berhenti yang lapang di dekat tujuan (Python murni, tanpa ROS; dipakai nav_bridge.py).

Titik dosen dari LTC Mapping adalah posisi MEJA; di costmap Nav2 yang hidup sel itu terisi (meja/kursi terlihat LiDAR), sehingga
planner menolak. Robot cukup berhenti di depan meja: sel bebas terdekat dengan biaya rendah, tidak terhalang dinding peta statis,
lalu menghadap ke meja.
"""
import math
from collections import deque

FREE_MAX_COST = 60       # biaya costmap maksimum untuk titik berhenti (0..100; 99 = inscribed, 100 = terisi)
ADJUST_FROM_COST = 90    # tujuan dengan biaya >= ini (atau tidak diketahui) dicarikan titik berhenti
SEARCH_RADIUS = 1.5      # m dari tujuan asli


class Grid:
    """OccupancyGrid sederhana: data baris-mayor, baris 0 = y terkecil (sama dengan nav_msgs)."""

    def __init__(self, width, height, resolution, ox, oy, data):
        self.w, self.h, self.res, self.ox, self.oy, self.data = width, height, resolution, ox, oy, data

    def cell(self, x, y):
        return int(math.floor((x - self.ox) / self.res)), int(math.floor((y - self.oy) / self.res))

    def center(self, c, r):
        return self.ox + (c + 0.5) * self.res, self.oy + (r + 0.5) * self.res

    def value(self, c, r):
        if 0 <= c < self.w and 0 <= r < self.h:
            return self.data[r * self.w + c]
        return None


def _line_clear(static, x0, y0, x1, y1):
    """Garis lurus tidak menembus dinding peta statis (sel terisi >= 65)."""
    if static is None:
        return True
    n = max(1, int(math.hypot(x1 - x0, y1 - y0) / (static.res * 0.5)))
    for i in range(1, n):
        t = i / n
        v = static.value(*static.cell(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))
        if v is not None and v >= 65:
            return False
    return True


def approach_pose(costmap, static, x, y, yaw):
    """(x, y, yaw, digeser_m) titik berhenti, atau None bila tidak ada tempat lapang dalam SEARCH_RADIUS.
    Tujuan yang sudah lapang dikembalikan apa adanya (yaw asli dipertahankan)."""
    c0, r0 = costmap.cell(x, y)
    v0 = costmap.value(c0, r0)
    if v0 is not None and 0 <= v0 < ADJUST_FROM_COST:
        return x, y, yaw, 0.0
    max_cells = int(SEARCH_RADIUS / costmap.res)
    seen = {(c0, r0)}
    queue = deque([(c0, r0)])
    best = None
    while queue:
        c, r = queue.popleft()
        cx, cy = costmap.center(c, r)
        d = math.hypot(cx - x, cy - y)  # semua sel dalam radius diperiksa (~2.800 sel): BFS grid != urutan jarak Euclid
        v = costmap.value(c, r)
        if v is not None and 0 <= v <= FREE_MAX_COST and _line_clear(static, cx, cy, x, y):
            if best is None or d < best[0]:
                best = (d, cx, cy)
        for dc, dr in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nc, nr = c + dc, r + dr
            if (nc, nr) not in seen and abs(nc - c0) <= max_cells and abs(nr - r0) <= max_cells \
                    and math.hypot(nc - c0, nr - r0) <= max_cells:
                seen.add((nc, nr))
                queue.append((nc, nr))
    if best is None:
        return None
    d, cx, cy = best
    face = math.atan2(y - cy, x - cx) if d > 1e-6 else yaw  # hadap ke meja/titik asli
    return cx, cy, face, d
