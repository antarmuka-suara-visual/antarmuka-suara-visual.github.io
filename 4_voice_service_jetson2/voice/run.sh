#!/usr/bin/env bash
# Menjalankan layanan suara (pustaka CUDA dari paket pip nvidia-* ditambahkan ke LD_LIBRARY_PATH).
cd "$(dirname "$0")"
SP=$(.venv/bin/python -c 'import site;print(site.getsitepackages()[0])')
for d in "$SP"/nvidia/*/lib; do LD_LIBRARY_PATH="$d:${LD_LIBRARY_PATH:-}"; done
export LD_LIBRARY_PATH
export ROBOT_PRESENCE_SECRET_FILE="${ROBOT_PRESENCE_SECRET_FILE:-$HOME/.robot_presence_secret}"
exec .venv/bin/python -u service.py
