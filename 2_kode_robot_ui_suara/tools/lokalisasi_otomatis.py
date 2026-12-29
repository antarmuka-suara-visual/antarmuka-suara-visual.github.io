#!/usr/bin/python3
"""Lokalisasi otomatis: cocokkan scan LiDAR sekarang ke peta Nav2 (memakai nav_localize.py dari LTC Mapping GUI).

Pakai (lewat lokalisasi.sh):
  lokalisasi.sh cek        # taksir posisi robot, simpan gambar config/lokalisasi_terakhir.png; TIDAK mengirim apa pun
  lokalisasi.sh terapkan   # sama, lalu kirim hasil ke AMCL (/initialpose) HANYA bila taksiran jelas (ok)
  lokalisasi.sh terapkan --x 1.0 --y 2.0 --yaw 0   # kirim pose manual
Robot tidak digerakkan.
"""
import argparse
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / 'tools'))
import nav_localize as nl  # noqa: E402  (salinan dari ltc_mapping_gui/gui/nav_localize.py)


def ros_inputs(timeout=10.0):
    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from rclpy.time import Time
    from sensor_msgs.msg import LaserScan
    from tf2_ros import Buffer, TransformListener
    rclpy.init()
    node = rclpy.create_node('lokalisasi_otomatis')
    buf = Buffer(); TransformListener(buf, node)
    got = {}
    node.create_subscription(LaserScan, '/scan', lambda m: got.setdefault('scan', m), qos_profile_sensor_data)
    end = time.time() + timeout
    laser = None
    while time.time() < end and (('scan' not in got) or laser is None):
        rclpy.spin_once(node, timeout_sec=0.1)
        if 'scan' in got and laser is None:
            frame = got['scan'].header.frame_id
            if buf.can_transform('base_footprint', frame, Time()):
                t = buf.lookup_transform('base_footprint', frame, Time()).transform
                q = t.rotation
                laser = (t.translation.x, t.translation.y,
                         math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z)))
    node.destroy_node(); rclpy.shutdown()
    if 'scan' not in got:
        sys.exit('GAGAL: tidak ada /scan (LiDAR mati?).')
    if laser is None:
        sys.exit('GAGAL: TF base_footprint -> LiDAR tidak ada (robot-hardware mati?).')
    return got['scan'], laser


def publish_initialpose(x, y, yaw):
    import rclpy
    from geometry_msgs.msg import PoseWithCovarianceStamped
    rclpy.init()
    node = rclpy.create_node('lokalisasi_initialpose')
    pub = node.create_publisher(PoseWithCovarianceStamped, '/initialpose', 10)
    msg = PoseWithCovarianceStamped()
    msg.header.frame_id = 'map'
    msg.pose.pose.position.x, msg.pose.pose.position.y = float(x), float(y)
    msg.pose.pose.orientation.z, msg.pose.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
    cov = [0.0] * 36
    cov[0] = cov[7] = 0.05 ** 2; cov[35] = math.radians(5) ** 2
    msg.pose.covariance = cov
    end = time.time() + 3
    while time.time() < end and pub.get_subscription_count() == 0:
        rclpy.spin_once(node, timeout_sec=0.1)
    for _ in range(3):  # beberapa kali agar pasti diterima AMCL
        msg.header.stamp = node.get_clock().now().to_msg()
        pub.publish(msg); rclpy.spin_once(node, timeout_sec=0.2)
    n = pub.get_subscription_count()
    node.destroy_node(); rclpy.shutdown()
    return n


