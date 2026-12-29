#!/usr/bin/python3
"""Lokalisasi multi-sudut: robot berputar di tempat (Nav2 spin) dan scan dari tiap sudut dicocokkan SEKALIGUS ke peta.

Dipakai saat satu scan ambigu (lorong, dinding lurus). Robot hanya berputar +90 derajat lalu -90 derajat; tidak maju/mundur.
Pengaman: berhenti bila robot bergeser > 15 cm atau berputar > 18 dtk. Pose dikirim ke AMCL hanya dengan --terapkan DAN hasil jelas.
"""
import json
import math
import os
import sys
import time
from pathlib import Path

import numpy as np

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / 'tools'))
import nav_localize as nl  # noqa: E402
import rclpy  # noqa: E402
from geometry_msgs.msg import PoseWithCovarianceStamped  # noqa: E402
from nav2_msgs.action import Spin  # noqa: E402
from nav_msgs.msg import Odometry  # noqa: E402
from rclpy.action import ActionClient  # noqa: E402
from rclpy.duration import Duration  # noqa: E402
from rclpy.qos import qos_profile_sensor_data  # noqa: E402
from rclpy.time import Time  # noqa: E402
from sensor_msgs.msg import LaserScan  # noqa: E402
from tf2_ros import Buffer, TransformListener  # noqa: E402

MAX_MOVE = 0.15      # m
SPIN_LIMIT = 18.0    # s
APPLY = '--terapkan' in sys.argv
wrap = lambda a: (a + math.pi) % (2 * math.pi) - math.pi


def yaw_of(q):
    return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))


rclpy.init()
node = rclpy.create_node('lokalisasi_putar')
buf = Buffer()
TransformListener(buf, node)
state = {'scan': None, 'odom': None}
node.create_subscription(LaserScan, '/scan', lambda m: state.__setitem__('scan', m), qos_profile_sensor_data)
node.create_subscription(Odometry, '/odom', lambda m: state.__setitem__('odom', m.pose.pose.position), qos_profile_sensor_data)
client = ActionClient(node, Spin, '/spin')
pub = node.create_publisher(PoseWithCovarianceStamped, '/initialpose', 10)


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        rclpy.spin_once(node, timeout_sec=0.05)


def odom_yaw():
    pump(0.2)
    return yaw_of(buf.lookup_transform('odom', 'base_footprint', Time()).transform.rotation)


def view(label):
    """Satu pandangan: scan segar + yaw odometri saat itu."""
    state['scan'] = None
    end = time.time() + 5
    while state['scan'] is None and time.time() < end:
        rclpy.spin_once(node, timeout_sec=0.05)
    s = state['scan']
    if s is None:
        sys.exit('GAGAL: tidak ada /scan.')
    t = buf.lookup_transform('base_footprint', s.header.frame_id, Time()).transform
    pts = nl.scan_points(s.ranges, s.angle_min, s.angle_increment, (t.translation.x, t.translation.y, yaw_of(t.rotation)), n=240)
    yaw = odom_yaw()
    print(f'[{label}] scan {len(pts)} titik, yaw odometri {math.degrees(yaw):7.1f} derajat', flush=True)
    return {'pts': pts, 'yaw': yaw}


def spin(delta):
    if not client.wait_for_server(timeout_sec=5):
        sys.exit('GAGAL: server /spin Nav2 tidak ada.')
    goal = Spin.Goal()
    goal.target_yaw = float(delta)
    goal.time_allowance = Duration(seconds=SPIN_LIMIT).to_msg()
    fut = client.send_goal_async(goal)
    end = time.time() + 5
    while not fut.done() and time.time() < end:
        rclpy.spin_once(node, timeout_sec=0.05)
    handle = fut.result() if fut.done() else None
    if handle is None or not handle.accepted:
        sys.exit('GAGAL: perintah putar ditolak Nav2.')
    p0 = state['odom']
    res = handle.get_result_async()
    start = time.time()
    while not res.done():
        rclpy.spin_once(node, timeout_sec=0.05)
        p = state['odom']
        if p0 is not None and p is not None and math.hypot(p.x - p0.x, p.y - p0.y) > MAX_MOVE:
            handle.cancel_goal_async()
            pump(1.0)
            sys.exit(f'DIBATALKAN: robot bergeser {math.hypot(p.x - p0.x, p.y - p0.y):.2f} m saat berputar.')
        if time.time() - start > SPIN_LIMIT:
            handle.cancel_goal_async()
            pump(1.0)
            sys.exit('DIBATALKAN: putaran melewati batas waktu.')
    status = res.result().status
    print(f'  putar {math.degrees(delta):+.0f} derajat selesai (status {status}) dalam {time.time() - start:.1f} dtk', flush=True)
    pump(1.0)  # robot diam sebelum scan berikutnya
    return status


pump(1.0)
nm = nl.load_nav_map(os.environ['NAV_MAP_YAML'])
views = [view('awal')]
if spin(math.radians(90)) != 4:
    sys.exit('Putaran kiri tidak sukses (mungkin ada halangan); berhenti.')
