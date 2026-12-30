#!/usr/bin/python3
"""Pemeriksa kesehatan robot pemandu (hanya MEMBACA, tidak menggerakkan robot). Pakai lewat cek_kesehatan.sh.

Memeriksa: layanan robot, sensor (LiDAR/odometri/TF), Nav2 + DBL-GNG, kualitas lokalisasi, kondisi costmap di sekitar robot,
zona STOP, aplikasi UI, suara, LLM, cache suara, kiosk, konsistensi konfigurasi peta/titik, sumber daya Jetson.
Hasil: OK / WARN (perlu perhatian) / FAIL (robot belum layak dipakai). Kode keluar 1 bila ada FAIL.
"""
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / 'tools'))
sys.path.insert(0, str(BASE / 'src'))
results = []


def add(level, name, detail=''):
    results.append(level)
    print(f'[{level:4}] {name}' + (f': {detail}' if detail else ''), flush=True)


def sh(cmd, timeout=10):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except Exception:
        return ''


# ---------------------------------------------------------------- layanan & sumber daya
for svc in ('robot-hardware', 'robot-nav'):
    state = sh(f'XDG_RUNTIME_DIR=/run/user/$(id -u) systemctl --user is-active {svc}.service')
    add('OK' if state == 'active' else 'FAIL', f'layanan {svc}', state or 'tidak diketahui')

free_gb = shutil.disk_usage('/').free / 1e9
add('OK' if free_gb > 5 else ('WARN' if free_gb > 1 else 'FAIL'), 'ruang disk', f'{free_gb:.0f} GB kosong')
mem = {k: int(v.split()[0]) for k, v in (l.split(':', 1) for l in open('/proc/meminfo'))}
avail = mem['MemAvailable'] / 1024
add('OK' if avail > 800 else ('WARN' if avail > 300 else 'FAIL'), 'RAM tersedia', f'{avail:.0f} MB')
temps = []
for p in Path('/sys/class/thermal').glob('thermal_zone*/temp'):
    try:
        temps.append(int(p.read_text()) / 1000)
    except Exception:
        pass
if temps:
    t = max(temps)
    add('OK' if t < 75 else ('WARN' if t < 88 else 'FAIL'), 'suhu tertinggi', f'{t:.0f} C')
thr = sh('dmesg 2>/dev/null | grep -i -c "over-current"')
conf = dict(l.split('=', 1) for l in (Path.home() / 'robot.conf').read_text().split() if '=' in l) if (Path.home() / 'robot.conf').exists() else {}

# ---------------------------------------------------------------- ROS
import rclpy  # noqa: E402
from nav2_msgs.action import ComputePathToPose, NavigateToPose  # noqa: E402
from nav_msgs.msg import OccupancyGrid, Odometry  # noqa: E402
from rclpy.action import ActionClient  # noqa: E402
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy, qos_profile_sensor_data  # noqa: E402
from rclpy.time import Time  # noqa: E402
from sensor_msgs.msg import LaserScan  # noqa: E402
from tf2_ros import Buffer, TransformListener  # noqa: E402

rclpy.init()
node = rclpy.create_node('cek_kesehatan')
buf = Buffer()
TransformListener(buf, node)
cnt = {'scan': 0, 'odom': 0}
last = {}
latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE)


def on_scan(m):
    cnt['scan'] += 1
    last['scan'] = m


node.create_subscription(LaserScan, '/scan', on_scan, qos_profile_sensor_data)
node.create_subscription(LaserScan, '/scan_filtered', lambda m: last.__setitem__('filtered', m), qos_profile_sensor_data)
node.create_subscription(Odometry, '/odom', lambda m: cnt.__setitem__('odom', cnt['odom'] + 1), qos_profile_sensor_data)
node.create_subscription(OccupancyGrid, '/global_costmap/costmap', lambda m: last.__setitem__('cost', m), latched)
nav = ActionClient(node, NavigateToPose, '/navigate_to_pose')
gng = ActionClient(node, ComputePathToPose, '/compute_path_to_pose_gng')
t0 = time.time()
while time.time() - t0 < 3.0:
    rclpy.spin_once(node, timeout_sec=0.05)
