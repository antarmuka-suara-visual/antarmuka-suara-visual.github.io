#!/usr/bin/env bash
# Cek semua tujuan tanpa menggerakkan robot (titik berhenti + rencana jalur DBL-GNG). Pakai: bash cek_tujuan.sh
set -Eeo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
source "${NAV_ROS_ENV:-$HOME/robot_env.sh}"
exec /usr/bin/python3 tools/cek_tujuan.py "$@"