views.append(view('kiri 90'))
spin(math.radians(-90))
views.append(view('kembali'))
for v in views:
    v['d'] = wrap(v['yaw'] - views[0]['yaw'])
use = views[:2]  # awal + kiri 90 (pandangan 'kembali' = arah awal, dipakai hanya untuk pose akhir)


def combined(x, y, yaw, ray=False):
    sc = float(np.mean([nl._score_many(nm, v['pts'], np.array([x]), np.array([y]), yaw + v['d'])[0] for v in use]))
    if not ray:
        return sc
    r = float(np.mean([nl.ray_penalty(nm, v['pts'], x, y, yaw + v['d']) for v in use]))
    return sc - nl.RAY_WEIGHT * r


fy, fx = np.nonzero(nm.free[::2, ::2])
fy, fx = fy * 2, fx * 2
xs, ys = nm.ox + (fx + 0.5) * nm.res, nm.oy + (fy + 0.5) * nm.res
cands = []
t0 = time.time()
for yaw in np.arange(-math.pi, math.pi, math.radians(5)):
    sc = np.mean([nl._score_many(nm, v['pts'], xs, ys, float(yaw) + v['d']) for v in use], axis=0)
    for i in np.argsort(sc)[-6:]:
        cands.append((float(sc[i]), float(xs[i]), float(ys[i]), float(yaw)))
cands.sort(reverse=True)
picked = []
for c in cands:
    if all(math.hypot(c[1] - p[1], c[2] - p[2]) > 0.4 or abs(wrap(c[3] - p[3])) > math.radians(25) for p in picked):
        picked.append(c)
    if len(picked) >= 12:
        break
refined = []
for sc0, x0, y0, yaw0 in picked:
    best = (-9, x0, y0, yaw0)
    for dx in np.arange(-0.15, 0.151, 0.05):
        for dy in np.arange(-0.15, 0.151, 0.05):
            for dyw in np.arange(-6, 6.1, 2):
                s = combined(x0 + dx, y0 + dy, yaw0 + math.radians(dyw))
                if s > best[0]:
                    best = (s, x0 + dx, y0 + dy, yaw0 + math.radians(dyw))
    refined.append((combined(best[1], best[2], best[3], ray=True), best[0], best[1], best[2], best[3]))
refined.sort(reverse=True)
print(f'pencarian gabungan 2 sudut: {time.time() - t0:.1f} dtk', flush=True)
far = lambda a, b: math.hypot(a[2] - b[2], a[3] - b[3]) > 0.6 or abs(wrap(a[4] - b[4])) > math.radians(25)
best = refined[0]
runner = max((c[0] for c in refined[1:] if far(c, best)), default=0.0)
ok = best[1] >= 0.60 and (best[0] - runner) >= 0.05
print('kandidat gabungan (skor gabungan | skor scan | x | y | yaw):')
shown = []
for c in refined:
    if all(far(c, s) for s in shown):
        shown.append(c)
        print(f'  {c[0]:.3f} | {c[1]:.3f} | {c[2]:6.2f} | {c[3]:6.2f} | {math.degrees(c[4]):7.1f}')
    if len(shown) >= 4:
        break
final_yaw = wrap(best[4] + (views[2]['yaw'] - views[0]['yaw']))  # arah robot SEKARANG di kerangka peta
result = {'ok': ok, 'x': round(best[2], 3), 'y': round(best[3], 3), 'yaw': round(final_yaw, 3), 'skor': round(best[1], 3),
          'gabungan': round(best[0], 3), 'kandidat_lain': round(runner, 3)}
print(json.dumps(result), flush=True)
(BASE / 'config' / 'multiview_terakhir.json').write_text(json.dumps(result, indent=2))
if not ok:
    sys.exit('TIDAK diterapkan: hasil belum jelas (skor < 0,60 atau selisih < 0,05).')
if not APPLY:
    sys.exit('Hasil jelas, tetapi tidak diterapkan (tanpa --terapkan).')
msg = PoseWithCovarianceStamped()
msg.header.frame_id = 'map'
msg.header.stamp = node.get_clock().now().to_msg()
msg.pose.pose.position.x, msg.pose.pose.position.y = result['x'], result['y']
msg.pose.pose.orientation.z, msg.pose.pose.orientation.w = math.sin(final_yaw / 2), math.cos(final_yaw / 2)
cov = [0.0] * 36
cov[0] = cov[7] = 0.05 ** 2
cov[35] = math.radians(5) ** 2
msg.pose.covariance = cov
end = time.time() + 3
while time.time() < end and pub.get_subscription_count() == 0:
    rclpy.spin_once(node, timeout_sec=0.1)
for _ in range(3):
    msg.header.stamp = node.get_clock().now().to_msg()
    pub.publish(msg)
    pump(0.3)
pump(3.0)
m = buf.lookup_transform('map', 'base_footprint', Time()).transform
chk = float(nl._score_many(nm, views[2]['pts'], np.array([m.translation.x]), np.array([m.translation.y]), yaw_of(m.rotation))[0])
print(f'AMCL sekarang ({m.translation.x:.2f},{m.translation.y:.2f},{yaw_of(m.rotation):.2f}); kecocokan scan terbaru {chk:.3f}')
