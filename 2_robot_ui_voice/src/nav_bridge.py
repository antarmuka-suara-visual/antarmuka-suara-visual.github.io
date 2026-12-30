#!/usr/bin/python3
"""Jembatan UI -> Nav2 (NavigateToPose). Dijalankan dengan Python SISTEM + environment ROS 2.

Protokol: satu objek JSON per baris.
  stdin : {"cmd":"check",...sama dengan goal} (periksa tanpa gerak) | {"cmd":"goal","id":..,"x":..,"y":..,"yaw":..,"label":..} | {"cmd":"cancel","id":..} | {"cmd":"cancel_all"}
  stdout: {"ev":"ready"} {"ev":"hb","nav2":bool,"tf":bool} {"ev":"accepted","id":..}
          {"ev":"rejected","id":..,"reason":..} {"ev":"feedback","id":..,"distance":..}
          {"ev":"result","id":..,"status":"succeeded|failed|canceled"}
Keselamatan: stdin tertutup (aplikasi UI mati) -> semua goal dibatalkan. Nav2 dan collision_monitor
yang sudah ada tidak diubah; jembatan hanya mengirim/membatalkan goal NavigateToPose.
"""
import json
import math
import os
import queue
import sys
import threading
import time
from pathlib import Path

import rclpy
from action_msgs.msg import GoalInfo, GoalStatus
from action_msgs.srv import CancelGoal
from nav2_msgs.srv import ClearCostmapExceptRegion, ClearEntireCostmap
from geometry_msgs.msg import PoseStamped, PoseWithCovarianceStamped
from nav_msgs.msg import OccupancyGrid, Odometry, Path as NavPath
from sensor_msgs.msg import LaserScan
from nav2_msgs.action import ComputePathToPose, NavigateToPose
from rclpy.action import ActionClient
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.time import Time
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy, qos_profile_sensor_data
from tf2_ros import Buffer, TransformListener

from nav_approach import Grid, approach_pose  # titik berhenti lapang di depan meja dosen
from nav_guard import GoalWatch, is_reset_pose, person_ahead  # permisi/terima kasih/macet; reset AMCL

try:
    from people_msgs.msg import People
except ImportError:  # tanpa detektor orang: fitur permisi nonaktif
    People = None
LAST_POSE_FILE = Path(os.environ.get('NAV_LAST_POSE', str(Path.home() / '.cache' / 'robot_pemandu' / 'pose_terakhir.json')))


def simplify_path(poses, step=0.15, limit=80):
    """Jalur Nav2 -> daftar titik [x, y] berjarak >= step, maksimal `limit` titik (untuk peta di layar)."""
    pts, last = [], None
    for ps in poses:
        p = (ps.pose.position.x, ps.pose.position.y)
        if last is None or math.hypot(p[0] - last[0], p[1] - last[1]) >= step:
            pts.append([round(p[0], 2), round(p[1], 2)])
            last = p
    end = poses[-1].pose.position
    if pts[-1] != [round(end.x, 2), round(end.y, 2)]:
        pts.append([round(end.x, 2), round(end.y, 2)])
    return pts if len(pts) <= limit else pts[::max(1, len(pts) // (limit - 1))] + [pts[-1]]


def _yaw(q):
    return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))


def map_frame_id(yaml_path):
    """'origin|resolution' peta: dua peta dengan kerangka sama (mis. salinan yang dibersihkan) berbagi pose terakhir."""
    try:
        txt = Path(yaml_path).read_text()
        get = lambda k: next(l.split(':', 1)[1].strip() for l in txt.splitlines() if l.strip().startswith(k + ':'))
        return f"{get('origin')}|{get('resolution')}"
    except Exception:
        return ''


def initial_pose_from_params(path):
    """(x, y) initial_pose AMCL di parameter Nav2 (dipakai mendeteksi AMCL yang baru dimulai ulang)."""
    try:
        lines = Path(path).read_text().splitlines()
        i = next(k for k, l in enumerate(lines) if l.strip() == 'initial_pose:')
        vals = {}
        for l in lines[i + 1:i + 6]:
            k, _, v = l.strip().partition(':')
            if k in ('x', 'y'):
                vals[k] = float(v.split('#')[0])
        return vals['x'], vals['y']
    except Exception:
        return None

