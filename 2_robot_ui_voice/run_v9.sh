#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ -f .venv/bin/activate ]]; then
  source .venv/bin/activate
elif [[ -f "$HOME/robot_pemandu_ta/.venv/bin/activate" ]]; then
  source "$HOME/robot_pemandu_ta/.venv/bin/activate"
fi
# config.env berupa shell lokal, tidak pernah ditimpa installer.
if [[ -f config.env ]]; then
  set -a; source config.env; set +a
elif [[ -f "$HOME/robot_pemandu_ta_v8_nav_otomatis/config.env" ]]; then
  echo "Memakai konfigurasi TTS/model dari versi sebelumnya."
  set -a; source "$HOME/robot_pemandu_ta_v8_nav_otomatis/config.env"; set +a
fi
mkdir -p logs audio
OLLAMA_URL="${OLLAMA_URL:-http://127.0.0.1:11434/api/chat}"
if command -v ollama >/dev/null 2>&1; then
  if ! curl -fsS --max-time 1 "${OLLAMA_URL%/api/chat}/api/tags" >/dev/null 2>&1; then
    if [[ -z "${OLLAMA_URL:-}" || "${OLLAMA_URL}" == "http://127.0.0.1:11434/api/chat" ]]; then
      if ! curl -fsS --max-time 1 http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
        nohup ollama serve > logs/ollama-v9.log 2>&1 &
        sleep 2
      fi
    fi
  fi
fi
exec python Robot_Pemandu_v9.py "$@"