hz = cnt['scan'] / 3.0
add('OK' if hz >= 7 else ('WARN' if hz >= 3 else 'FAIL'), 'LiDAR /scan', f'{hz:.1f} Hz')
add('OK' if cnt['odom'] >= 20 else 'FAIL', 'odometri /odom', f'{cnt["odom"] / 3.0:.0f} Hz')
add('OK' if nav.wait_for_server(timeout_sec=3) else 'FAIL', 'Nav2 /navigate_to_pose')
_conf = Path.home() / 'robot.conf'
_want = next((l.split('=', 1)[1].strip() for l in (_conf.read_text().splitlines() if _conf.exists() else []) if l.startswith('ROBOT_PLANNER=')), 'gng')
if _want == 'nav2':
    add('OK', 'planner global', 'nav2 (planner bawaan Nav2, sesuai pilihan)')
else:   # gng/gngklasik = aksi _gng; voronoi/prm = aksi sendiri
    _act = {'voronoi': '/compute_path_to_pose_voronoi', 'prm': '/compute_path_to_pose_prm'}.get(_want, '/compute_path_to_pose_gng')
    gng = ActionClient(node, ComputePathToPose, _act)
    add('OK' if gng.wait_for_server(timeout_sec=3) else 'WARN', f'planner global ({_want})', 'siap' if gng.server_is_ready() else 'tidak ada (cadangan Nav2 dipakai)')

pose = None
try:
    if buf.can_transform('map', 'base_footprint', Time()):
        t = buf.lookup_transform('map', 'base_footprint', Time()).transform
        q = t.rotation
        pose = (t.translation.x, t.translation.y, math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z)))
except Exception:
    pass
map_yaml = Path.home() / 'explore_ws/src/guide_robot_nav/maps' / f"{conf.get('ROBOT_MAP', '')}.yaml"
if pose is None:
    add('FAIL', 'lokalisasi', 'frame map tidak ada: robot belum tahu posisinya (RViz 2D Pose Estimate atau lokalisasi.sh)')
else:
    detail = f'({pose[0]:.2f}, {pose[1]:.2f}, {math.degrees(pose[2]):.0f} derajat)'
    try:
        import nav_localize as nl
        s = last['scan']
        t = buf.lookup_transform('base_footprint', s.header.frame_id, Time()).transform
        q = t.rotation
        ly = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
        pts = nl.scan_points(s.ranges, s.angle_min, s.angle_increment, (t.translation.x, t.translation.y, ly), n=240)
        nm = nl.load_nav_map(str(map_yaml))
        sc = float(nl._score_many(nm, pts, np.array([pose[0]]), np.array([pose[1]]), pose[2])[0])
        lvl = 'OK' if sc >= 0.75 else ('WARN' if sc >= 0.6 else 'FAIL')
        add(lvl, 'lokalisasi', f'{detail}; kecocokan scan-peta {sc:.2f}' + ('' if lvl == 'OK' else ' (rendah: periksa posisi di RViz)'))
    except Exception as exc:
        add('WARN', 'lokalisasi', f'{detail}; kecocokan tidak bisa dihitung ({exc})')

# costmap di bawah robot + zona STOP
cm = last.get('cost')
if cm is not None and pose is not None:
    i = cm.info
    c, r = int((pose[0] - i.origin.position.x) / i.resolution), int((pose[1] - i.origin.position.y) / i.resolution)
    v = cm.data[r * i.width + c] if 0 <= c < i.width and 0 <= r < i.height else -1
    add('OK' if 0 <= v < 90 else 'FAIL', 'costmap di bawah robot', f'nilai {v} ' + ('(terjepit di zona inflasi: geser robot)' if v >= 90 else ''))
fs = last.get('filtered')
if fs is not None:
    try:
        t = buf.lookup_transform('base_footprint', fs.header.frame_id, Time()).transform
        q = t.rotation
        ly = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
        r = np.array(fs.ranges)
        a = fs.angle_min + np.arange(len(r)) * fs.angle_increment
        ok = np.isfinite(r) & (r > 0.05)
        px, py = t.translation.x + r[ok] * np.cos(a[ok] + ly), t.translation.y + r[ok] * np.sin(a[ok] + ly)
        n_stop = int(((px >= 0.15) & (px <= 0.30) & (abs(py) <= 0.235)).sum())
        add('OK' if n_stop < 3 else 'FAIL', 'zona STOP collision_monitor', f'{n_stop} titik ' + ('' if n_stop < 3 else '(robot DIKUNCI: ada benda dalam 30 cm di depan)'))
    except Exception:
        pass
stop = sh('ros2 param get /collision_monitor PolygonStop.points 2>/dev/null')
add('OK' if stop else 'WARN', 'parameter zona STOP', re.sub(r'\s+', ' ', stop.replace('Double values are:', '').strip())[:70] or 'tidak terbaca')

