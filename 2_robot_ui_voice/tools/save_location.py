#!/usr/bin/python3
"""Simpan/lihat koordinat tujuan nyata di config/waypoints_real.json. TIDAK menggerakkan robot.

Pakai (lewat save_location.sh):
  save_location.sh list
  save_location.sh simpan wp_lobi            # rekam posisi+arah robot SAAT INI (frame map)
  save_location.sh simpan wp_komputer --x 1.2 --y 3.4 --yaw 1.57   # isi manual (mis. dari /clicked_point)
  save_location.sh hapus wp_elektro
  save_location.sh simpan "Pak Sus"           # titik meja dosen (nama panggilan)
"""
import argparse, json, math, os, shutil, sys, time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / 'src'))
from nav_controller import map_bounds  # hanya stdlib
from lecturer_registry import DOSEN

DOSEN_NAMES = tuple(row[2] for row in DOSEN)

NAMES = ('wp_lobi', 'wp_komputer', 'wp_elektro')
FILE = Path(os.environ.get('NAV_WAYPOINTS') or BASE / 'config' / 'waypoints_real.json')


def load():
    return json.loads(FILE.read_text())


def save(data):
    FILE.with_name(FILE.name + f'.bak_{time.strftime("%Y%m%d_%H%M%S")}').write_text(FILE.read_text())
    tmp = FILE.with_name(FILE.name + '.tmp')
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n')
    tmp.replace(FILE)


def current_pose():
    import rclpy
    from rclpy.time import Time
    from tf2_ros import Buffer, TransformListener
    rclpy.init()
    node = rclpy.create_node('save_location')
    buf = Buffer(); TransformListener(buf, node)
    end = time.time() + 6
    while time.time() < end:
        rclpy.spin_once(node, timeout_sec=0.1)
        if buf.can_transform('map', 'base_footprint', Time()):
            t = buf.lookup_transform('map', 'base_footprint', Time()).transform
            q = t.rotation
            yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
            node.destroy_node(); rclpy.shutdown()
            return t.translation.x, t.translation.y, yaw
    node.destroy_node(); rclpy.shutdown()
    sys.exit('GAGAL: TF map->base_footprint tidak ada. Robot belum dilokalisasi (RViz: 2D Pose Estimate).')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('aksi', choices=('list', 'simpan', 'hapus'))
    ap.add_argument('nama', nargs='?', choices=NAMES + DOSEN_NAMES)
    ap.add_argument('--x', type=float); ap.add_argument('--y', type=float); ap.add_argument('--yaw', type=float, default=0.0)
    a = ap.parse_args()
    data = load()
    yaml_path = os.environ.get('NAV_MAP_YAML')
    if a.aksi == 'list':
        print(f"peta titik: {data.get('peta') or '-'} | peta Nav2 aktif: {Path(yaml_path).stem if yaml_path else '-'}")
        for n in NAMES + DOSEN_NAMES:
            w = (data.get('dosen') or {}).get(n, {}) if n in DOSEN_NAMES else (data.get('waypoints') or {}).get(n, {})
            ok = all(isinstance(w.get(k), (int, float)) for k in ('x', 'y', 'yaw'))
            print(f"{n:12s} {'x=%.2f y=%.2f yaw=%.2f' % (w['x'], w['y'], w['yaw']) if ok else 'BELUM DIISI'}")
        return
    if not a.nama:
        ap.error('nama wajib: ' + ', '.join(NAMES + DOSEN_NAMES))
    wps = data.setdefault('dosen', {}) if a.nama in DOSEN_NAMES else data.setdefault('waypoints', {})
    if a.aksi == 'hapus':
        wps.setdefault(a.nama, {}).update(x=None, y=None, yaw=None); save(data); return print(f'{a.nama} dikosongkan.')
    if a.x is not None and a.y is not None:
        x, y, yaw = a.x, a.y, a.yaw
    elif a.x is None and a.y is None:
        x, y, yaw = current_pose()
    else:
        ap.error('--x dan --y harus diisi bersamaan')
    if not all(math.isfinite(v) for v in (x, y, yaw)):
        sys.exit('GAGAL: nilai tidak valid.')
    b = map_bounds(yaml_path) if yaml_path else None
    if b and not (b[0] <= x <= b[2] and b[1] <= y <= b[3]):
        sys.exit(f'GAGAL: ({x:.2f},{y:.2f}) di luar peta {tuple(round(v,2) for v in b)}. Tidak disimpan.')
    wps.setdefault(a.nama, {}).update(x=round(x, 3), y=round(y, 3), yaw=round(yaw, 3))
    if yaml_path:
        data['peta'] = Path(yaml_path).stem  # koordinat terikat pada peta tempat diukur
    save(data)
    print(f'Tersimpan {a.nama}: x={x:.3f} y={y:.3f} yaw={yaw:.3f}  (backup dibuat)')


if __name__ == '__main__':
    main()
