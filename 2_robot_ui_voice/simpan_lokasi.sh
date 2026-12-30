#!/usr/bin/env bash
# Simpan lokasi tujuan nyata. Contoh: bash simpan_lokasi.sh simpan wp_lobi | bash simpan_lokasi.sh list
set -Eeo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
[[ -f /home/ros/robot.conf ]] && source /home/ros/robot.conf || true
export NAV_MAP_YAML="${NAV_MAP_YAML:-$HOME/explore_ws/src/guide_robot_nav/maps/${ROBOT_MAP:-labrosdalam}.yaml}"
source "${NAV_ROS_ENV:-$HOME/robot_env.sh}"
exec /usr/bin/python3 tools/simpan_lokasi.py "$@"
