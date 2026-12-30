"""Pengendali navigasi untuk backend UI: ROS 2/Nav2 nyata (lewat nav_bridge.py) atau simulasi lama.

NAV_MODE=ros2 -> goal dikirim ke Nav2; status hanya dari laporan Nav2.
NAV_MODE=sim  -> simulasi 9 detik (default, untuk laptop). Tidak menggerakkan robot.
"""
from __future__ import annotations
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
ACCEPT_TIMEOUT = float(os.environ.get('NAV_ACCEPT_TIMEOUT', '8'))
HEARTBEAT_TIMEOUT = float(os.environ.get('NAV_HEARTBEAT_TIMEOUT', '5'))
REASONS = {
    'nav2_unavailable': 'Sistem navigasi robot belum siap. Silakan hubungi petugas.',
    'not_localized': 'Robot belum mengetahui posisinya di peta. Silakan hubungi petugas.',
    'busy': 'Robot sedang mengantar. Tunggu perjalanan selesai.',
    'goal_blocked': 'Maaf, area tujuan sedang terhalang. Coba lagi sebentar lagi, ya.',
    'no_path': 'Maaf, jalan menuju tujuan itu belum bisa saya lewati. Silakan hubungi petugas, ya.',
}


class NavError(Exception):
    """Pesan sudah ramah pengguna; detail teknis ditulis ke log. .reason = kode jembatan (mis. 'no_path') bila ada."""
    reason = None


def dosen_key(name):
    return 'dosen:' + ' '.join(str(name).casefold().split())


def load_waypoints(path):
    """Kembalikan {nama: (x, y, yaw)}; nilai null/tidak valid DIABAIKAN (waypoint dianggap belum siap).
    Titik meja dosen (bagian "dosen", kunci = nama panggilan, mis. "Pak Yani") memakai kunci dosen_key(nama)."""
    data = json.loads(Path(path).read_text())
    result = {}
    entries = list((data.get('waypoints') or {}).items())
    entries += [(dosen_key(n), w) for n, w in (data.get('dosen') or {}).items()]
    for name, w in entries:
        try:
            x, y, yaw = (float(w[k]) for k in ('x', 'y', 'yaw'))
        except (TypeError, ValueError, KeyError):
            continue
        if all(math.isfinite(v) for v in (x, y, yaw)):
            result[name] = (x, y, yaw)
    return result


def waypoint_map_name(path):
    """Nama peta tempat koordinat diukur (kunci "peta"), atau None bila tidak dicatat."""
    try:
        return json.loads(Path(path).read_text()).get('peta') or None
    except Exception:
        return None


def map_bounds(yaml_path):
    """(xmin, ymin, xmax, ymax) dari peta Nav2 (yaml + header pgm), atau None bila tak terbaca."""
    try:
        text = Path(yaml_path).read_text()
        res = float(re.search(r'^resolution:\s*([-\d.eE]+)', text, re.M).group(1))
        ox, oy = (float(v) for v in re.search(r'^origin:\s*\[\s*([-\d.eE]+)\s*,\s*([-\d.eE]+)', text, re.M).groups())
        image = Path(yaml_path).parent / re.search(r'^image:\s*(\S+)', text, re.M).group(1)
        with open(image, 'rb') as f:
            tokens = []
            while len(tokens) < 4:
                line = f.readline().split(b'#')[0].split()
                tokens += line
        width, height = int(tokens[1]), int(tokens[2])
        return ox, oy, ox + width * res, oy + height * res
    except Exception as exc:
        print(f'[NAV] Batas peta tidak dapat dibaca ({exc}); validasi batas dilewati.', flush=True)
        return None


