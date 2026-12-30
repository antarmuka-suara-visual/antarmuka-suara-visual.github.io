#!/usr/bin/env bash
# Cek semua tujuan tanpa menggerakkan robot (titik berhenti + rencana jalur DBL-GNG). Pakai: bash check_goals.sh
set -Eeo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
source "${NAV_ROS_ENV:-$HOME/robot_env.sh}"
exec /usr/bin/python3 tools/check_goals.py "$@"
