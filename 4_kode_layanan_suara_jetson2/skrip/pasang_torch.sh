cd ~/robot_pemandu/suara; rm -f ~/robot_pemandu/log/torch_selesai
python3 -m venv .venv_stt
. .venv_stt/bin/activate
pip install -q -U pip 2>&1 | tail -1
JET=https://pypi.jetson-ai-lab.io/jp6/cu126/+simple
echo "== torch dari indeks Jetson"
pip install --index-url $JET --extra-index-url https://pypi.org/simple "torch==2.10.0" "numpy==1.26.4" 2>&1 | tail -3 | cut -c1-140
echo "== transformers dan pendukung"
pip install -q transformers accelerate soundfile huggingface_hub 2>&1 | tail -2
export LD_LIBRARY_PATH=/usr/local/cuda/lib64:${LD_LIBRARY_PATH:-}
python - <<'PY'
import torch, numpy
print("torch", torch.__version__, "| numpy", numpy.__version__, "| CUDA tersedia:", torch.cuda.is_available())
if torch.cuda.is_available(): print("GPU:", torch.cuda.get_device_name(0), "| memori bebas MB:", torch.cuda.mem_get_info()[0] // 2**20)
PY
touch ~/robot_pemandu/log/torch_selesai
