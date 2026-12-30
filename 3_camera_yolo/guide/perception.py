"""Deteksi + tracking orang (YOLO/ByteTrack), wajah (MediaPipe), head pose, jarak, embedding wajah, ciri tubuh."""
import math
from dataclasses import dataclass

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision

from .body_embed import BodyEmbedder
from .clothing import clothing_descriptor
from .detector import YoloPerson
from .tracker import Tracker as PersonTracker
from .face_embed import FaceEmbedder


@dataclass
class Person:
    track_id: int
    box: tuple                      # x1, y1, x2, y2 (piksel)
    body_emb: np.ndarray | None = None     # embedding Re-ID tubuh (OSNet)
    clothing: dict | None = None           # deskriptor warna+pola atasan/bawahan
    face_emb: np.ndarray | None = None     # embedding wajah (ter-normalisasi)
    has_face: bool = False
    yaw: float = 0.0
    pitch: float = 0.0
    distance_m: float | None = None
    eye_px: float = 0.0
    looking: bool = False
    coasting: bool = False                 # tidak terdeteksi frame ini; kotak hasil prediksi tracker
    gap: int = 0                           # frame hilang sebelum track ini tersambung lagi (>0 = ID mungkin diwarisi orang lain)


_FACE_FIELDS = ("face_emb", "has_face", "yaw", "pitch", "distance_m", "eye_px", "looking")