def render(nm, pts, fix, out_png):
    """Gambar peta (abu-abu) + titik scan pada pose taksiran (merah) + robot (biru)."""
    h, w = nm.occ.shape
    img = np.full((h, w, 3), 205, np.uint8)
    img[nm.free] = (255, 255, 255); img[nm.occ] = (0, 0, 0)
    c, s = math.cos(fix.yaw), math.sin(fix.yaw)
    for px, py in pts:
        mx, my = fix.x + c * px - s * py, fix.y + s * px + c * py
        col, row = int((mx - nm.ox) / nm.res), int((my - nm.oy) / nm.res)
        if 0 <= row < h and 0 <= col < w:
            img[max(row - 1, 0):row + 2, max(col - 1, 0):col + 2] = (230, 0, 0)
    col, row = int((fix.x - nm.ox) / nm.res), int((fix.y - nm.oy) / nm.res)
    for k in range(0, 10):  # arah hadap
        cc, rr = int(col + k * math.cos(fix.yaw)), int(row + k * math.sin(fix.yaw))
        if 0 <= rr < h and 0 <= cc < w:
            img[rr, cc] = (0, 90, 255)
    img[max(row - 2, 0):row + 3, max(col - 2, 0):col + 3] = (0, 90, 255)
    img = img[::-1]  # baris 0 = y terbesar (atas)
    ppm = out_png.with_suffix('.ppm')
    ppm.write_bytes(b'P6\n%d %d\n255\n' % (w, h) + img.tobytes())
    subprocess.run(['ffmpeg', '-loglevel', 'error', '-y', '-i', str(ppm), '-vf', 'scale=iw*3:ih*3:flags=neighbor', str(out_png)], check=True)
    ppm.unlink()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('aksi', choices=('cek', 'terapkan'))
    ap.add_argument('--peta', default=os.environ.get('NAV_MAP_YAML'))
    ap.add_argument('--x', type=float); ap.add_argument('--y', type=float); ap.add_argument('--yaw', type=float)
    ap.add_argument('--dekat', type=float, nargs=3, metavar=('X', 'Y', 'YAW'),
                    help='robot berdiri di sekitar titik ini: haluskan lokal (±0,8 m, ±25 derajat) dengan scan lalu kirim ke AMCL')
    ap.add_argument('--terbaik', action='store_true', help='kirim kandidat skor tertinggi walau ambigu (skor >= --min-skor)')
    ap.add_argument('--min-skor', type=float, default=0.90)
    a = ap.parse_args()
    if a.aksi == 'terapkan' and a.x is not None and a.y is not None:
        n = publish_initialpose(a.x, a.y, a.yaw or 0.0)
        return print(f'Pose manual dikirim ke AMCL: x={a.x:.2f} y={a.y:.2f} yaw={a.yaw or 0.0:.2f} (pelanggan {n}).')
    nm = nl.load_nav_map(a.peta)
    scan, laser = ros_inputs()
    pts = nl.scan_points(scan.ranges, scan.angle_min, scan.angle_increment, laser)
    if a.dekat:
        px, py, pyaw = a.dekat
        r = nl._refine(nm, pts, px, py, pyaw, span=0.8, dspan_deg=25.0)
        pc = nl.Candidate(r[1], r[2], r[3], r[0], nl.ray_penalty(nm, pts, r[1], r[2], r[3]))
        off = math.hypot(pc.x - px, pc.y - py); doff = math.degrees(abs((pc.yaw - pyaw + math.pi) % (2 * math.pi) - math.pi))
        print(f'Haluskan lokal dari titik ({px:.2f}, {py:.2f}, {math.degrees(pyaw):.0f} derajat): skor scan {pc.score:.3f}, selisih {off:.2f} m / {doff:.0f} derajat')
        if pc.score >= 0.80:   # jendela pencarian sempit: skor setinggi ini berarti scan benar-benar cocok di sana
            n = publish_initialpose(pc.x, pc.y, pc.yaw)
            return print(f'Pose dikirim ke AMCL: x={pc.x:.2f} y={pc.y:.2f} yaw={pc.yaw:.2f} (hasil haluskan, pelanggan {n}).')
        n = publish_initialpose(px, py, pyaw)
        return print(f'PERINGATAN: scan kurang cocok di sekitar titik (skor {pc.score:.3f} < 0.80); memakai koordinat titik apa adanya (pelanggan {n}). Pastikan robot memang berdiri di titik itu.')
    t = time.time(); fix = nl.localize(nm, pts); dt = time.time() - t
    out = BASE / 'config' / 'lokalisasi_terakhir.png'
    render(nm, pts, fix, out)
    hasil = {'x': round(fix.x, 3), 'y': round(fix.y, 3), 'yaw': round(fix.yaw, 3), 'ok': fix.ok, 'skor': round(fix.score, 3),
             'kandidat_lain': round(fix.runner_up, 3), 'catatan': fix.note, 'peta': nm.name, 'detik': round(dt, 2),
             'alternatif': [{'x': round(c.x, 2), 'y': round(c.y, 2), 'yaw': round(c.yaw, 2), 'skor': round(c.combined, 3)} for c in (fix.alts or [])]}
    (BASE / 'config' / 'lokalisasi_terakhir.json').write_text(json.dumps(hasil, indent=2, ensure_ascii=False))
    print(json.dumps(hasil, indent=2, ensure_ascii=False)); print(f'Gambar: {out}')
    if a.aksi == 'terapkan':
        if not fix.ok and a.terbaik and fix.score >= a.min_skor:
            print(f'PERINGATAN: taksiran ambigu ({fix.note}); tetap memakai kandidat skor tertinggi {fix.score:.3f} sesuai --terbaik.')
        elif not fix.ok:
            sys.exit('TIDAK dikirim: taksiran tidak pasti' + (f' (skor {fix.score:.3f} < {a.min_skor})' if a.terbaik else '') + '. Periksa gambar, lalu kirim pose manual (--x --y --yaw) atau set di RViz.')
        n = publish_initialpose(fix.x, fix.y, fix.yaw)
        print(f'Pose dikirim ke AMCL (pelanggan {n}).')


if __name__ == '__main__':
    main()