RESET_MIN_SIGMA = 0.15   # m; di bawah ini posisi dianggap sudah dikunci walau sama dengan initial_pose (kini = posisi terakhir tersimpan)
ACTION = '/navigate_to_pose'
GLOBAL_FRAME = 'map'
BASE_FRAME = 'base_footprint'
_out_lock = threading.Lock()


def emit(**event):
    with _out_lock:
        sys.stdout.write(json.dumps(event, ensure_ascii=False) + '\n')
        sys.stdout.flush()


class Bridge(Node):
    def __init__(self):
        super().__init__('ui_nav_bridge')
        self.client = ActionClient(self, NavigateToPose, ACTION)
        # perencanaan jalur saja (tanpa gerak) untuk pemeriksaan sebelum robot berkata 'saya antar'
        self.plan_names = [n for n in os.environ.get('NAV_PLAN_ACTIONS', 'compute_path_to_pose_gng,compute_path_to_pose_voronoi,compute_path_to_pose_prm,compute_path_to_pose').split(',') if n]
        self.planners = [ActionClient(self, ComputePathToPose, n) for n in self.plan_names]
        self.cancel_all_client = self.create_client(CancelGoal, ACTION + '/_action/cancel_goal')
        self.clear_clients = [self.create_client(ClearEntireCostmap, n) for n in
                              ('/global_costmap/clear_entirely_global_costmap', '/local_costmap/clear_entirely_local_costmap')]
        self.tf_buffer = Buffer()
        self.tf_listener = TransformListener(self.tf_buffer, self)
        self.commands = queue.Queue()
        self.goal_id = None          # id UI untuk goal aktif/pending
        self.goal_handle = None
        self.cancel_pending = False  # batal diminta sebelum Nav2 menjawab
        self.cancel_all_flag = False  # batalkan semua goal begitu service Nav2 ditemukan
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE)
        self.costmap_msg = self.map_msg = None
        self.create_subscription(OccupancyGrid, '/global_costmap/costmap', lambda m: setattr(self, 'costmap_msg', m), latched)
        self.create_subscription(OccupancyGrid, '/map', lambda m: setattr(self, 'map_msg', m), latched)
        # pengamat perjalanan: orang menghalangi, kemajuan, kecepatan robot
        self.people_msg = None
        self.speed = 0.0
        self.distance = None
        self.watch = None
        self.goal_xy = None
        self.early_arrival = set()  # goal yang dihentikan karena sudah cukup dekat (= tiba)
        if People is not None:
            self.create_subscription(People, '/people', lambda m: setattr(self, 'people_msg', m), 10)
        self.create_subscription(Odometry, '/odom', lambda m: setattr(self, 'speed', m.twist.twist.linear.x), qos_profile_sensor_data)
        # pengaman lokalisasi: AMCL yang baru dimulai ulang memakai initial_pose konfigurasi (bukan posisi sebenarnya)
        self.loc_ok = True
        self.loc_note = ''
        self.relocalizing = False
        self.scan_msg = None
        self.initial_xy = initial_pose_from_params(os.environ.get('NAV_PARAMS', str(Path.home() / 'nav2_real_params_jetson.yaml')))
        self.create_subscription(LaserScan, '/scan', lambda m: setattr(self, 'scan_msg', m), qos_profile_sensor_data)
        self.create_subscription(PoseWithCovarianceStamped, '/amcl_pose', self.on_amcl_pose, latched)
        self.create_subscription(PoseWithCovarianceStamped, '/initialpose', self.on_initialpose, 10)
        self.initialpose_pub = self.create_publisher(PoseWithCovarianceStamped, '/initialpose', 10)
        # penyegaran costmap: tanda rintangan di luar jangkauan LiDAR (orang yang sudah lewat) tidak pernah terhapus oleh raytrace
        self.far_clear = self.create_client(ClearCostmapExceptRegion, '/global_costmap/clear_except_global_costmap')
        self.far_clear_m = float(os.environ.get('NAV_FAR_CLEAR_M', '5.0'))   # = jangkauan raytrace LiDAR (5.5 m) dikurangi sedikit
        period = float(os.environ.get('NAV_FAR_CLEAR_S', '6'))
        if period > 0:
            self.create_timer(period, self.clear_far)
        self.create_timer(0.05, self.drain)
        self.create_timer(1.0, self.heartbeat)
        self.create_timer(0.25, self.watch_goal)
        # data untuk peta di layar: pose robot + jalur global TERBARU. DBL-GNG menerbitkan /gng_plan; planner grid Nav2 (cadangan) /plan.
        # Tiap replanning (mis. robot menghindar) menghasilkan jalur baru, jadi garis di layar selalu mengikuti planner global.
        self.plan_msg = None
        self.plan_sent = None
        self.pose_sent = (None, 0.0)
        for topic in os.environ.get('NAV_PLAN_TOPICS', '/gng_plan,/voronoi_plan,/prm_plan,/plan').split(','):
            if topic:
                self.create_subscription(NavPath, topic, self.on_plan_msg, 5)
        self.create_timer(0.25, self.emit_view)
        self.create_timer(2.0, self.save_pose)
        threading.Thread(target=self.read_stdin, daemon=True).start()

    def read_stdin(self):
        for line in sys.stdin:
            line = line.strip()
            if line:
                try:
                    self.commands.put(json.loads(line))
                except ValueError:
                    emit(ev='error', reason='JSON tidak valid')
        self.commands.put({'cmd': 'eof'})

    def tf_ok(self):
        if not self.loc_ok:
            return False  # pose AMCL belum terverifikasi (baru dimulai ulang) -> navigasi ditahan
        try:
            return bool(self.tf_buffer.can_transform(GLOBAL_FRAME, BASE_FRAME, Time(), Duration(seconds=0.0)))
        except Exception:
            return False

    # ---- pengamat perjalanan -------------------------------------------------------------------
    def people_in_base(self):
        m = self.people_msg
        if m is None or not m.people:
            return []
        try:
            t = self.tf_buffer.lookup_transform(BASE_FRAME, m.header.frame_id or 'odom', Time())
        except Exception:
            return []
        tr, yaw = t.transform.translation, _yaw(t.transform.rotation)
        c, s = math.cos(yaw), math.sin(yaw)
        return [(tr.x + c * p.position.x - s * p.position.y, tr.y + s * p.position.x + c * p.position.y)
                for p in m.people if p.reliability >= 0.5]

    def clear_far(self):
        """Hapus tanda rintangan global di luar jendela sekitar robot; yang dekat tetap diperbarui LiDAR secara langsung."""
        if self.far_clear.service_is_ready():
            req = ClearCostmapExceptRegion.Request()
            req.reset_distance = self.far_clear_m
            self.far_clear.call_async(req)

    def watch_goal(self):
        if self.goal_id is None or self.goal_handle is None or self.watch is None:
            return
        goal_dist = None
        if self.goal_xy is not None:
            try:
                t = self.tf_buffer.lookup_transform(GLOBAL_FRAME, BASE_FRAME, Time()).transform.translation
                goal_dist = math.hypot(t.x - self.goal_xy[0], t.y - self.goal_xy[1])
            except Exception:
                pass
        for ev in self.watch.update(time.monotonic(), self.speed, person_ahead(self.people_in_base()), self.distance, goal_dist):
            if ev == 'arrived_near':  # cukup dekat & diam: selesaikan goal sebagai tiba (bukan terjebak oleh toleransi Nav2)
                self.get_logger().info(f'Goal {self.goal_id}: sudah {goal_dist:.2f} m dari tujuan dan berhenti -> dinyatakan tiba.')
                self.early_arrival.add(self.goal_id)
                self.goal_handle.cancel_goal_async()
                continue
            emit(ev=ev, id=self.goal_id)

    # ---- pengaman lokalisasi ---------------------------------------------------------------------
    def on_initialpose(self, msg):
        if not self.loc_ok:
            self.get_logger().info('Pose awal diberikan (RViz/lokalisasi.sh): navigasi diizinkan lagi.')
        self.loc_ok, self.loc_note = True, ''

    def on_amcl_pose(self, msg):
        p = msg.pose.pose.position
        sigma = math.sqrt(max(msg.pose.covariance[0], 0.0))   # reset AMCL sungguhan: sebaran besar (~0,5 m); pose yang sudah dikunci (lokalisasi/RViz tepat): ~0,05 m
        if self.loc_ok and sigma > RESET_MIN_SIGMA and is_reset_pose(p.x, p.y, self.initial_xy):
            self.loc_ok, self.loc_note = False, 'AMCL memakai pose awal konfigurasi'
            self.get_logger().warn('AMCL baru dimulai ulang (pose = initial_pose konfigurasi): navigasi ditahan, mencoba lokalisasi ulang otomatis.')
            emit(ev='localization_lost', reason=self.loc_note)
            if not self.relocalizing:
                self.relocalizing = True
                threading.Thread(target=self.relocalize, daemon=True).start()

    def relocalize(self):
        """Cocokkan scan ke peta (nav_localize dari LTC GUI) dengan petunjuk pose terakhir; kirim hanya bila hasilnya jelas."""
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'tools'))
            import nav_localize as nl
            map_yaml = os.environ.get('NAV_MAP_YAML', '')
            nm = nl.load_nav_map(map_yaml)
            prior = None
            try:
                last = json.loads(LAST_POSE_FILE.read_text())
                if last.get('map') == Path(map_yaml).stem or (last.get('frame') and last.get('frame') == map_frame_id(map_yaml)):
                    prior = (last['x'], last['y'], last['yaw'])
            except Exception:
                pass
            for _ in range(3):
                scan = self.scan_msg
                if scan is None:
                    time.sleep(1.0); continue
                t = self.tf_buffer.lookup_transform(BASE_FRAME, scan.header.frame_id, Time()).transform
                pts = nl.scan_points(scan.ranges, scan.angle_min, scan.angle_increment, (t.translation.x, t.translation.y, _yaw(t.rotation)))
                fix = nl.localize(nm, pts, prior=prior)
                if fix.ok:
                    msg = PoseWithCovarianceStamped()
                    msg.header.frame_id = GLOBAL_FRAME
                    msg.header.stamp = self.get_clock().now().to_msg()
                    msg.pose.pose.position.x, msg.pose.pose.position.y = float(fix.x), float(fix.y)
                    msg.pose.pose.orientation.z, msg.pose.pose.orientation.w = math.sin(fix.yaw / 2), math.cos(fix.yaw / 2)
                    cov = [0.0] * 36; cov[0] = cov[7] = 0.05 ** 2; cov[35] = math.radians(5) ** 2
                    msg.pose.covariance = cov
                    for _ in range(3):
                        self.initialpose_pub.publish(msg); time.sleep(0.2)
                    self.get_logger().info(f'Lokalisasi ulang otomatis: ({fix.x:.2f},{fix.y:.2f},{fix.yaw:.2f}), {fix.note}')
                    emit(ev='relocalized', x=round(fix.x, 3), y=round(fix.y, 3), yaw=round(fix.yaw, 3), note=fix.note)
                    return
                time.sleep(2.0)
            self.get_logger().warn(f'Lokalisasi ulang otomatis belum pasti ({fix.note}); jalankan lokalisasi.sh atau RViz.')
            emit(ev='localization_lost', reason='perlu lokalisasi manual: ' + fix.note)
        except Exception as exc:
            self.get_logger().warn(f'Lokalisasi ulang otomatis gagal: {exc}')
            emit(ev='localization_lost', reason=f'gagal: {exc}')
        finally:
            self.relocalizing = False

    def save_pose(self):
        """Simpan pose terakhir yang terpercaya (petunjuk lokalisasi ulang setelah AMCL/Nav2 dimulai ulang)."""
        if not self.loc_ok:
            return
        try:
            t = self.tf_buffer.lookup_transform(GLOBAL_FRAME, BASE_FRAME, Time()).transform
            LAST_POSE_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = LAST_POSE_FILE.with_suffix('.tmp')
            tmp.write_text(json.dumps({'map': Path(os.environ.get('NAV_MAP_YAML', '')).stem,
                                       'frame': map_frame_id(os.environ.get('NAV_MAP_YAML', '')), 'x': t.translation.x,
                                       'y': t.translation.y, 'yaw': _yaw(t.rotation), 'time': time.time()}))
            tmp.replace(LAST_POSE_FILE)
        except Exception:
            pass

    def on_plan_msg(self, m):
        if self.goal_id is not None and len(m.poses) > 1:  # hanya jalur milik goal yang sedang berjalan
            self.plan_msg = m

    def emit_view(self):
        """Pose robot di frame map (<=4 Hz, hanya bila berubah/tiap 1 dtk) dan jalur global saat ada goal (disederhanakan <=80 titik)."""
        try:
            t = self.tf_buffer.lookup_transform(GLOBAL_FRAME, BASE_FRAME, Time()).transform
        except Exception:
            return
        yaw = _yaw(t.rotation)
        last, when = self.pose_sent
        now = time.monotonic()
        if last is None or math.hypot(t.translation.x - last[0], t.translation.y - last[1]) > 0.01 or abs(yaw - last[2]) > 0.02 or now - when > 1.0:
            self.pose_sent = ((t.translation.x, t.translation.y, yaw), now)
            emit(ev='pose', x=round(t.translation.x, 3), y=round(t.translation.y, 3), yaw=round(yaw, 3))
        m = self.plan_msg
        if self.goal_id is not None and m is not None and len(m.poses) > 1:
            n = len(m.poses)
            key = (n,) + tuple(round(v, 2) for i in (0, n // 4, n // 2, 3 * n // 4, n - 1)
                               for v in (m.poses[i].pose.position.x, m.poses[i].pose.position.y))
            if key != self.plan_sent:
                self.plan_sent = key
                emit(ev='path', id=self.goal_id, pts=simplify_path(m.poses))

    def heartbeat(self):
        emit(ev='hb', nav2=bool(self.client.server_is_ready()), tf=self.tf_ok())

    def drain(self):
        if self.cancel_all_flag and self.cancel_all_client.service_is_ready():
            self.cancel_all_flag = False
            self.cancel_all_client.call_async(CancelGoal.Request(goal_info=GoalInfo()))  # semua goal aktif
        while True:
            try:
                cmd = self.commands.get_nowait()
            except queue.Empty:
                return
            try:
                name = cmd.get('cmd')
                if name == 'goal':
                    self.on_goal(cmd)
                elif name == 'check':
                    self.on_check(cmd)
                elif name == 'cancel':
                    self.on_cancel(cmd.get('id'))
                elif name == 'cancel_all':
                    self.cancel_everything()
                elif name == 'clear_costmaps':
                    for cl in self.clear_clients:
                        if cl.service_is_ready():
                            cl.call_async(ClearEntireCostmap.Request())
                    self.get_logger().info('Costmap global & lokal dibersihkan sebelum rencana ulang.')
                elif name == 'eof':
                    self.cancel_own()
                    threading.Timer(1.0, lambda: os._exit(0)).start()  # beri waktu pesan batal terkirim
                    return
            except Exception as exc:  # jangan matikan jembatan karena satu perintah buruk
                emit(ev='error', reason=str(exc))

    def validate(self, cmd):
        """(x, y, yaw, digeser_m) titik yang akan dituju, atau alasan penolakan (str). Tidak mengirim apa pun."""
        if self.goal_id is not None:
            return 'busy'
        x, y, yaw = float(cmd['x']), float(cmd['y']), float(cmd['yaw'])
        if not all(math.isfinite(v) for v in (x, y, yaw)):
            return 'koordinat tidak valid'
        if not self.client.server_is_ready():
            return 'nav2_unavailable'
        if not self.tf_ok():
            return 'not_localized'
        if self.costmap_msg is None:
            return x, y, yaw, 0.0
        grid = lambda m: Grid(m.info.width, m.info.height, m.info.resolution, m.info.origin.position.x,
                              m.info.origin.position.y, m.data)
        adj = approach_pose(grid(self.costmap_msg), grid(self.map_msg) if self.map_msg else None, x, y, yaw)
        return 'goal_blocked' if adj is None else adj

    def fallback_bt(self):
        path = os.environ.get('NAV_FALLBACK_BT', '')
        if not path:
            from ament_index_python.packages import get_package_share_directory
            path = os.path.join(get_package_share_directory('nav2_bt_navigator'), 'behavior_trees',
                                'navigate_to_pose_w_replanning_and_recovery.xml')
        return path

    def on_check(self, cmd):
        """Pemeriksaan sebelum robot berbicara 'saya antar': sama dengan goal + rencana jalur (DBL-GNG), tanpa gerak."""
        gid = cmd['id']
        v = self.validate(cmd)
        if isinstance(v, str):
            return emit(ev='rejected', id=gid, reason=v)
        x, y, yaw, moved = v
        want = {'gng': 'compute_path_to_pose_gng', 'nav2': 'compute_path_to_pose'}.get(cmd.get('planner'))
        cands = [p for n, p in zip(self.plan_names, self.planners) if want is None or n == want]
        planner = next((p for p in cands if p.server_is_ready()), None)
        if planner is None:  # tanpa server perencana: pemeriksaan dasar sudah lolos
            return emit(ev='checked', id=gid, x=round(x, 3), y=round(y, 3), moved=round(moved, 2), planned=False)
        goal = ComputePathToPose.Goal()
        goal.use_start = False
        if self.plan_names[self.planners.index(planner)] == 'compute_path_to_pose':
            # planner_server Nav2 punya >1 plugin: planner_id kosong selalu ditolak, jadi cadangan tidak pernah jalan
            goal.planner_id = os.environ.get('NAV_PLAN_ID', 'GridBased')
        goal.goal.header.frame_id = GLOBAL_FRAME
        goal.goal.header.stamp = self.get_clock().now().to_msg()
        goal.goal.pose.position.x, goal.goal.pose.position.y = x, y
        goal.goal.pose.orientation.z, goal.goal.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)

        def on_plan_result(fut):
            try:
                res = fut.result()
                ok = res.status == GoalStatus.STATUS_SUCCEEDED and len(res.result.path.poses) > 0
            except Exception:
                ok = False
            if ok:
                emit(ev='checked', id=gid, x=round(x, 3), y=round(y, 3), moved=round(moved, 2), planned=True, pts=simplify_path(res.result.path.poses))
            else:
                self.get_logger().info(f'Pemeriksaan {gid}: tidak ada jalur ke ({x:.2f},{y:.2f}).')
                emit(ev='rejected', id=gid, reason='no_path')

        def on_plan_accept(fut):
            try:
                handle = fut.result()
            except Exception:
                handle = None
            if handle is None or not handle.accepted:
                return emit(ev='rejected', id=gid, reason='no_path')
            handle.get_result_async().add_done_callback(on_plan_result)

        planner.send_goal_async(goal).add_done_callback(on_plan_accept)

    def on_goal(self, cmd):
        gid = cmd['id']
        v = self.validate(cmd)
        if isinstance(v, str):
            return emit(ev='rejected', id=gid, reason=v)
        x, y, yaw, moved = v
        if moved > 0:
            self.get_logger().info(f'Tujuan ({float(cmd["x"]):.2f},{float(cmd["y"]):.2f}) terhalang; berhenti di '
                                   f'({x:.2f},{y:.2f}), {moved:.2f} m darinya, menghadap tujuan.')
            emit(ev='adjusted', id=gid, x=round(x, 3), y=round(y, 3), yaw=round(yaw, 3), moved=round(moved, 2))
        self.goal_xy = (x, y)
        pose = PoseStamped()
        pose.header.frame_id = GLOBAL_FRAME
        pose.header.stamp = self.get_clock().now().to_msg()
        pose.pose.position.x, pose.pose.position.y = x, y
        pose.pose.orientation.z, pose.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
        goal = NavigateToPose.Goal()
        goal.pose = pose
        if cmd.get('bt') == 'nav2':  # cadangan: BT standar Nav2 (planner grid) hanya untuk goal ini; BT DBL-GNG tidak diubah
            goal.behavior_tree = self.fallback_bt()
            self.get_logger().warn(f'Goal {gid} memakai CADANGAN planner Nav2 ({goal.behavior_tree}).')
        self.goal_id, self.goal_handle, self.cancel_pending = gid, None, False
        self.plan_msg = self.plan_sent = None  # buang jalur dari goal/pemeriksaan sebelumnya
        self.get_logger().info(f'Goal {gid} ({cmd.get("label")}) -> x={x:.2f} y={y:.2f} yaw={yaw:.2f}')
        future = self.client.send_goal_async(goal, feedback_callback=lambda fb, g=gid: self.on_feedback(g, fb))
        future.add_done_callback(lambda f, g=gid: self.on_response(g, f))

    def on_response(self, gid, future):
        if gid != self.goal_id:
            return
        try:
            handle = future.result()
        except Exception as exc:
            self.goal_id = None
            return emit(ev='rejected', id=gid, reason=f'Nav2 error: {exc}')
        if not handle.accepted:
            self.goal_id = None
            return emit(ev='rejected', id=gid, reason='ditolak Nav2')
        self.goal_handle = handle
        self.watch, self.distance = GoalWatch(time.monotonic()), None  # pengamat baru untuk perjalanan ini
        emit(ev='accepted', id=gid, x=round(self.goal_xy[0], 3) if self.goal_xy else None, y=round(self.goal_xy[1], 3) if self.goal_xy else None)
        handle.get_result_async().add_done_callback(lambda f, g=gid: self.on_result(g, f))
        if self.cancel_pending:
            handle.cancel_goal_async()

    def on_feedback(self, gid, fb):
        if gid == self.goal_id:
            self.distance = float(fb.feedback.distance_remaining)
            emit(ev='feedback', id=gid, distance=round(self.distance, 2), recoveries=int(fb.feedback.number_of_recoveries))

    def on_result(self, gid, future):
        status = {GoalStatus.STATUS_SUCCEEDED: 'succeeded', GoalStatus.STATUS_CANCELED: 'canceled'}
        try:
            code = future.result().status
        except Exception:
            code = GoalStatus.STATUS_ABORTED
        result = status.get(code, 'failed')
        if result == 'failed':
            try:
                t = self.tf_buffer.lookup_transform(GLOBAL_FRAME, BASE_FRAME, Time()).transform.translation
                where = f' di ({t.x:.2f},{t.y:.2f})'
            except Exception:
                where = ''
            self.get_logger().warn(f'Goal {gid} gagal (Nav2){where}, sisa jarak {self.distance if self.distance is not None else "?"} m.')
        if gid in self.early_arrival:  # dihentikan sendiri karena sudah di tujuan
            self.early_arrival.discard(gid)
            result = 'succeeded'
        emit(ev='result', id=gid, status=result)
        if gid == self.goal_id:
            self.goal_id, self.goal_handle, self.cancel_pending = None, None, False

    def on_cancel(self, gid):
        if self.goal_id is None:
            # Tidak ada goal yang dikenal jembatan ini: batalkan apa pun yang masih aktif di Nav2.
            self.cancel_everything()
            return emit(ev='result', id=gid, status='canceled')
        if self.goal_handle is not None:
            self.goal_handle.cancel_goal_async()
        else:
            self.cancel_pending = True  # dibatalkan segera setelah Nav2 menjawab

    def cancel_everything(self):
        """Batalkan SEMUA goal Nav2 (hanya untuk perintah eksplisit cancel_all)."""
        self.cancel_own()
        if self.goal_handle is None:
            self.cancel_all_flag = True

    def cancel_own(self):
        """Batalkan hanya goal milik jembatan ini (dipakai saat UI menutup)."""
        if self.goal_handle is not None:
            self.goal_handle.cancel_goal_async()
        elif self.goal_id is not None:
            self.cancel_pending = True


def main():
    rclpy.init()
    node = Bridge()
    emit(ev='ready')
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
