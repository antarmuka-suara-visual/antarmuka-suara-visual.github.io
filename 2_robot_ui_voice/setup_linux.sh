#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

echo "=========================================================="
echo "  Setup Robot Pemandu v9 Supertonic TTS untuk Linux"
echo "=========================================================="

# 1. Update & instal dependensi sistem Linux
echo "[1/4] Menginstal dependensi sistem (audio, portaudio, ffmpeg)..."
if command -v apt >/dev/null 2>&1; then
    sudo apt update
    sudo apt install -y python3-pip python3-venv ffmpeg libportaudio2 alsa-utils pulseaudio-utils
elif command -v dnf >/dev/null 2>&1; then
    sudo dnf install -y python3-pip ffmpeg portaudio alsa-utils pulseaudio-utils
fi

# 2. Buat virtual environment
echo "[2/4] Menyiapkan Python virtual environment (.venv)..."
if [ ! -d ".venv" ]; then
    python3 -m venv .venv
fi
source .venv/bin/activate

# 3. Instal modul Python
echo "[3/4] Menginstal modul Python (supertonic, faster-whisper, onnxruntime)..."
pip install --upgrade pip
pip install -r requirements_v9.txt

# 4. Verifikasi tes unit
echo "[4/4] Menjalankan tes integrasi..."
python -m unittest discover -s tests -p "test_*.py"

echo "=========================================================="
echo "  ✓ Setup Berhasil! Silakan jalankan: bash run_linux.sh"
echo "=========================================================="
