"""Ukur kecepatan & memori pipeline per tahap dengan kamera asli.
  python tools/bench.py [detik] [--config config.yaml]
Menampilkan fps, ms per tahap (deteksi, wajah, tubuh), RSS proses, dan beban CPU sistem."""
import os
import sys
import time

import yaml

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from guide.runner import GuideRunner  # noqa: E402


def rss_mb():
    for line in open("/proc/self/status"):
        if line.startswith("VmRSS"):
            return int(line.split()[1]) / 1024
    return 0.0


dur = float(sys.argv[1]) if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else 20.0
cfg_path = sys.argv[sys.argv.index("--config") + 1] if "--config" in sys.argv else "config.yaml"
cfg = yaml.safe_load(open(cfg_path))
r = GuideRunner(cfg, on_event=lambda e: None)
per = r.perception
print("detektor:", per.detector.provider, "ukuran", per.detector.size, "| load avg awal:", os.getloadavg()[0])

acc = {"detect": 0.0, "face": 0.0, "body": 0.0, "n": 0, "people": 0}
_det, _face, _body = per.detector.detect, per._face_info, per.body_embedder.embed_batch


def timed(name, fn):
    def w(*a, **k):
        t = time.perf_counter()
        try:
            return fn(*a, **k)
        finally:
            acc[name] += time.perf_counter() - t
    return w


per.detector.detect = timed("detect", _det)
per._face_info = timed("face", _face)
per.body_embedder.embed_batch = timed("body", _body)

t0, frames = time.time(), 0
while time.time() - t0 < dur:
    out = r.step()
    if out is None:
        continue
    frames += 1
    acc["people"] += len([p for p in out[1] if not p.coasting])
el = time.time() - t0
print(f"frame {frames} dalam {el:.0f}s = {frames / el:.1f} fps | kamera ok: {r.camera_ok}")
if frames:
    print(f"per frame: deteksi {acc['detect'] / frames * 1000:.0f} ms | wajah {acc['face'] / frames * 1000:.0f} ms | "
          f"tubuh {acc['body'] / frames * 1000:.0f} ms | rata-rata orang {acc['people'] / frames:.1f}")
print(f"RSS {rss_mb():.0f} MB | load avg akhir {os.getloadavg()[0]:.1f} | state akhir {r.tracker.state}")
r.close()
