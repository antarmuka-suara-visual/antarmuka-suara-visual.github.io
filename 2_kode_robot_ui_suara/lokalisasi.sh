#!/usr/bin/env bash
# Lokalisasi otomatis robot di peta Nav2 aktif. Pakai: bash lokalisasi.sh cek | terapkan [--x X --y Y --yaw YAW]
set -Eeo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
[[ -f /home/ros/robot.conf ]] && source /home/ros/robot.conf || true
export NAV_MAP_YAML="${NAV_MAP_YAML:-$HOME/explore_ws/src/guide_robot_nav/maps/${ROBOT_MAP:-labrosdalam}.yaml}"
source "${NAV_ROS_ENV:-$HOME/robot_env.sh}"
exec /usr/bin/python3 tools/lokalisasi_otomatis.py "$@"
