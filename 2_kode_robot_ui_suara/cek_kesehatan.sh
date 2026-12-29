#!/usr/bin/env bash
# Pemeriksa kesehatan robot (hanya membaca). Pakai: bash cek_kesehatan.sh
set -Eo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
[[ -f /home/ros/robot.conf ]] && source /home/ros/robot.conf || true
source "${NAV_ROS_ENV:-$HOME/robot_env.sh}"
exec /usr/bin/python3 tools/cek_kesehatan.py "$@"