class SimController:
    """Tanpa robot. Bila peta tersedia (NAV_MAP_YAML): robot di layar mengikuti jalur A* di peta (tidak menembus dinding) dengan
    kecepatan SIM_SPEED m/dtk (bawaan 2,0), dan posisinya diingat antarperjalanan (mulai dari Lobi atau SIM_START="x,y,yaw").
    Tanpa peta: perilaku lama, tiba setelah 9 detik."""
    simulation = True

    def __init__(self):
        self.goals = {}
        self.speed = max(0.05, float(os.environ.get('SIM_SPEED', '2.0')))     # m/dtk; dipercepat untuk uji (robot nyata sekitar 0,3)
        self.pose = None
        yaml = os.environ.get('NAV_MAP_YAML', '').strip()
        self.map_yaml = yaml if yaml and Path(yaml).is_file() else None
        if self.map_yaml:
            try:
                if os.environ.get('SIM_START'):
                    x, y, yaw = (float(v) for v in os.environ['SIM_START'].split(','))
                else:
                    x, y, yaw = self._coordinates('wp_lobi')
                self.pose = {'x': x, 'y': y, 'yaw': yaw}
            except Exception as exc:
                print(f'[SIM] posisi awal tidak ada ({exc}); simulasi lama dipakai.', flush=True)
                self.map_yaml = None

    def health(self):
        return {'mode': 'sim', 'ready': True}

    def _plan(self, goal):
        import sim_path
        return sim_path.muat(self.map_yaml).jalur((self.pose['x'], self.pose['y']), goal)

    def check_goal(self, waypoint, target=None, planner=None):
        if not self.map_yaml:
            return None  # simulasi tanpa peta: selalu bisa
        self._advance()
        path = self._plan(self._coordinates(waypoint, target)[:2])
        if not path:
            exc = NavError(REASONS['no_path'])
            exc.reason = 'no_path'
            raise exc
        return path

    def _coordinates(self, waypoint, target=None, quiet=False):
        points = load_waypoints(os.environ.get('NAV_WAYPOINTS') or BASE / 'config' / 'waypoints_real.json')
        key = dosen_key(target) if target and dosen_key(target) in points else waypoint
        if key not in points:
            raise NavError('Titik tujuan belum ada.')
        return points[key]

    def clear_costmaps(self):
        return True

    def pop_events(self, goal_id):
        return []

    def _along(self, g, now):
        """(pose, sisa_m) pada saat `now` di sepanjang jalur goal."""
        p, c = g['path'], g['cum']
        s = min(c[-1], max(0.0, (now - g['t']) * self.speed))
        i = max(1, min(len(p) - 1, next((k for k, v in enumerate(c) if v >= s), len(p) - 1)))
        f = (s - c[i - 1]) / max(1e-9, c[i] - c[i - 1])
        a, b = p[i - 1], p[i]
        look = p[min(len(p) - 1, i + 4)]                       # arah hadap dari beberapa titik ke depan (belok halus)
        return {'x': a[0] + (b[0] - a[0]) * f, 'y': a[1] + (b[1] - a[1]) * f, 'yaw': math.atan2(look[1] - a[1], look[0] - a[0])}, c[-1] - s

    def _advance(self):
        for g in self.goals.values():
            if g.get('path') and not g['cancelled'] and not g.get('done'):
                self.pose, sisa = self._along(g, time.monotonic())
                g['done'] = sisa <= 1e-6

    def view(self, goal_id):
        """Pose, jalur, dan tujuan untuk peta di layar."""
        g = self.goals.get(goal_id)
        if not g or not g.get('goal_xy'):
            return {'pose': self.pose, 'path': None, 'goal_xy': None}
        if g.get('path'):
            self._advance()
            pose = g['stop'] if g['cancelled'] else self._along(g, time.monotonic())[0]
            return {'pose': pose, 'path': g['path'], 'goal_xy': list(g['goal_xy'])}
        a, b = (0.0, 0.0), g['goal_xy']
        f = min(1.0, (time.monotonic() - g['t']) / 9.0)
        pose = {'x': a[0] + (b[0] - a[0]) * f, 'y': a[1] + (b[1] - a[1]) * f, 'yaw': math.atan2(b[1] - a[1], b[0] - a[0])}
        n = 12
        path = [[round(a[0] + (b[0] - a[0]) * i / n, 2), round(a[1] + (b[1] - a[1]) * i / n, 2)] for i in range(n + 1)]
        return {'pose': pose, 'path': path, 'goal_xy': list(b)}

    def send_goal(self, goal_id, waypoint, label, target=None, bt=None):
        goal_xy = None
        try:
            goal_xy = list(self._coordinates(waypoint, target)[:2])
        except Exception:
            pass
        path = cum = None
        if self.map_yaml and goal_xy:
            self._advance()
            for g in self.goals.values():                       # hanya satu perjalanan aktif
                g['done'] = True
            path = self._plan(goal_xy)
            if not path:
                exc = NavError(REASONS['no_path'])
                exc.reason = 'no_path'
                raise exc
            if len(path) < 2:
                path = path * 2
            cum = [0.0]
            for a, b in zip(path, path[1:]):
                cum.append(cum[-1] + math.dist(a, b))
        self.goals[goal_id] = {'t': time.monotonic(), 'cancelled': False, 'goal_xy': goal_xy, 'path': path, 'cum': cum, 'stop': None}

    def poll(self, goal_id):
        g = self.goals.get(goal_id)
        if not g:
            return {'state': 'failed', 'reason': 'goal tidak dikenal'}
        if g['cancelled']:
            return {'state': 'canceled'}
        if g.get('path'):
            sisa = self._along(g, time.monotonic())[1]
            self._advance()
            return {'state': 'succeeded' if sisa <= 1e-6 else 'navigating', 'distance': round(sisa, 2)}
        return {'state': 'succeeded' if time.monotonic() - g['t'] >= 9 else 'navigating'}

    def cancel(self, goal_id, wait=0.0):
        g = self.goals.get(goal_id)
        if g and not g['cancelled']:
            if g.get('path') and not g.get('done'):
                self.pose = self._along(g, time.monotonic())[0]    # robot berhenti di tempatnya sekarang
            g['stop'] = self.pose
            g['cancelled'] = True
        return True

    def shutdown(self):
        pass


