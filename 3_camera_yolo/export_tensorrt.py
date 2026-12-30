"""Jalankan SEKALI di Jetson (engine TensorRT spesifik per perangkat): python export_tensorrt.py
Lalu ubah detector.model di config.yaml menjadi yolo11n.engine."""
import yaml
from ultralytics import YOLO

cfg = yaml.safe_load(open("config.yaml"))
d = cfg["detector"]
path = YOLO(d["model"].replace(".engine", ".pt")).export(format="engine", half=True, imgsz=d["imgsz"], device=0)
print("Engine:", path)