# ---------------------------------------------------------------- aplikasi UI
try:
    page = urllib.request.urlopen('http://127.0.0.1:8765/', timeout=5).read().decode()
    tok = re.search(r'X-Robot-Token.:"([^"]+)"', page).group(1)
    req = urllib.request.Request('http://127.0.0.1:8765/api/health', headers={'X-Robot-Token': tok})
    health = json.load(urllib.request.urlopen(req, timeout=5))
    nvh = health.get('navigation', {})
    add('OK', 'aplikasi UI', 'berjalan di 127.0.0.1:8765')
    ok = nvh.get('ready')
    add('OK' if ok else 'FAIL', 'jembatan navigasi', f"mode {nvh.get('mode')}; bridge={nvh.get('bridge')} nav2={nvh.get('nav2')} terlokalisasi={nvh.get('localized')}")
    pr = health.get('presence') or {}
    if not pr.get('enabled'):
        add('WARN', 'kehadiran (kamera)', 'tidak aktif (PRESENCE_ENABLE=1 belum diset); robot tetap berfungsi tanpa sapaan otomatis')
    elif pr.get('available'):
        add('OK', 'kehadiran (kamera)', f"tersambung dari {pr.get('source')}; {pr.get('fps')} fps; kamera_ok={pr.get('camera_ok')}; status {pr.get('state')}")
    else:
        add('WARN', 'kehadiran (kamera)', 'layanan kamera di laptop tidak terhubung; robot tetap berfungsi tanpa sapaan otomatis (jalankan: robot kamera nyala)')
except Exception as exc:
    add('FAIL', 'aplikasi UI', f'tidak merespons ({exc})')
# ---------------------------------------------------------------- kamera Brio & USB
if (Path.home() / '.config/systemd/user/robot-kamera.service').exists():
    try:
        cam = json.load(urllib.request.urlopen('http://127.0.0.1:8767/health', timeout=3))
        lvl = 'OK' if cam.get('camera_ok') and not cam.get('gave_up') else 'WARN'
        add(lvl, 'pengalir video Brio', f"camera_ok={cam.get('camera_ok')} {cam.get('fps')} fps klien={cam.get('clients')} jpeg_mentah={cam.get('raw_jpeg')} menyerah={cam.get('gave_up')}")
    except Exception:
        add('WARN', 'pengalir video Brio', 'tidak berjalan (robot kamera nyala); sapaan otomatis tidak aktif')
usb_dead = sh("journalctl -k -b --no-pager 2>/dev/null | grep -ciE 'HC died|xHCI host not responding'") or '0'
add('OK' if usb_dead == '0' else 'FAIL', 'controller USB sejak boot', 'normal' if usb_dead == '0' else f'PERNAH MATI ({usb_dead} catatan): Arduino/lidar bisa putus; reboot Jetson')
usb_names = sh('lsusb 2>/dev/null')
add('OK' if 'BRIO' in usb_names else 'WARN', 'USB Brio', 'terdeteksi' if 'BRIO' in usb_names else 'tidak terdeteksi (cek kabel/port)')

kiosk = sh(f'cd {BASE} && bash kiosk_robot.sh status 2>/dev/null')
add('OK' if 'firefox  : aktif' in kiosk and 'penjaga  : aktif' in kiosk else 'WARN', 'kiosk layar', kiosk.replace('\n', ' | ') or 'tidak terbaca')

# ---------------------------------------------------------------- suara & LLM
env = {}
envfile = BASE / 'config.jetson.env'
if envfile.exists():
    for l in envfile.read_text().splitlines():
        if '=' in l and not l.startswith('#'):
            k, v = l.split('=', 1)
            env[k] = v
sink = env.get('PULSE_SINK', '')
xdg = 'XDG_RUNTIME_DIR=/run/user/$(id -u)'
if sink:
    vol = sh(f'{xdg} pactl get-sink-volume {sink} | head -1')
    mute = sh(f'{xdg} pactl get-sink-mute {sink}')
    m = re.search(r'(\d+)%', vol)
    pct = int(m.group(1)) if m else -1
    add('OK' if pct >= 60 and 'no' in mute else 'WARN', 'speaker', f'{sink.split(".")[-1]}; volume {pct}%; {mute}')
prefer = env.get('MIC_PREFER', 'brio').lower()
mic_src = sh(f'{xdg} pactl list short sources | grep -v monitor | grep usb | grep -i "{prefer}" | head -1') or \
    sh(f'{xdg} pactl list short sources | grep -v monitor | grep usb | head -1')
