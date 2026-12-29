#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

# Aktifkan virtual environment jika ada
if [ -f ".venv/bin/activate" ]; then
    source .venv/bin/activate
elif [ -f "$HOME/robot_pemandu_ta/.venv/bin/activate" ]; then
    source "$HOME/robot_pemandu_ta/.venv/bin/activate"
fi

echo "=========================================================="
echo "  Menjalankan Robot Pemandu v9 (Supertonic TTS)"
echo "=========================================================="
echo "Membuka server di port 8000..."
exec python3 Robot_Pemandu_v9.py "$@"
