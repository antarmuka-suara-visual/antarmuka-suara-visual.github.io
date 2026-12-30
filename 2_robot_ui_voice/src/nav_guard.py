"""Pengamat perjalanan (Python murni, tanpa ROS; dipakai nav_bridge.py): kapan robot pemandu perlu berbicara saat berjalan.

- person_blocking : ada orang tepat di depan dan robot melambat/berhenti -> "Permisi, saya mau lewat"
- resumed         : setelah permisi, robot kembali berjalan lancar -> "Terima kasih!"
- stuck           : tidak ada kemajuan lama (bukan karena orang) -> "Sebentar, saya cari jalan lain" (recovery Nav2 tetap bekerja)
- arrived_near    : robot sudah cukup dekat dengan tujuan dan berhenti -> dianggap TIBA (robot ini tidak bisa mundur; toleransi
                    Nav2 20 cm bisa membuatnya terjebak beberapa cm dari titik setelah sedikit kelewatan)
"""
import math

AHEAD_MAX = 1.3          # m: orang lebih dekat dari ini di depan robot dianggap menghalangi
AHEAD_CLOSE = 0.9        # m: sedekat ini langsung dianggap menghalangi walau robot belum berhenti
AHEAD_HALF_ANGLE = math.radians(50)
SLOW_SPEED = 0.05        # m/s
MOVING_SPEED = 0.10      # m/s
SLOW_FOR = 1.0           # s robot pelan sebelum permisi (orang belum terlalu dekat)
RESUME_FOR = 1.0         # s robot lancar lagi sebelum terima kasih
PERMISI_EVERY = 8.0      # s jeda minimal antar permisi
PROGRESS_STEP = 0.10     # m kemajuan minimal
STUCK_AFTER = 20.0       # s tanpa kemajuan -> stuck
STUCK_EVERY = 45.0       # s jeda minimal antar ucapan stuck
ARRIVE_RADIUS = 0.45     # m: sedekat ini dengan titik tujuan = sudah sampai (pemandu tidak perlu presisi 20 cm)
ARRIVE_STILL = 1.5       # s robot diam di dalam radius itu sebelum dinyatakan tiba


def person_ahead(points, max_dist=AHEAD_MAX, half_angle=AHEAD_HALF_ANGLE):
    """Jarak orang terdekat di DEPAN robot (titik (x, y) di kerangka badan robot, x ke depan), atau None."""
    best = None
    for x, y in points:
        d = math.hypot(x, y)
        if x > 0.1 and abs(math.atan2(y, x)) <= half_angle and d <= max_dist:
            best = d if best is None else min(best, d)
    return best


class GoalWatch:
    def __init__(self, now):
        self.slow_since = None
        self.fast_since = None
        self.blocked = False
        self.last_permisi = -1e9
        self.best_dist = None
        self.progress_t = now
        self.last_stuck = -1e9
        self.arrived = False

    def update(self, now, speed, person_dist, dist_remaining, goal_dist=None):
        events = []
        speed = abs(speed or 0.0)
        if speed < SLOW_SPEED:
            self.slow_since = self.slow_since if self.slow_since is not None else now
            self.fast_since = None
        else:
            self.slow_since = None
            if speed >= MOVING_SPEED:
                self.fast_since = self.fast_since if self.fast_since is not None else now
        slow_long = self.slow_since is not None and now - self.slow_since >= SLOW_FOR
        near = goal_dist is not None and goal_dist <= ARRIVE_RADIUS  # di tujuan: orang di depan = yang dituju, bukan penghalang
        if person_dist is not None and not near and (person_dist <= AHEAD_CLOSE or slow_long):
            if not self.blocked or now - self.last_permisi >= PERMISI_EVERY:
                events.append('person_blocking')
                self.blocked, self.last_permisi = True, now
        elif self.blocked and person_dist is None and self.fast_since is not None and now - self.fast_since >= RESUME_FOR:
            events.append('resumed')
            self.blocked = False
        if dist_remaining is not None:
            if self.best_dist is None or dist_remaining < self.best_dist - PROGRESS_STEP:
                self.best_dist, self.progress_t = dist_remaining, now
        if near and not self.arrived and self.slow_since is not None and now - self.slow_since >= ARRIVE_STILL:
            events.append('arrived_near')
            self.arrived = True
        if self.blocked or near:
            self.progress_t = now  # menunggu orang lewat / sudah di dekat tujuan bukan 'macet'
        elif now - self.progress_t >= STUCK_AFTER and now - self.last_stuck >= STUCK_EVERY:
            events.append('stuck')
            self.last_stuck = now
        return events


def is_reset_pose(x, y, initial, tol=0.05):
    """AMCL baru dimulai ulang: pose sama persis dengan initial_pose di parameter Nav2 (bukan posisi sebenarnya)."""
    return initial is not None and math.hypot(x - initial[0], y - initial[1]) <= tol
