#!/usr/bin/env python3
"""Pengalir video Brio (jalan di ROBOT/Jetson). Meneruskan frame MJPEG apa adanya (tanpa decode) lewat HTTP.

 - Kamera dibuka SEKALI dan dipegang terus. Tidak dibuka-tutup per klien (buka-tutup cepat pernah mematikan
   controller USB Jetson). Bila kamera putus: tunggu 10 dtk, lalu 20, 40, ... maks 120 dtk; paling banyak
   MAX_REOPEN_PER_HOUR kali per jam, sesudah itu berhenti mencoba dan melapor di /health (butuh restart manual).
 - Klien lambat tidak menahan siapa pun: tiap klien selalu dapat frame TERBARU (frame lama dibuang).
 - Autentikasi: header X-Token (atau ?token=) harus sama dengan rahasia bersama (~/.robot_presence_secret).
 - Titik akhir: /stream (multipart MJPEG), /snapshot (satu JPEG), /health (JSON, tanpa token).

Pakai:  python3 camera_stream.py [--device /dev/video0 | --name BRIO] [--width 960 --height 540 --fps 15] [--port 8767] [--bind 0.0.0.0]
"""
import argparse
import glob
import hmac
import json
import os
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import cv2

MAX_REOPEN_PER_HOUR = 6
BACKOFF_START, BACKOFF_MAX, HEALTHY_AFTER = 10.0, 120.0, 120.0
BOUNDARY = "robotframe"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def load_secret(path):
    try:
        return open(os.path.expanduser(path)).read().strip()
    except OSError:
        return ""


def find_device(name):
    for d in sorted(glob.glob("/sys/class/video4linux/video*")):
        try:
            n = open(os.path.join(d, "name")).read().strip().lower()
            idx = open(os.path.join(d, "index")).read().strip()
        except OSError:
            continue
        if name.lower() in n and idx == "0":
            return "/dev/" + os.path.basename(d)
    return None


class Source:
    """Satu-satunya pemegang kamera. Menyimpan JPEG terbaru + nomor urut."""

    def __init__(self, a):
        self.a = a
        self.cond = threading.Condition()
        self.jpeg, self.seq, self.ts = None, 0, 0.0
        self.running = True
        self.gave_up = False
        self.reopens = []
        self.frames, self.fps, self._fps_t, self._fps_n = 0, 0.0, time.time(), 0
        self.raw_ok = None
        self.device = None
        self.last_absent_log = 0.0
        self.in_read, self.open_ts = False, 0.0       # untuk penjaga: sedang membaca kamera sejak kapan
        self.th = threading.Thread(target=self.loop, daemon=True)

    # --- status ---
    @property
    def camera_ok(self):
        return self.ts > 0 and time.time() - self.ts < 3.0

    def _device(self):
        return self.a.device or (find_device(self.a.name) if self.a.name else None) or self.a.device

    def _open(self):
        dev = self._device()
        cap = cv2.VideoCapture(dev, cv2.CAP_V4L2)
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.a.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.a.height)
        cap.set(cv2.CAP_PROP_FPS, self.a.fps)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 2)
        cap.set(cv2.CAP_PROP_CONVERT_RGB, 0)         # minta JPEG mentah dari kamera (tanpa decode)
        if not cap.isOpened():
            cap.release()
            raise RuntimeError(f"tidak bisa membuka {dev}")
        self.device = dev
        return cap

    def _to_jpeg(self, buf):
        """Kembalikan bytes JPEG: apa adanya bila sudah JPEG, kalau tidak encode ulang (cadangan)."""
        if buf.ndim == 2 and buf.shape[0] == 1 and buf.dtype.name == "uint8":
            b = buf.tobytes()
            if b[:2] == b"\xff\xd8":
                if self.raw_ok is None:
                    self.raw_ok = True
                    log("mode JPEG mentah aktif (tanpa decode)")
                return b
        if self.raw_ok is None:
            self.raw_ok = False
            log("PERINGATAN: kamera tidak memberi JPEG mentah; frame di-encode ulang (lebih berat)")
        ok, enc = cv2.imencode(".jpg", buf, [cv2.IMWRITE_JPEG_QUALITY, self.a.quality])
        return enc.tobytes() if ok else None

    def loop(self):
        delay = BACKOFF_START
        first = True
        while self.running:
            dev = self._device()
            if not dev or not os.path.exists(dev):
                # kamera tidak terpasang/dicabut: tunggu saja (TIDAK dihitung sebagai percobaan buka ulang, tidak menyentuh USB)
                if time.time() - self.last_absent_log > 60:
                    log("kamera tidak terdeteksi (dicabut?); menunggu dicolok kembali")
                    self.last_absent_log = time.time()
                self._wait(3)
                continue
            now = time.time()
            self.reopens = [t for t in self.reopens if now - t < 3600]
            if not first and len(self.reopens) >= MAX_REOPEN_PER_HOUR:
                self.gave_up = True
                log(f"BERHENTI: kamera sudah {MAX_REOPEN_PER_HOUR}x dibuka ulang dalam 1 jam. Periksa USB lalu restart layanan.")
                while self.running:
                    time.sleep(1)
                return
            if not first:
                self.reopens.append(now)
            first = False
            try:
                cap = self._open()
            except Exception as exc:
                log("kamera belum tersedia:", exc, f"| coba lagi {int(delay)} dtk")
                self._wait(delay)
                delay = min(delay * 2, BACKOFF_MAX)
                continue
            log(f"kamera terbuka: {self.device} {self.a.width}x{self.a.height}@{self.a.fps}")
            t_open = time.time()
            self.open_ts, self.in_read = t_open, True
            min_gap = 0.9 / max(self.a.fps, 1)          # kamera tertentu mengabaikan pengaturan fps: batasi di sini
            last_pub = 0.0
            while self.running:
                ok, buf = cap.read()
                if not ok or buf is None:
                    log("pembacaan kamera gagal")
                    break
                if time.time() - last_pub < min_gap:
                    continue
                last_pub = time.time()
                jpg = self._to_jpeg(buf)
                if jpg is None:
                    continue
                with self.cond:
                    self.jpeg, self.ts, self.seq = jpg, time.time(), self.seq + 1
                    self.cond.notify_all()
                self.frames += 1
                self._fps_n += 1
                if time.time() - self._fps_t >= 2:
                    self.fps = self._fps_n / (time.time() - self._fps_t)
                    self._fps_t, self._fps_n = time.time(), 0
            self.in_read = False
            cap.release()
            if not self.running:
                return                          # dihentikan dengan sengaja: bukan kamera putus
            if time.time() - t_open > HEALTHY_AFTER:
                delay = BACKOFF_START          # sempat sehat lama: jeda kembali pendek
            else:
                delay = min(delay * 2, BACKOFF_MAX)
            log(f"menunggu {int(delay)} dtk sebelum membuka kamera lagi")
            self._wait(delay)

    def _wait(self, s):
        end = time.time() + s
        while self.running and time.time() < end:
            time.sleep(0.2)

    def wait_new(self, last_seq, timeout=2.0):
        with self.cond:
            if not self.cond.wait_for(lambda: self.seq != last_seq or not self.running, timeout):
                return None, last_seq
            return self.jpeg, self.seq


