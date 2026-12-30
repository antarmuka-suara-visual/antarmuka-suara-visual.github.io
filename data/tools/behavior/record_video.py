#!/usr/bin/env python3
"""Di laptop: video kamera Brio + kotak orang (YOLO + wajah) dan data per bingkai. Keputusan robot TIDAK dihitung di sini.
  ~/kamera_pemandu/.venv/bin/python record_video.py <folder keluaran>     (berhenti bila <folder>/stop ada)"""
import csv, os, sys, time
from pathlib import Path
K = Path.home() / 'kamera_lihat'
out = Path(sys.argv[1]).resolve(); out.mkdir(parents=True, exist_ok=True); (out / 'stop').unlink(missing_ok=True)
os.chdir(K); sys.path.insert(0, str(K))
import cv2, yaml
from guide.camera import Camera
from guide.perception import Perception
cfg = yaml.safe_load(open('config.yaml'))
ip = (Path.home() / '.cache/robot_ctl_ip').read_text().strip()
cfg['camera']['url'] = f"http://{ip}:{cfg['robot'].get('stream_port', 8767)}/stream"
cam = Camera(cfg['camera']); per = Perception(cfg, cfg['camera']['width'], cfg['camera']['height'])
vw = None; size = (cfg['camera']['width'], cfg['camera']['height'])
with open(out / 'bingkai.csv', 'w', newline='') as f:
    w = csv.writer(f); w.writerow(['t', 'orang', 'jarak_terdekat_m', 'menatap'])
    while not (out / 'stop').exists():
        frame, _ = cam.read()
        if frame is None:
            continue
        t = time.time(); h, wd = frame.shape[:2]
        if (wd, h) != size:
            size = (wd, h); per.set_frame_size(wd, h)
        people = [p for p in per.process(frame, fresh=True) if not p.coasting]
        for p in people:
            x1, y1, x2, y2 = p.box; c = (0, 220, 0) if p.looking else (0, 200, 255)
            cv2.rectangle(frame, (x1, y1), (x2, y2), c, 2)
            cv2.putText(frame, f"#{p.track_id} {f'{p.distance_m:.1f} m' if p.distance_m else '? m'}{' FACING' if p.looking else ''}", (x1, max(y1 - 8, 18)), cv2.FONT_HERSHEY_SIMPLEX, 0.65, c, 2)
        if vw is None:
            vw = cv2.VideoWriter(str(out / 'kamera_mentah.mp4'), cv2.VideoWriter_fourcc(*'mp4v'), 10, (wd, h)); t0 = t; n = 0
        while n <= (t - t0) * 10:                   # 10 bingkai per detik sesuai jam asli
            vw.write(frame); n += 1
        d = [p.distance_m for p in people if p.distance_m]
        w.writerow([round(t, 2), len(people), round(min(d), 2) if d else '', int(any(p.looking for p in people))]); f.flush()
if vw:
    vw.release()
cam.close(); per.close(); print('selesai', flush=True)