class Perception:
    def __init__(self, cfg, frame_w, frame_h):
        self.cfg = cfg
        self.frame_h = frame_h
        d, t = cfg["detector"], cfg["tracker"]
        self.detector = YoloPerson(d["model_path"], conf_low=d["conf_low"], iou=d["nms_iou"],
                                   threads=d.get("threads"))
        self.tracker = PersonTracker(conf_high=d["conf"], match_iou=t["match_iou"], min_hits=t["min_hits"],
                                     max_age=t["max_age_frames"], coast_frames=t["coast_frames"])
        self.focal_px = (frame_w / 2) / math.tan(math.radians(cfg["camera"]["hfov_deg"]) / 2)
        f = cfg["face"]
        self.face = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=f["model_path"]),
            running_mode=vision.RunningMode.IMAGE,
            num_faces=1,
            min_face_detection_confidence=0.3,
            min_face_presence_confidence=0.3,
            output_facial_transformation_matrixes=True,
        ))
        self.embedder = FaceEmbedder(f["embed_model_path"])
        self.body_embedder = BodyEmbedder(cfg["body"]["model_path"])
        self._cache = {}        # track_id -> (nomor frame, hasil wajah)
        self._body_cache = {}   # track_id -> (nomor frame, embedding tubuh, pakaian)
        self._n = 0

    def set_frame_size(self, w, h):
        """Fokus (piksel) dihitung dari lebar frame sebenarnya, bukan nilai konfigurasi."""
        self.frame_h = h
        self.focal_px = (w / 2) / math.tan(math.radians(self.cfg["camera"]["hfov_deg"]) / 2)

    def process(self, frame, fresh=True) -> list[Person]:
        """fresh=True: wajah dihitung ulang tiap frame (saat belum terkunci / mencari)."""
        self._n += 1
        f = self.cfg["face"]
        boxes, scores = self.detector.detect(frame)
        people = [Person(track_id=t.track_id, box=t.box, coasting=t.coasting, gap=t.gap)
                  for t in self.tracker.update(boxes, scores)]
        if not people:
            self._gc()
            return []
        # anggaran wajah: orang dengan bbox terbesar (paling dekat) dulu
        by_area = sorted((q for q in people if not q.coasting),
                         key=lambda q: -(q.box[2] - q.box[0]) * (q.box[3] - q.box[1]))
        for q in people:
            if q.coasting:
                self._fallback_distance(q)
        every = 1 if fresh else f["every_n"]
        for rank, p in enumerate(by_area):
            if rank >= f["max_faces"]:
                self._fallback_distance(p)
                continue
            c = self._cache.get(p.track_id)
            if c and self._n - c[0] < every:
                for k in _FACE_FIELDS:
                    setattr(p, k, c[1][k])
                continue
            self._face_info(frame, p)
            self._cache[p.track_id] = (self._n, {k: getattr(p, k) for k in _FACE_FIELDS})
        self._body_info(frame, by_area, every)
        self._gc()
        return people

    def _gc(self):
        for tid in [t for t, (n, _) in self._cache.items() if self._n - n > 90]:
            del self._cache[tid]
        for tid in [t for t, (n, *_) in self._body_cache.items() if self._n - n > 90]:
            del self._body_cache[tid]

    def _body_info(self, frame, by_area, every):
        """Embedding tubuh, satu panggilan batch. Dilewati bila orang tertutup orang lain (ciri tercampur)
        atau terlalu kecil. Cache per track agar hemat saat LOCKED stabil."""
        b = self.cfg["body"]
        todo = []
        for p in by_area[: b["max_bodies"]]:
            c = self._body_cache.get(p.track_id)
            if c and self._n - c[0] < every:
                p.body_emb, p.clothing = c[1], c[2]
                continue
            if p.box[3] - p.box[1] < b["min_h_px"] or any(
                    q is not p and iou(p.box, q.box) > b["occlusion_iou"] for q in by_area):
                p.body_emb, p.clothing = None, None
                self._body_cache[p.track_id] = (self._n, None, None)
                continue
            todo.append(p)
        if todo:
            for p, e in zip(todo, self.body_embedder.embed_batch(frame, [q.box for q in todo])):
                p.body_emb = e
                p.clothing = clothing_descriptor(frame, p.box, self.frame_h)
                self._body_cache[p.track_id] = (self._n, e, p.clothing)

    def _face_info(self, frame, p: Person):
        f, a = self.cfg["face"], self.cfg["attention"]
        x1, y1, x2, y2 = (max(v, 0) for v in p.box)
        crop = frame[y1:y1 + int((y2 - y1) * 0.70), x1:x2]       # wajah di bagian atas bbox (orang dekat: bbox besar)
        if crop.size == 0:
            self._fallback_distance(p)
            return
        rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
        out = self.face.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))
        if not out.face_landmarks:
            self._fallback_distance(p)
            return
        p.has_face = True
        lm = out.face_landmarks[0]
        ch, cw = crop.shape[:2]
        p.eye_px = math.hypot((lm[33].x - lm[263].x) * cw, (lm[33].y - lm[263].y) * ch)
        if p.eye_px > 1:
            p.distance_m = self.focal_px * f["real_eye_corner_dist_m"] / p.eye_px
        m = np.array(out.facial_transformation_matrixes[0])[:3, :3]
        p.yaw = math.degrees(math.atan2(-m[2, 0], math.hypot(m[2, 1], m[2, 2])))
        p.pitch = math.degrees(math.atan2(m[2, 1], m[2, 2]))
        p.looking = abs(p.yaw) <= a["max_yaw_deg"] and abs(p.pitch) <= a["max_pitch_deg"]
        if abs(p.yaw) <= f["embed_max_yaw_deg"] and abs(p.pitch) <= 30 and p.eye_px >= f["embed_min_eye_px"]:
            p.face_emb = self.embedder.embed(crop, FaceEmbedder.five_points(lm, cw, ch))

    def close(self):
        self.face.close()

    def _fallback_distance(self, p: Person):
        """Tanpa wajah: perkirakan dari ukuran badan, kasar."""
        h, w = p.box[3] - p.box[1], p.box[2] - p.box[0]
        if p.box[3] >= self.frame_h - 5 and w > 20:
            p.distance_m = self.focal_px * 0.45 / w      # badan terpotong frame: lebar bahu ±0.45 m
        elif h > 20:
            p.distance_m = self.focal_px * 1.7 / h


def iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0