def make_handler(src: Source, secret: str, a):
    clients = {"n": 0}
    lock = threading.Lock()

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 8

        def log_message(self, *args):
            pass

        def _auth(self, q):
            tok = self.headers.get("X-Token") or (q.get("token") or [""])[0]
            return bool(secret) and hmac.compare_digest(secret, tok)

        def _json(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            u = urlsplit(self.path)
            q = parse_qs(u.query)
            if u.path == "/health":
                self._json(200, {"camera_ok": src.camera_ok, "fps": round(src.fps, 1), "frames": src.frames,
                                 "clients": clients["n"], "device": src.device, "gave_up": src.gave_up,
                                 "raw_jpeg": src.raw_ok, "size": [a.width, a.height]})
                return
            if not self._auth(q):
                self._json(403, {"error": "token salah"})
                return
            if u.path == "/snapshot":
                jpg, _ = src.jpeg, src.seq
                if not jpg or not src.camera_ok:
                    self._json(503, {"error": "kamera belum siap"})
                    return
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(jpg)))
                self.end_headers()
                self.wfile.write(jpg)
                return
            if u.path != "/stream":
                self._json(404, {"error": "tidak ada"})
                return
            with lock:
                if clients["n"] >= a.max_clients:
                    self._json(503, {"error": "klien terlalu banyak"})
                    return
                clients["n"] += 1
            try:
                self.send_response(200)
                self.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY}")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                last = -1
                while src.running:
                    jpg, last2 = src.wait_new(last, timeout=3.0)
                    if jpg is None:
                        continue             # kamera sedang tidak memberi frame; klien tetap tersambung
                    last = last2
                    head = (f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\nContent-Length: {len(jpg)}\r\n\r\n").encode()
                    self.wfile.write(head + jpg + b"\r\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
                pass
            finally:
                with lock:
                    clients["n"] -= 1
                self.close_connection = True

    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default=None)
    ap.add_argument("--name", default="BRIO", help="cari kamera berdasarkan nama bila --device tidak diberikan")
    ap.add_argument("--width", type=int, default=960)
    ap.add_argument("--height", type=int, default=540)
    ap.add_argument("--fps", type=int, default=15)
    ap.add_argument("--quality", type=int, default=80)
    ap.add_argument("--port", type=int, default=8767)
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--max-clients", type=int, default=3)
    ap.add_argument("--secret-file", default="~/.robot_presence_secret")
    ap.add_argument("--stall-exit", type=float, default=45.0, help="keluar bila kamera terbuka tetapi tak ada frame sekian detik")
    a = ap.parse_args()
    secret = load_secret(a.secret_file)
    if not secret:
        sys.exit(f"Rahasia bersama tidak ada di {a.secret_file}; layanan tidak dijalankan (tanpa autentikasi tidak aman).")
    src = Source(a)
    src.th.start()

    def guard():   # cap.read() bisa menggantung selamanya bila USB macet; systemd hanya me-restart proses yang KELUAR
        while src.running:
            time.sleep(2)
            if src.in_read and time.time() - max(src.ts, src.open_ts) > a.stall_exit:
                log(f"[watchdog] tidak ada frame {a.stall_exit:.0f} dtk padahal kamera terbuka: keluar agar dimulai ulang (batas mulai-ulang systemd berlaku)")
                os._exit(3)
    threading.Thread(target=guard, daemon=True).start()
    srv = ThreadingHTTPServer((a.bind, a.port), make_handler(src, secret, a))
    srv.daemon_threads = True

    def stop(*_):
        log("berhenti...")
        src.running = False
        threading.Thread(target=srv.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    log(f"pengalir siap di {a.bind}:{a.port} (kamera {a.device or a.name})")
    try:
        srv.serve_forever()
    finally:
        src.running = False
        src.th.join(timeout=3)
        srv.server_close()
        log("selesai")


if __name__ == "__main__":
    main()
