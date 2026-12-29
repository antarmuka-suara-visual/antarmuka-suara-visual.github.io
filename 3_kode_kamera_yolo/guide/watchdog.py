"""Penjaga kemacetan: bila proses tidak 'menendang' penjaga dalam `limit_s`, panggil on_trip (bawaan: keluar dengan kode 77 agar
systemd memulai ulang). Perlu karena systemd hanya me-restart proses yang KELUAR, bukan yang menggantung."""
import os
import threading
import time


class Watchdog:
    def __init__(self, limit_s, name="proses", on_trip=None, log=print):
        self.limit, self.name, self.log = limit_s, name, log
        self.on_trip = on_trip or (lambda: os._exit(77))
        self.last = time.time()
        self.paused = False
        self._stop = threading.Event()
        self.th = threading.Thread(target=self._loop, daemon=True)
        self.th.start()

    def kick(self):
        self.last = time.time()

    def _loop(self):
        while not self._stop.wait(min(1.0, self.limit / 4)):
            if not self.paused and time.time() - self.last > self.limit:
                self.log(f"[watchdog] {self.name} macet {time.time() - self.last:.0f} dtk (batas {self.limit:.0f}): keluar agar dimulai ulang")
                self.on_trip()
                return

    def stop(self):
        self._stop.set()
