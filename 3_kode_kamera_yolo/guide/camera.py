"""Pembaca kamera di thread sendiri: selalu memberi frame terbaru (tanpa buffer lag), reconnect otomatis."""
import glob
import http.client
import os
import threading
import time
from urllib.parse import urlsplit

import cv2
import numpy as np

from .secret import load_secret


def find_device(c):
    """Cari node video capture berdasarkan nama (mis. 'BRIO'); node index 0 = capture."""
    key = (c.get("name_match") or "").lower()
    if key:
        for d in sorted(glob.glob("/sys/class/video4linux/video*")):
            try:
                name = open(os.path.join(d, "name")).read().strip().lower()
                idx = open(os.path.join(d, "index")).read().strip()
            except OSError:
                continue
            if key in name and idx == "0":
                return "/dev/" + os.path.basename(d)
    return c["device"]


class Camera:
    """Sumber: kamera lokal (V4L2, dicari lewat nama) atau aliran MJPEG HTTP dari pengalir di robot (`camera.url`).
    Gagal membuka TIDAK melempar error: thread terus mencoba lagi dengan jeda; pakai `ok` untuk mengetahui kondisinya."""

    def __init__(self, c):
        self.c = c
        self.url = (c.get("url") or "").strip()
        self.dev = self.url or find_device(c)
        self.cap = None
        self.cond = threading.Condition()
        self.frame, self.ts, self.seq, self.seen = None, 0.0, 0, 0
        self.running = True
        self.th = threading.Thread(target=self._loop_http if self.url else self._loop_local, daemon=True)
        self.th.start()

    @property
    def ok(self):
        return self.ts > 0 and time.time() - self.ts < 2.0

    def _publish(self, f):
        with self.cond:
            self.frame, self.ts, self.seq = f, time.time(), self.seq + 1
            self.cond.notify_all()

    def _sleep(self, s):
        end = time.time() + s
        while self.running and time.time() < end:
            time.sleep(0.1)

    # ---------- kamera lokal ----------
    def _open_local(self):
        cap = cv2.VideoCapture(self.dev, cv2.CAP_V4L2)
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.c["width"])
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.c["height"])
        cap.set(cv2.CAP_PROP_FPS, self.c["fps"])
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        if not cap.isOpened():
            cap.release()
            raise RuntimeError(f"Kamera {self.dev} tidak bisa dibuka")
        self.cap = cap

    def _loop_local(self):
        delay = 2.0
        while self.running:
            try:
                self.dev = find_device(self.c)       # nomor /dev/videoN bisa berubah setelah dicabut-colok
                self._open_local()
            except RuntimeError:
                self._sleep(delay)
                delay = min(delay * 2, 30.0)         # jeda makin lama: jangan memukul perangkat USB
                continue
            delay, healthy_since = 2.0, time.time()
            while self.running:
                ok, f = self.cap.read()
                if not ok or f is None:
                    break
                self._publish(f)
            self.cap.release()
            self.cap = None
            self._sleep(5.0 if time.time() - healthy_since > 10 else delay)

    # ---------- aliran MJPEG HTTP ----------
    def _loop_http(self):
        u = urlsplit(self.url)
        token = (self.c.get("token") or "").strip() or load_secret(self.c.get("secret_file"), required=False)
        delay = 1.0
        while self.running:
            conn = None
            try:
                conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=5)
                conn.request("GET", (u.path or "/") + (f"?{u.query}" if u.query else ""),
                             headers={"X-Token": token or ""})
                r = conn.getresponse()
                if r.status != 200:
                    raise RuntimeError(f"HTTP {r.status}")
                delay = 1.0
                while self.running:
                    jpg = self._read_part(r.fp)
                    f = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
                    if f is not None:
                        self._publish(f)
            except Exception:
                pass
            finally:
                if conn is not None:
                    conn.close()
            self._sleep(delay)
            delay = min(delay * 2, 10.0)

    @staticmethod
    def _read_part(fp):
        """Baca satu bagian multipart (boundary, header, isi JPEG). Lempar error bila aliran putus/rusak."""
        length = None
        while True:                                  # boundary + header sampai baris kosong
            line = fp.readline(1024)
            if not line:
                raise ConnectionError("aliran putus")
            line = line.strip()
            if not line:
                if length is not None:
                    break
                continue
            if line.lower().startswith(b"content-length:"):
                length = int(line.split(b":", 1)[1])
        if not 0 < length < 8_000_000:
            raise ValueError("ukuran frame tidak wajar")
        data = fp.read(length)
        if len(data) != length:
            raise ConnectionError("frame terpotong")
        return data

    def read(self, timeout=1.0):
        """Frame terbaru yang belum dibaca; (None, 0) jika timeout."""
        with self.cond:
            if not self.cond.wait_for(lambda: self.seq != self.seen, timeout):
                return None, 0.0
            self.seen = self.seq
            return self.frame, self.ts

    def close(self):
        self.running = False
        self.th.join(timeout=2.0)
        if self.cap is not None:
            self.cap.release()