has_mic = bool(mic_src.strip())
add('OK' if has_mic else 'WARN', 'mikrofon USB', ('terdeteksi: ' + mic_src.split()[1].replace('alsa_input.', '')[:48]) if has_mic
    else 'tidak terdeteksi (suara pengguna tidak bisa diterima, tombol layar tetap bisa). Colok mikrofon USB lalu jalankan: robot ulang')
dn = sh(f'{xdg} pactl list short sources | grep -c robot_mic')
if env.get('MIC_DENOISE', '1') == '1' and has_mic:
    add('OK' if dn.strip() not in ('', '0') else 'WARN', 'peredam derau mikrofon',
        'WebRTC aktif (robot_mic)' if dn.strip() not in ('', '0') else 'belum dimuat (dimuat otomatis saat aplikasi menyala / saat Berbicara pertama)')
# suara di laptop (Whisper GPU + Supertonic): opsional; tidak terjangkau = robot memakai suara lokal (jawaban lebih lambat)
vurl = os.environ.get('VOICE_REMOTE_URL', '').strip()
if not vurl:
    try:
        vurl = (Path(os.path.expanduser('~/.cache/robot_voice_url'))).read_text().strip()
    except OSError:
        vurl = ''
if env.get('VOICE_REMOTE', '1') == '0':
    add('OK', 'suara di laptop', 'dimatikan di konfigurasi (VOICE_REMOTE=0); memakai suara lokal')
elif not vurl:
    add('WARN', 'suara di laptop', 'belum diatur: robot memakai suara lokal (lebih lambat saat Nav2 aktif). Dari laptop: robot suara nyala')
else:
    try:
        vd = json.load(urllib.request.urlopen(vurl.rstrip('/') + '/health', timeout=3))
        ready = bool(vd.get('stt')) and bool(vd.get('tts'))
        add('OK' if ready else 'WARN', 'suara di laptop', f"{vurl}: STT {vd.get('stt') or 'memuat...'}, TTS {vd.get('tts_device') or ('memuat...' if not vd.get('tts') else 'siap')}")
    except Exception as exc:
        add('WARN', 'suara di laptop', f'{vurl} tidak terjangkau ({type(exc).__name__}): robot memakai suara lokal. Dari laptop: robot suara nyala')
cache_n = len(list((BASE / 'audio' / 'tts_cache').glob('*.wav'))) if (BASE / 'audio' / 'tts_cache').exists() else 0
add('OK' if cache_n >= 100 else 'WARN', 'cache suara', f'{cache_n} berkas')
try:
    tags = json.load(urllib.request.urlopen('http://127.0.0.1:11434/api/tags', timeout=4))
    names = [m['name'] for m in tags.get('models', [])]
    add('OK' if any(n.startswith(env.get('OLLAMA_MODEL', 'qwen2.5')) for n in names) else 'WARN', 'LLM Ollama', ', '.join(names) or 'tanpa model')
except Exception as exc:
    add('WARN', 'LLM Ollama', f'tidak aktif ({exc}); jawaban obrolan memakai kalimat cadangan')

# ---------------------------------------------------------------- konfigurasi
try:
    wp = json.loads((BASE / 'config' / 'waypoints_real.json').read_text())
    same = wp.get('peta') == conf.get('ROBOT_MAP')
    add('OK' if same else 'FAIL', 'peta titik vs peta Nav2', f"titik untuk '{wp.get('peta')}', Nav2 memakai '{conf.get('ROBOT_MAP')}'")
    ready = [n for n, w in (wp.get('dosen') or {}).items() if all(isinstance(w.get(k), (int, float)) for k in ('x', 'y', 'yaw'))]
    add('OK' if ready else 'WARN', 'tujuan siap', ', '.join(ready + ['Lobi'] if (wp.get('waypoints') or {}).get('wp_lobi', {}).get('x') is not None else ready) or 'belum ada')
except Exception as exc:
    add('FAIL', 'waypoints_real.json', str(exc))

n_fail, n_warn = results.count('FAIL'), results.count('WARN')
print(f'\nRINGKASAN: {results.count("OK")} OK, {n_warn} WARN, {n_fail} FAIL', flush=True)
print('SIAP DIPAKAI.' if n_fail == 0 else 'BELUM SIAP: perbaiki item FAIL di atas.', flush=True)
rclpy.shutdown()
sys.exit(1 if n_fail else 0)
