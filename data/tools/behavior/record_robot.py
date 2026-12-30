#!/usr/bin/env python3
"""Di Jetson 1: catat gerak robot, orang (LiDAR), status perjalanan/kamera, dan baris log aplikasi sampai berkas <folder>/stop ada.
  source ~/robot_env.sh; python3 record_robot.py <folder>"""
import csv, json, math, re, sys, threading, time
from pathlib import Path
import rclpy
from nav_msgs.msg import Odometry, OccupancyGrid
from sensor_msgs.msg import LaserScan
from rclpy.qos import QoSProfile, DurabilityPolicy, qos_profile_sensor_data
import numpy as np
from people_msgs.msg import People
sys.path.insert(0, str(Path(__file__).resolve().parent))
import record as r

PENTING = re.compile(r'\[PRESENCE\]|TERHALANG|TERTAHAN|NAVIGASI|PULANG|JALAN TERTUTUP|UCAPAN TOMBOL|CADANGAN PLANNER|Pemeriksaan tujuan ditolak|COSTMAP MUNGKIN')
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True); (out / 'stop').unlink(missing_ok=True)
data = dict(odom=None, people=[], nav={}, presence={}, peta=None, scan=None, simpan=0)
rclpy.init(); n = rclpy.create_node('rekam_perilaku')
n.create_subscription(Odometry, '/odom', lambda m: data.update(odom=m), 20)
n.create_subscription(People, '/people', lambda m: data.update(people=(time.time(), m.people)), 10)
n.create_subscription(OccupancyGrid, '/global_costmap/costmap', lambda m: data.update(peta=m), QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
n.create_subscription(LaserScan, '/scan', lambda m: data.update(scan=m), qos_profile_sensor_data)


def simpan_costmap():  # bukti saat rute ditolak: costmap, LiDAR, posisi peta; paling sering tiap 3 detik
    m, s = data['peta'], data['scan']
    if m is None or time.time() - data['simpan'] < 3:
        return
    data['simpan'] = time.time(); i = m.info; p = data['nav'].get('pose') or {}
    np.savez_compressed(out / f'costmap_{int(data["simpan"])}.npz', glob=np.array(m.data, np.int8).reshape(i.height, i.width), glob_i=[i.origin.position.x, i.origin.position.y, i.resolution],
                        pose=[p.get('x', np.nan), p.get('y', np.nan), p.get('yaw', np.nan)], scan=[] if s is None else s.ranges, scan_i=[] if s is None else [s.angle_min, s.angle_increment])


def status():
    while not (out / 'stop').exists():
        try:
            data['nav'] = r.api('/api/navigation'); data['presence'] = r.api('/api/health').get('presence') or {}
        except Exception as exc:
            print('status:', exc, flush=True)
        time.sleep(0.4)


def log():
    p = r.log_path()
    with open(p, errors='replace') as f, open(out / 'peristiwa.csv', 'w', newline='') as g:
        f.seek(0, 2); w = csv.writer(g); w.writerow(['t', 'teks'])
        while not (out / 'stop').exists():
            line = f.readline()
            if not line:
                time.sleep(0.1)
            elif PENTING.search(line) and 'UI Event' not in line:
                w.writerow([round(time.time(), 2), line.strip()]); g.flush()
                if re.search(r'ditolak|JALAN TERTUTUP', line):
                    simpan_costmap()


for fn in (status, log):
    threading.Thread(target=fn, daemon=True).start()
with open(out / 'robot.csv', 'w', newline='') as f:
    w = csv.writer(f); w.writerow(['t', 'x', 'y', 'v', 'orang_terdekat_m', 'orang_depan_m', 'status_nav', 'ditahan', 'pulang', 'status_kamera'])
    nxt = 0
    while not (out / 'stop').exists():
        rclpy.spin_once(n, timeout_sec=0.05)
        if time.time() < nxt or data['odom'] is None:
            continue
        nxt = time.time() + 0.2
        o = data['odom']; p = o.pose.pose.position; q = o.pose.pose.orientation; yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
        semua, depan = [], []
        if data['people'] and time.time() - data['people'][0] < 0.6:
            for h in data['people'][1]:
                dx, dy = h.position.x - p.x, h.position.y - p.y; d = math.hypot(dx, dy); semua.append(d)
                if abs(math.atan2(math.sin(math.atan2(dy, dx) - yaw), math.cos(math.atan2(dy, dx) - yaw))) <= math.radians(50):
                    depan.append(d)
        nv = data['nav']
        w.writerow([round(time.time(), 2), round(p.x, 3), round(p.y, 3), round(o.twist.twist.linear.x, 3), round(min(semua), 2) if semua else '', round(min(depan), 2) if depan else '',
                    nv.get('status', ''), int(bool(nv.get('hold'))), int(bool(nv.get('return'))), data['presence'].get('state', '')]); f.flush()
print('selesai', flush=True)
