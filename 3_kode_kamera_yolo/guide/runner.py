"""Satu pintu untuk kamera + persepsi + state machine. Dipakai main.py (GUI), service.py dan node ROS 2."""
import time

from .camera import Camera
from .perception import Perception
from .state_machine import LOCKED, Tracker


class GuideRunner:
    def __init__(self, cfg, on_event=print):
        c = cfg["camera"]
        self.cam = Camera(c)                                   # tidak melempar error bila kamera belum ada
        self.perception = Perception(cfg, c["width"], c["height"])
        self.tracker = Tracker(cfg, on_event)
        self.fps, self._t = 0.0, time.time()
        self._size = (c["width"], c["height"])

    @property
    def camera_ok(self):
        return self.cam.ok

    def step(self):
        """Proses satu frame terbaru. Return (frame, people, state) atau None jika kamera timeout."""
        frame, ts = self.cam.read()
        if frame is None:
            return None
        h, w = frame.shape[:2]
        if (w, h) != self._size:
            self._size = (w, h)
            self.perception.set_frame_size(w, h)
        # saat LOCKED stabil wajah boleh dilewati sebagian; selain itu hitung penuh agar cepat menemukan
        people = self.perception.process(frame, fresh=self.tracker.state != LOCKED)
        state = self.tracker.update(people, now=ts)
        now = time.time()
        self.fps = 0.9 * self.fps + 0.1 / max(now - self._t, 1e-6)
        self._t = now
        return frame, people, state

    def close(self):
        self.cam.close()
        self.perception.close()
