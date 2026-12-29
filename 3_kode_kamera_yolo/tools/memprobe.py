import os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
def rss():
    for l in open("/proc/self/status"):
        if l.startswith("VmRSS"): return int(l.split()[1]) / 1024
print(f"awal                      {rss():6.0f} MB")
import numpy as np, cv2
print(f"+ numpy/cv2               {rss():6.0f} MB")
import onnxruntime as ort
print(f"+ onnxruntime             {rss():6.0f} MB")
import mediapipe
print(f"+ import mediapipe        {rss():6.0f} MB")
from guide.detector import YoloPerson
d = YoloPerson("models/yolo11n_640.onnx"); d.detect(np.zeros((720, 1280, 3), np.uint8))
print(f"+ YOLO ({d.provider[:4]})   {rss():6.0f} MB")
from guide.face_embed import FaceEmbedder
f = FaceEmbedder("models/w600k_mbf.onnx")
print(f"+ ArcFace                 {rss():6.0f} MB")
from guide.body_embed import BodyEmbedder
b = BodyEmbedder("models/osnet_ain_x0_5.onnx"); b.embed_batch(np.zeros((720, 1280, 3), np.uint8), [(100, 50, 400, 700)])
print(f"+ OSNet                   {rss():6.0f} MB")
from mediapipe.tasks import python as P
from mediapipe.tasks.python import vision as V
fl = V.FaceLandmarker.create_from_options(V.FaceLandmarkerOptions(base_options=P.BaseOptions(model_asset_path="models/face_landmarker.task"), num_faces=1))
print(f"+ FaceLandmarker          {rss():6.0f} MB")
