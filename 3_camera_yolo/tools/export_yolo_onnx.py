"""Ekspor YOLO ke ONNX (butuh ultralytics, hanya di laptop). Dijalankan SEKALI:
  python tools/export_yolo_onnx.py yolo11n.pt 640 models/yolo11n_640.onnx
Runtime (laptop & Jetson) hanya memakai onnxruntime, tanpa PyTorch."""
import shutil
import sys

from ultralytics import YOLO

weights = sys.argv[1] if len(sys.argv) > 1 else "yolo11n.pt"
imgsz = int(sys.argv[2]) if len(sys.argv) > 2 else 640
out = sys.argv[3] if len(sys.argv) > 3 else f"models/yolo11n_{imgsz}.onnx"
path = YOLO(weights).export(format="onnx", imgsz=imgsz, opset=12, simplify=False, dynamic=False, half=False)
shutil.move(path, out)
print("ONNX:", out)
