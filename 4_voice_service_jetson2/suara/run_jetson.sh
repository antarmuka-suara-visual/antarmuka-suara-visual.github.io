#!/usr/bin/env bash
# Layanan suara Jetson 2: STT (PyTorch GPU) + TTS (onnxruntime GPU) dalam satu proses, venv .venv_stt.
cd "$(dirname "$0")"
# Hanya libcudss dari pip; cuBLAS/cuDNN dari CUDA sistem JetPack (cuBLAS pip bentrok -> CUBLAS_STATUS_ALLOC_FAILED)
D=$(dirname "$(find "$PWD/.venv_stt" -name libcudss.so.0 | head -1)")
export LD_LIBRARY_PATH="$D:/usr/local/cuda/lib64:${LD_LIBRARY_PATH:-}"
export ROBOT_PRESENCE_SECRET_FILE="${ROBOT_PRESENCE_SECRET_FILE:-$HOME/.robot_presence_secret}"
export HF_HUB_DISABLE_PROGRESS_BARS=1 TOKENIZERS_PARALLELISM=false
export MALLOC_ARENA_MAX=2
exec .venv_stt/bin/python -u service_jetson.py
