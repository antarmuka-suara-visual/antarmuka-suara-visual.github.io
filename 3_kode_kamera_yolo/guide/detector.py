"""Detektor orang YOLO (ONNX Runtime, tanpa PyTorch). Ukuran masukan dibaca dari modelnya."""
import cv2
import numpy as np

from .ortutil import session


class YoloPerson:
    def __init__(self, path, conf_low=0.15, iou=0.5, threads=None):
        self.sess = session(path, threads=threads)
        inp = self.sess.get_inputs()[0]
        self.name, self.size = inp.name, int(inp.shape[2])
        self.conf_low, self.iou = conf_low, iou
        self.provider = self.sess.get_providers()[0]
        self._canvas = np.full((self.size, self.size, 3), 114, np.uint8)

    def detect(self, frame):
        """Return (boxes Nx4 xyxy piksel frame, skor N) untuk kelas 'person', skor >= conf_low, sudah NMS."""
        h, w = frame.shape[:2]
        s = self.size
        scale = min(s / h, s / w)
        nw, nh = int(round(w * scale)), int(round(h * scale))
        left, top = (s - nw) // 2, (s - nh) // 2
        canvas = self._canvas
        canvas[:] = 114
        canvas[top:top + nh, left:left + nw] = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LINEAR)
        blob = np.ascontiguousarray(canvas[:, :, ::-1].transpose(2, 0, 1)[None], dtype=np.float32) / 255.0
        out = self.sess.run(None, {self.name: blob})[0][0].T          # (N, 84): cx cy w h + 80 skor kelas
        sc = out[:, 4]                                                # kelas 0 = person
        keep = sc >= self.conf_low
        if not keep.any():
            return np.zeros((0, 4), np.float32), np.zeros((0,), np.float32)
        o, sc = out[keep], sc[keep]
        x1 = (o[:, 0] - o[:, 2] / 2 - left) / scale
        y1 = (o[:, 1] - o[:, 3] / 2 - top) / scale
        x2 = (o[:, 0] + o[:, 2] / 2 - left) / scale
        y2 = (o[:, 1] + o[:, 3] / 2 - top) / scale
        boxes = np.stack([np.clip(x1, 0, w - 1), np.clip(y1, 0, h - 1),
                          np.clip(x2, 0, w - 1), np.clip(y2, 0, h - 1)], 1).astype(np.float32)
        wh = np.stack([boxes[:, 0], boxes[:, 1], boxes[:, 2] - boxes[:, 0], boxes[:, 3] - boxes[:, 1]], 1)
        idx = cv2.dnn.NMSBoxes(wh.tolist(), sc.tolist(), self.conf_low, self.iou)
        idx = np.array(idx).reshape(-1).astype(int)
        return boxes[idx], sc[idx].astype(np.float32)