class RosController:
    simulation = False

    def __init__(self, bridge_cmd=None, waypoints_path=None, map_yaml=None):
        self.waypoints_path = Path(waypoints_path or os.environ.get('NAV_WAYPOINTS') or BASE / 'config' / 'waypoints_real.json')
        self.map_yaml = map_yaml if map_yaml is not None else os.environ.get('NAV_MAP_YAML', '')
        py, bridge = os.environ.get('NAV_PYTHON', '/usr/bin/python3'), str(BASE / 'src' / 'nav_bridge.py')
        ros_env = os.environ.get('NAV_ROS_ENV')  # mis. ~/robot_env.sh; hanya proses jembatan yang memuat ROS
        self.bridge_cmd = bridge_cmd or (['bash', '-c', 'source "$1" && exec "$2" "$3"', 'nav', ros_env, py, bridge]
                                         if ros_env else [py, bridge])
        self.cv = threading.Condition()
        self.proc = None
        self.goals = {}            # id -> {'state','reason','distance','cancel_at','cancels'}
        self.last_hb = 0.0
        self.nav2 = self.tf = False
        self.lost_goal_ids = set()
        self.checks = {}           # id pemeriksaan -> jawaban jembatan ('checked'/'rejected')
        self.pose = None           # pose robot terakhir di frame map
        self._closing = False
        self._start_bridge()
        threading.Thread(target=self._watchdog, daemon=True).start()

    # -- proses jembatan --------------------------------------------------
    def _start_bridge(self):
        logs = BASE / 'logs'
        logs.mkdir(exist_ok=True)
        err = open(logs / 'nav_bridge.log', 'ab')
        self.proc = subprocess.Popen(self.bridge_cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                                     text=True, bufsize=1, cwd=str(BASE))
        self.last_hb = 0.0
        threading.Thread(target=self._reader, args=(self.proc,), daemon=True).start()
        print(f'[NAV] Jembatan Nav2 dimulai (pid {self.proc.pid}).', flush=True)

    def _alive(self):
        return self.proc is not None and self.proc.poll() is None

    def _send(self, **cmd):
        try:
            self.proc.stdin.write(json.dumps(cmd) + '\n')
            self.proc.stdin.flush()
            return True
        except Exception as exc:
            print(f'[NAV] Gagal mengirim ke jembatan: {exc}', flush=True)
            return False

    def _reader(self, proc):
        for line in proc.stdout:
            try:
                ev = json.loads(line)
            except ValueError:
                print(f'[NAV bridge] {line.strip()}', flush=True)
                continue
            with self.cv:
                kind, gid = ev.get('ev'), ev.get('id')
                if kind == 'hb':
                    self.last_hb, self.nav2, self.tf = time.monotonic(), ev.get('nav2'), ev.get('tf')
                elif kind == 'ready':
                    self.last_hb = time.monotonic()
                elif kind == 'pose':
                    self.pose = {'x': ev.get('x'), 'y': ev.get('y'), 'yaw': ev.get('yaw')}
                elif kind == 'error':
                    print(f'[NAV bridge] error: {ev.get("reason")}', flush=True)
                elif kind in ('relocalized', 'localization_lost'):
                    print(f'[NAV] {kind}: {ev.get("note") or ev.get("reason") or ""} {ev.get("x", "")} {ev.get("y", "")}', flush=True)
                elif gid in self.checks:
                    self.checks[gid] = ev
                elif gid in self.goals:
                    g = self.goals[gid]
                    if kind == 'accepted' and g['state'] == 'pending':
                        g['state'] = 'navigating'
                        if ev.get('x') is not None:
                            g['goal_xy'] = [ev['x'], ev['y']]
                    elif kind == 'path':
                        g['path'] = ev.get('pts')
                    elif kind == 'rejected':
                        g.update(state='rejected', reason=ev.get('reason'))
                    elif kind == 'adjusted':
                        g['adjusted'] = (ev.get('x'), ev.get('y'), ev.get('moved'))
                    elif kind == 'feedback':
                        g['distance'] = ev.get('distance')
                    elif kind in ('person_blocking', 'resumed', 'stuck'):
                        g.setdefault('events', []).append(kind)  # diucapkan oleh backend (permisi/terima kasih)
                    elif kind == 'result':
                        g['state'] = ev.get('status', 'failed')
                    if kind not in ('feedback', 'path'):  # umpan balik Nav2 (beberapa kali per detik) tidak dicetak
                        print(f'[NAV] {gid[:8]} {kind} {ev.get("status") or ev.get("reason") or ""}', flush=True)
                self.cv.notify_all()
        with self.cv:  # jembatan mati
            if proc is self.proc and not self._closing:
                print('[NAV] Jembatan Nav2 berhenti.', flush=True)
                for gid, g in self.goals.items():
                    if g['state'] in ('pending', 'navigating', 'cancelling'):
                        g.update(state='failed', reason='koneksi terputus')
                        self.lost_goal_ids.add(gid)
            self.cv.notify_all()

    def _watchdog(self):
        """Pantau jembatan: pulihkan proses, ulangi pembatalan, tandai gagal jika kontak hilang."""
        while not self._closing:
            time.sleep(0.5)
            with self.cv:
                now = time.monotonic()
                if not self._alive():
                    if self.lost_goal_ids:  # robot mungkin masih berjalan: nyalakan ulang & batalkan semua goal
                        self._start_bridge()
                        self._send(cmd='cancel_all')
                        self.lost_goal_ids.clear()
                    elif not self._closing:
                        self._start_bridge()
                    continue
                active = [(i, g) for i, g in self.goals.items() if g['state'] in ('pending', 'navigating', 'cancelling')]
                if active and self.last_hb and now - self.last_hb > HEARTBEAT_TIMEOUT:
                    for gid, g in active:
                        print('[NAV] Heartbeat jembatan hilang saat goal aktif; menandai gagal & membatalkan.', flush=True)
                        g.update(state='failed', reason='koneksi terputus')
                    self._send(cmd='cancel_all')
                for gid, g in self.goals.items():  # batal belum terkonfirmasi: ulangi
                    if g['state'] == 'cancelling' and now - g['cancel_at'] >= 1.0 and g['cancels'] < 15:
                        g['cancel_at'], g['cancels'] = now, g['cancels'] + 1
                        self._send(cmd='cancel', id=gid)
                    elif g['state'] == 'cancelling' and g['cancels'] >= 15:
                        print(f'[NAV] PERINGATAN: pembatalan {gid[:8]} belum terkonfirmasi — hentikan robot manual!', flush=True)
                        g['cancels'] = 99

    # -- API ----------------------------------------------------------------
    def health(self):
        with self.cv:
            fresh = self._alive() and self.last_hb and time.monotonic() - self.last_hb < HEARTBEAT_TIMEOUT
            return {'mode': 'ros2', 'ready': bool(fresh and self.nav2 and self.tf), 'bridge': bool(fresh),
                    'nav2': bool(self.nav2), 'localized': bool(self.tf)}

    def available_targets(self):
        """Nama tujuan yang sudah punya koordinat (untuk pesan ramah), mis. ['Pak Yani', 'Pak Pang', 'Lobi']."""
        try:
            data = json.loads(self.waypoints_path.read_text())
            points = load_waypoints(self.waypoints_path)
        except Exception:
            return []
        names = [n for n in (data.get('dosen') or {}) if dosen_key(n) in points]
        rooms = {'wp_komputer': 'ruang Teknik Komputer', 'wp_elektro': 'ruang Teknik Elektro', 'wp_lobi': 'Lobi'}
        return names + [label for wp, label in rooms.items() if wp in points]

    def _coordinates(self, waypoint, target=None, quiet=False):
        try:
            points = load_waypoints(self.waypoints_path)
        except Exception as exc:
            print(f'[NAV] waypoints_real.json tidak terbaca: {exc}', flush=True)
            raise NavError('Konfigurasi tujuan navigasi belum siap. Silakan hubungi petugas.')
        measured_on = waypoint_map_name(self.waypoints_path)
        active_map = Path(self.map_yaml).stem if self.map_yaml else None
        if measured_on and active_map and measured_on != active_map:
            print(f'[NAV] Koordinat diukur di peta {measured_on}, tetapi Nav2 memakai {active_map}; ditolak.', flush=True)
            raise NavError('Peta navigasi berbeda dengan titik tujuan. Silakan hubungi petugas.')
        key = dosen_key(target) if target and dosen_key(target) in points else waypoint
        if key not in points:
            if not quiet:
                print(f'[NAV] Koordinat nyata untuk {target or waypoint} belum diisi di {self.waypoints_path}.', flush=True)
            siap = self.available_targets()
            daftar = (', '.join(siap[:-1]) + ' dan ' + siap[-1]) if len(siap) > 1 else ''.join(siap)
            raise NavError(f'Maaf, titik {target or "tujuan itu"} belum tersedia di peta saya.'
                           + (f' Untuk sekarang saya bisa mengantar ke {daftar}.' if daftar else ' Silakan hubungi petugas.'))
        x, y, yaw = points[key]
        waypoint = key
        bounds = map_bounds(self.map_yaml) if self.map_yaml else None
        if bounds and not (bounds[0] <= x <= bounds[2] and bounds[1] <= y <= bounds[3]):
            print(f'[NAV] {waypoint} ({x},{y}) di luar peta {bounds}; ditolak.', flush=True)
            raise NavError('Koordinat tujuan di luar peta navigasi. Silakan hubungi petugas.')
        return x, y, yaw

    def check_goal(self, waypoint, target=None, timeout=6.0, planner=None):
        """Pastikan tujuan bisa dituju SEKARANG (koordinat, Nav2, lokalisasi, area tidak terhalang) tanpa mengirim goal.
        Dipakai sebelum robot mengucapkan 'saya antar'. Melempar NavError dengan pesan ramah bila tidak bisa."""
        x, y, yaw = self._coordinates(waypoint, target)
        check_id = 'cek-' + os.urandom(6).hex()
        with self.cv:
            if not self.health_unlocked():
                raise NavError('Pengendali navigasi robot tidak tersedia. Silakan hubungi petugas.')
            self.checks[check_id] = None
            try:
                if not self._send(cmd='check', id=check_id, x=x, y=y, yaw=yaw, planner=planner):
                    raise NavError('Pengendali navigasi robot tidak tersedia. Silakan hubungi petugas.')
                deadline = time.monotonic() + timeout
                while self.checks[check_id] is None and time.monotonic() < deadline:
                    self.cv.wait(deadline - time.monotonic())
                ev = self.checks[check_id]
            finally:
                self.checks.pop(check_id, None)
        if ev is None:
            raise NavError('Navigasi tidak menjawab. Silakan coba lagi.')
        if ev.get('ev') == 'rejected':
            print(f'[NAV] Pemeriksaan tujuan ditolak: {ev.get("reason")}', flush=True)
            err = NavError(REASONS.get(ev.get('reason'), 'Perintah navigasi ditolak. Silakan coba lagi.'))
            err.reason = ev.get('reason')
            raise err
        return ev.get('pts')  # jalur rencana (untuk ditampilkan di peta selagi robot masih bicara)

    def clear_costmaps(self):
        """Hapus rintangan lama di costmap (mis. orang yang sudah pergi) sebelum merencanakan ulang."""
        with self.cv:
            return self._alive() and self._send(cmd='clear_costmaps')

    def send_goal(self, goal_id, waypoint, label, target=None, bt=None):
        x, y, yaw = self._coordinates(waypoint, target)
        with self.cv:
            h = self.health_unlocked()
            if not h:
                raise NavError('Pengendali navigasi robot tidak tersedia. Silakan hubungi petugas.')
            self.goals[goal_id] = {'state': 'pending', 'reason': None, 'distance': None, 'cancel_at': 0.0, 'cancels': 0}
            if not self._send(cmd='goal', id=goal_id, x=x, y=y, yaw=yaw, label=label, bt=bt):
                self.goals[goal_id]['state'] = 'failed'
                raise NavError('Perintah belum diterima pengendali navigasi.')
            deadline = time.monotonic() + ACCEPT_TIMEOUT
            while self.goals[goal_id]['state'] == 'pending':
                left = deadline - time.monotonic()
                if left <= 0:
                    self.goals[goal_id]['state'] = 'cancelling'
                    self.goals[goal_id]['cancel_at'] = time.monotonic()
                    self._send(cmd='cancel', id=goal_id)
                    raise NavError('Navigasi tidak menjawab. Perintah dibatalkan; silakan coba lagi.')
                self.cv.wait(left)
            g = self.goals[goal_id]
            if g['state'] == 'rejected':
                print(f'[NAV] Goal ditolak: {g["reason"]}', flush=True)
                raise NavError(REASONS.get(g['reason'], 'Perintah navigasi ditolak. Silakan coba lagi.'))
            if g['state'] != 'navigating':
                raise NavError('Navigasi tidak dapat dimulai. Silakan coba lagi.')

    def health_unlocked(self):
        fresh = self._alive() and self.last_hb and time.monotonic() - self.last_hb < HEARTBEAT_TIMEOUT
        if not fresh:
            print('[NAV] Jembatan Nav2 tidak mengirim heartbeat.', flush=True)
        elif not self.nav2:
            print('[NAV] Action server /navigate_to_pose belum tersedia.', flush=True)
        elif not self.tf:
            print('[NAV] TF map->base_footprint belum ada (AMCL belum lokalisasi?).', flush=True)
        return bool(fresh)  # alasan nav2/tf spesifik dilaporkan oleh jembatan sebagai 'rejected'

    def pop_events(self, goal_id):
        """Kejadian perjalanan yang belum diproses (person_blocking/resumed/stuck), lalu dikosongkan."""
        with self.cv:
            g = self.goals.get(goal_id) or {}
            events, g['events'] = g.get('events', []), []
            return events

    def view(self, goal_id):
        """Untuk peta di layar: pose robot, jalur global dan titik tujuan perjalanan ini."""
        with self.cv:
            g = self.goals.get(goal_id) or {}
            return {'pose': self.pose, 'path': g.get('path'), 'goal_xy': g.get('goal_xy')}

    def poll(self, goal_id):
        with self.cv:
            g = self.goals.get(goal_id)
            if not g:
                return {'state': 'failed', 'reason': 'goal tidak dikenal'}
            return {'state': g['state'], 'reason': g['reason'], 'distance': g['distance']}

    def cancel(self, goal_id, wait=3.0):
        with self.cv:
            g = self.goals.get(goal_id)
            if not g or g['state'] not in ('pending', 'navigating', 'cancelling'):
                return True
            g['state'], g['cancel_at'] = 'cancelling', time.monotonic()
            self._send(cmd='cancel', id=goal_id)
            deadline = time.monotonic() + wait
            while g['state'] == 'cancelling' and time.monotonic() < deadline:
                self.cv.wait(deadline - time.monotonic())
            return g['state'] != 'cancelling'

    def shutdown(self):
        with self.cv:
            for gid, g in self.goals.items():
                if g['state'] in ('pending', 'navigating', 'cancelling'):
                    self._send(cmd='cancel', id=gid)
            self._closing = True
        try:
            self.proc.stdin.close()  # EOF -> jembatan membatalkan semua goal lalu keluar
            self.proc.wait(timeout=4)
        except Exception:
            self.proc.kill()


def create_controller():
    mode = os.environ.get('NAV_MODE', 'sim').strip().lower()
    if mode == 'ros2':
        return RosController()
    if mode != 'sim':
        raise RuntimeError(f'NAV_MODE tidak dikenal: {mode} (gunakan sim atau ros2)')
    return SimController()
