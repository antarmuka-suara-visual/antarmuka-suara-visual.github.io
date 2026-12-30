#!/usr/bin/env bash
# Menjalankan UI v9 dengan navigasi NYATA (Nav2 di Jetson). Robot dapat bergerak!
# Prasyarat: robot-hardware & robot-nav aktif, robot sudah dilokalisasi (RViz 2D Pose Estimate),
# config/waypoints_real.json terisi koordinat nyata, e-stop fisik dalam jangkauan.
# Mode simulasi (robot tidak bergerak): NAV_MODE=sim bash run_jetson_nav.sh
set -Eeuo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
export NAV_MODE="${NAV_MODE:-ros2}"
export NAV_ROS_ENV="${NAV_ROS_ENV:-$HOME/robot_env.sh}"
export NAV_PYTHON="${NAV_PYTHON:-/usr/bin/python3}"
[[ -f /home/ros/robot.conf ]] && source /home/ros/robot.conf || true
export NAV_MAP_YAML="${NAV_MAP_YAML:-$HOME/explore_ws/src/guide_robot_nav/maps/${ROBOT_MAP:-labrosdalam}.yaml}"
export NAV_WAYPOINTS="${NAV_WAYPOINTS:-$PWD/config/waypoints_real.json}"
mkdir -p logs
if [[ "$NAV_MODE" == ros2 ]]; then
  [[ -f "$NAV_ROS_ENV" ]] || { echo "NAV_ROS_ENV tidak ada: $NAV_ROS_ENV"; exit 1; }
  echo "NAVIGASI NYATA aktif (peta: $NAV_MAP_YAML). Ctrl+C = batalkan goal & keluar. E-stop fisik tetap siap."
fi
exec bash ./run_jetson.sh "$@" 2>&1 | tee -a "logs/app_$(date +%Y%m%d).log"
