"""Face embedding ArcFace (MobileFaceNet, 512-d) lewat ONNX Runtime; align dari 5 landmark MediaPipe."""
import cv2
import numpy as np
from .ortutil import session

# template ArcFace 112x112: mata kiri(gambar), mata kanan, hidung, mulut kiri, mulut kanan
_TEMPLATE = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
                      [41.5493, 92.3655], [70.7299, 92.2041]], dtype=np.float32)


class FaceEmbedder:
    def __init__(self, path):
        self.sess = session(path)
        self.inp = self.sess.get_inputs()[0].name

    @staticmethod
    def five_points(lm, w, h):
        """lm = landmark MediaPipe (ternormalisasi) → 5 titik piksel."""
        def pt(i):
            return np.array([lm[i].x * w, lm[i].y * h], dtype=np.float32)
        return np.stack([(pt(33) + pt(133)) / 2, (pt(362) + pt(263)) / 2, pt(1), pt(61), pt(291)])

    def embed(self, img_bgr, pts5):
        M, _ = cv2.estimateAffinePartial2D(pts5, _TEMPLATE, method=cv2.LMEDS)
        if M is None:
            return None
        face = cv2.warpAffine(img_bgr, M, (112, 112), borderValue=0)
        blob = cv2.dnn.blobFromImage(face, 1 / 127.5, (112, 112), (127.5, 127.5, 127.5), swapRB=True)
        v = self.sess.run(None, {self.inp: blob})[0][0]
        n = np.linalg.norm(v)
        return (v / n).astype(np.float32) if n > 0 else None
