#!/usr/bin/python3
"""Cek semua tujuan TANPA menggerakkan robot: titik berhenti dari costmap hidup + perencanaan jalur DBL-GNG (ComputePathToPose)."""
import json, math, sys, time
from pathlib import Path
BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / 'src'))
import rclpy
from rclpy.action import ActionClient
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from nav_msgs.msg import OccupancyGrid
from nav2_msgs.action import ComputePathToPose
from nav_approach import Grid, approach_pose
from nav_controller import load_waypoints

def main():
    data = json.loads((BASE / 'config' / 'waypoints_real.json').read_text())
    points = load_waypoints(BASE / 'config' / 'waypoints_real.json')
    rclpy.init(); node = rclpy.create_node('check_goals'); got = {}
    q = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE)
    node.create_subscription(OccupancyGrid, '/global_costmap/costmap', lambda m: got.setdefault('c', m), q)
    node.create_subscription(OccupancyGrid, '/map', lambda m: got.setdefault('m', m), q)
    end = time.time() + 15
    while len(got) < 2 and time.time() < end: rclpy.spin_once(node, timeout_sec=0.2)
    if 'c' not in got: sys.exit('GAGAL: costmap global tidak ada (Nav2 mati?).')
    g = lambda m: Grid(m.info.width, m.info.height, m.info.resolution, m.info.origin.position.x, m.info.origin.position.y, m.data)
    cost, static = g(got['c']), g(got['m']) if 'm' in got else None
    client = ActionClient(node, ComputePathToPose, 'compute_path_to_pose_gng')
    if not client.wait_for_server(timeout_sec=10): sys.exit('GAGAL: planner DBL-GNG (compute_path_to_pose_gng) tidak ada.')
    print(f"peta titik: {data.get('peta')}")
    for name, (x, y, yaw) in points.items():
        label = name.replace('dosen:', '').title() if name.startswith('dosen:') else name
        adj = approach_pose(cost, static, x, y, yaw)
        if adj is None:
            print(f'{label:14} TERHALANG: tidak ada titik lapang dalam 1,5 m'); continue
        goal = ComputePathToPose.Goal(); goal.use_start = False; goal.planner_id = ''
        goal.goal.header.frame_id = 'map'
        goal.goal.pose.position.x, goal.goal.pose.position.y = adj[0], adj[1]
        goal.goal.pose.orientation.z, goal.goal.pose.orientation.w = math.sin(adj[2] / 2), math.cos(adj[2] / 2)
        fut = client.send_goal_async(goal); rclpy.spin_until_future_complete(node, fut, timeout_sec=10)
        h = fut.result()
        if not h or not h.accepted: print(f'{label:14} planner menolak goal'); continue
        rf = h.get_result_async(); rclpy.spin_until_future_complete(node, rf, timeout_sec=30)
        res = rf.result(); poses = res.result.path.poses if res else []
        length = sum(math.hypot(b.pose.position.x - a.pose.position.x, b.pose.position.y - a.pose.position.y) for a, b in zip(poses, poses[1:]))
        ok = res is not None and res.status == 4 and poses
        geser = f', digeser {adj[3]:.2f} m dari titik asli' if adj[3] > 0 else ''
        print(f"{label:14} {'JALUR OK' if ok else 'GAGAL'}: berhenti di ({adj[0]:.2f}, {adj[1]:.2f}){geser}; panjang jalur {length:.1f} m")
    node.destroy_node(); rclpy.shutdown()

if __name__ == '__main__':
    main()
