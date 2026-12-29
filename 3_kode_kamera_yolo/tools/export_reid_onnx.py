"""Ekspor OSNet-AIN (Torchreid, MIT, port LibreYOLO) ke ONNX. Dijalankan SEKALI di venv terpisah:
  pip install libreyolo onnx && python export_reid_onnx.py osnet_ain_x0_5 ../models/osnet_ain_x0_5.onnx
Runtime utama hanya butuh onnxruntime."""
import sys

import numpy as np
import torch
from libreyolo.tracking.reid import OSNetEmbedder

variant = sys.argv[1] if len(sys.argv) > 1 else "osnet_ain_x0_5"
out = sys.argv[2] if len(sys.argv) > 2 else f"{variant}.onnx"
emb = OSNetEmbedder(variant=variant, device="cpu")
x = torch.randn(2, 3, 256, 128)
torch.onnx.export(emb.model, x, out, input_names=["input"], output_names=["emb"],
                  dynamic_axes={"input": {0: "n"}, "emb": {0: "n"}}, opset_version=17)
import onnxruntime as ort
s = ort.InferenceSession(out, providers=["CPUExecutionProvider"])
a = s.run(None, {"input": x.numpy()})[0]
with torch.no_grad():
    b = emb.model(x).numpy()
import onnx
m = onnx.load(out, load_external_data=True)
onnx.save_model(m, out, save_as_external_data=False)   # satu file saja
print("selisih maks ONNX vs torch:", float(np.abs(a - b).max()), "dim", a.shape)
