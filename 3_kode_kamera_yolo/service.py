#!/usr/bin/env python3
"""Layanan kamera pemandu (headless): baca video -> deteksi/kunci pengguna -> kirim keadaan ke backend robot.
  python service.py [--config config.yaml] [--url http://ROBOT:8767/stream] [--robot http://ROBOT:8766/presence]
Jalan di laptop (video dialirkan dari robot) atau langsung di robot (kamera lokal)."""
import argparse
import json
import os
import signal
import socket
import sys
import threading
import time

import yaml

from guide.publisher import Publisher
from guide.robothost import resolve
from guide.runner import GuideRunner
from guide.watchdog import Watchdog


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def rss_mb():
    try:
        for line in open("/proc/self/status"):
            if line.startswith("VmRSS"):
                return int(line.split()[1]) / 1024
    except OSError:
        pass
    return 0.0


def build_state(runner, people, pub, started):
    snap = runner.tracker.snapshot()
    live = [p for p in people if not p.coasting]
    target = next((p for p in people if p.track_id == snap["target"]), None) if snap["target"] else None
    dists = [p.distance_m for p in live if p.distance_m is not None]
    return {
        "state": snap["state"], "target": snap["target"], "verified": snap["verified"], "lock_id": snap["lock_id"],
        "engaged": snap["engaged"], "visit_id": snap["visit_id"], "engaged_distance": snap["engaged_distance"],
        "face_score": snap["face_score"], "other_face_max": snap["other_face_max"],
        "target_distance": (target.distance_m if target is not None else None),
        "target_looking": bool(target.looking) if target is not None else False,
        "people": len(live), "nearest_m": min(dists) if dists else None,
        "camera_ok": runner.camera_ok, "fps": round(runner.fps, 1), "healthy": True,
        "rss_mb": round(rss_mb()), "publisher_ok": pub.connected,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--url", help="URL pengalir video robot (menimpa camera.url)")
    ap.add_argument("--robot", help="URL penerima presence di robot (menimpa output.url)")
    a = ap.parse_args()
    here = os.path.dirname(os.path.abspath(__file__))
    os.chdir(here)
    cfg = yaml.safe_load(open(a.config))
    if a.url:
        cfg["camera"]["url"] = a.url
    out, sv, rb = cfg["output"], cfg["service"], cfg.get("robot", {})
    host = None            # alamat robot yang sedang dipakai (mode remote)
    if rb.get("mode") == "remote" and not (a.url and a.robot):
        host = resolve(rb.get("host", "auto"), rb.get("stream_port", 8767), rb.get("presence_port", 8766), log=log)
        log(f"robot ditemukan di {host}")
        if not a.url:
            cfg["camera"]["url"] = f"http://{host}:{rb.get('stream_port', 8767)}/stream"
        if not a.robot:
            out["url"] = f"http://{host}:{rb.get('presence_port', 8766)}/presence"
    if a.robot:
        out["url"] = a.robot

    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    pub = Publisher(out["url"], out.get("secret_file"), hz=out.get("heartbeat_hz", 5), timeout=out.get("timeout_s", 1.5),
                    source=socket.gethostname(), on_log=log)

    def on_event(e):
        log("EVENT", json.dumps(e, default=str))
        pub.push_event(e)

    runner = GuideRunner(cfg, on_event=on_event)
    log(f"siap | sumber={'url ' + cfg['camera']['url'] if cfg['camera'].get('url') else 'kamera lokal'} | "
        f"robot={out['url']} | detektor={runner.perception.detector.provider}")
    started = time.time()
    heal = {"t": 0.0, "busy": False, "found": None}     # pemulihan alamat robot otomatis
    wd = Watchdog(sv.get("watchdog_s", 25), "persepsi", log=log)     # inferensi/GPU menggantung -> keluar & dimulai ulang
    last_rss_check, last_frame_ok = time.time(), time.time()
    min_gap_active, min_gap_idle = 1.0 / sv["fps_active"], 1.0 / sv["fps_idle"]
    state_before = None
    last_ofm_log = 0.0
    code = 0
    try:
        while not stop.is_set():
            t0 = time.time()
            wd.kick()
            if (rb.get("mode") == "remote" and rb.get("host", "auto") == "auto" and host and pub.fail_streak >= 25
                    and time.time() - started > 60 and time.time() - heal["t"] > 30 and not heal["busy"]):
                # Pengiriman ke robot gagal terus walau video mungkin masih jalan (sambungan lama): cari alamat robot di latar belakang;
                # bila sudah BERBEDA (Jetson ganti IP / pindah jaringan) -> keluar, systemd memulai ulang dan memakai alamat baru.
                heal["t"], heal["busy"] = time.time(), True
                def _cari():
                    try:
                        heal["found"] = resolve("auto", rb.get("stream_port", 8767), rb.get("presence_port", 8766), log=lambda *a, **k: None, forever=False)
                    except Exception:
                        heal["found"] = None
                    heal["busy"] = False
                threading.Thread(target=_cari, daemon=True).start()
            if heal["found"] and host and heal["found"] != host:
                log(f"alamat robot berubah ({host} -> {heal['found']}): keluar agar dimulai ulang dengan alamat baru")
                code = 76
                break
            if pub.fail_streak >= 60 and not runner.camera_ok and time.time() - started > 60 and rb.get("mode") == "remote":
                log("koneksi ke robot putus lama (alamat robot mungkin berubah): keluar agar dimulai ulang dan mencari lagi")
                code = 76
                break
            out_step = runner.step()
            if out_step is None:                               # kamera/aliran tidak memberi frame
                if time.time() - last_frame_ok > 3.0:
                    pub.set_state({"state": "IDLE", "target": None, "verified": False, "lock_id": runner.tracker.lock_id,
                                   "people": 0, "camera_ok": False, "healthy": False, "fps": 0.0,
                                   "rss_mb": round(rss_mb()), "publisher_ok": pub.connected})
                continue
            last_frame_ok = time.time()
            frame, people, state = out_step
            runner.tracker.robot_busy = pub.busy_now()           # None bila tidak diketahui -> kunci tidak dilepas
            pub.set_state(build_state(runner, people, pub, started))
            ofm = runner.tracker.other_face_max()
            if ofm is not None and ofm >= 0.2 and time.time() - last_ofm_log > 2.0:
                last_ofm_log = time.time()
                log(f"DATA wajah orang lain vs target: {ofm:.2f} | target: {runner.tracker.face_score()} | verified={runner.tracker.verified}")
            if state != state_before:
                log(f"state {state_before} -> {state} | orang={len([p for p in people if not p.coasting])} fps={runner.fps:.1f}")
                state_before = state
            if time.time() - last_rss_check > 5:
                last_rss_check = time.time()
                if rss_mb() > sv["max_rss_mb"]:
                    log(f"MEMORI {rss_mb():.0f} MB melewati batas {sv['max_rss_mb']} MB: keluar agar dimulai ulang bersih")
                    code = 75
                    break
            # hemat CPU: tanpa orang cukup laju rendah; ada orang/target laju penuh
            busy = state != "IDLE" or len(people) > 0
            gap = min_gap_active if busy else min_gap_idle
            rest = gap - (time.time() - t0)
            if rest > 0:
                stop.wait(rest)
    finally:
        wd.stop()
        log("berhenti...")
        pub.set_state({"state": "IDLE", "target": None, "verified": False, "lock_id": runner.tracker.lock_id,
                       "people": 0, "camera_ok": False, "healthy": False, "fps": 0.0, "rss_mb": 0, "publisher_ok": False})
        time.sleep(0.4)                                        # beri kesempatan heartbeat terakhir (tidak sehat) terkirim
        pub.close()
        runner.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
