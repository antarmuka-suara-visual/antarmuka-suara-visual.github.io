#!/usr/bin/env bash
# Menjalankan UI v9 (animasi v3.6 + suara Supertonic) di Jetson. Server HANYA di 127.0.0.1 (robot tidak bisa disuruh dari jaringan).
set -Eeuo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
[[ -f config.jetson.env && -x .venv_jetson/bin/python ]] || { echo 'Environment .venv_jetson / config.jetson.env belum ada.'; exit 1; }
source .venv_jetson/bin/activate
set -a
source config.jetson.env
set +a
[[ -d "$WHISPER_MODEL" ]] || { echo "Model Whisper tidak ditemukan: $WHISPER_MODEL"; exit 1; }
mkdir -p logs audio
export OLLAMA_HOST=127.0.0.1:11434
if ! curl -fsS --max-time 2 http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
  nohup ollama serve > logs/ollama_jetson.log 2>&1 &
  for ((i=0;i<30;i++)); do
    curl -fsS --max-time 2 http://127.0.0.1:11434/api/tags >/dev/null 2>&1 && break
    sleep 1
  done
fi
exec python Robot_Pemandu_v9.py --host 127.0.0.1 "$@"
