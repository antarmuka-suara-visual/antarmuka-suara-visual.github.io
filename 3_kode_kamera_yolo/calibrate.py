"""Kalibrasi jarak: berdiri tepat di jarak yang diketahui (mis. 1.0 m dari lensa), jalankan:
  python calibrate.py 1.0
Mengukur jarak sudut-luar-mata dalam piksel selama ±5 detik lalu mencetak nilai real_eye_corner_dist_m untuk config.yaml."""
import sys
import time

import numpy as np
import yaml

from guide.runner import GuideRunner

known = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0
cfg = yaml.safe_load(open("config.yaml"))
r = GuideRunner(cfg, on_event=lambda e: None)
vals, t0 = [], time.time()
print(f"Berdiri {known} m dari kamera, menatap lensa...")
while time.time() - t0 < 6:
    out = r.step()
    if out and out[1]:
        p = max(out[1], key=lambda q: (q.box[2] - q.box[0]) * (q.box[3] - q.box[1]))
        if p.has_face and p.looking and p.eye_px > 1:
            vals.append(p.eye_px)
r.close()
if len(vals) < 10:
    sys.exit("Wajah terlalu sedikit terbaca, coba lagi")
eye = float(np.median(vals))
print(f"real_eye_corner_dist_m: {round(known * eye / r.perception.focal_px, 4)}")
