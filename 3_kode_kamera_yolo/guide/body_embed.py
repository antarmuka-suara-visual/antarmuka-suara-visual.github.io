"""Embedding tubuh (Re-ID) OSNet-AIN lewat ONNX Runtime: input RGB 256x128, normalisasi ImageNet, keluaran 512-d."""
import cv2
import numpy as np
from .ortutil import session

_MEAN = np.array((0.485, 0.456, 0.406), dtype=np.float32)
_STD = np.array((0.229, 0.224, 0.225), dtype=np.float32)


class BodyEmbedder:
    def __init__(self, path):
        self.sess = session(path)
        self.inp = self.sess.get_inputs()[0].name

    def embed_batch(self, frame_bgr, boxes):
        """boxes: daftar (x1,y1,x2,y2). Return daftar embedding ter-normalisasi (None jika crop tidak valid)."""
        h, w = frame_bgr.shape[:2]
        crops, idx = [], []
        for i, (x1, y1, x2, y2) in enumerate(boxes):
            x1, y1, x2, y2 = max(x1, 0), max(y1, 0), min(x2, w), min(y2, h)
            if x2 - x1 < 16 or y2 - y1 < 32:
                continue
            c = cv2.resize(frame_bgr[y1:y2, x1:x2], (128, 256), interpolation=cv2.INTER_LINEAR)
            c = cv2.cvtColor(c, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
            crops.append(((c - _MEAN) / _STD).transpose(2, 0, 1))
            idx.append(i)
        out = [None] * len(boxes)
        if not crops:
            return out
        embs = self.sess.run(None, {self.inp: np.stack(crops)})[0]
        embs = embs / np.maximum(np.linalg.norm(embs, axis=1, keepdims=True), 1e-9)
        for i, e in zip(idx, embs):
            out[i] = e.astype(np.float32)
        return out
