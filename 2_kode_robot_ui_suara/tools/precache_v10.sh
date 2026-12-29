#!/usr/bin/env bash
cd ~/robot_pemandu_v10
set -a; source config.jetson.env; set +a
export NAV_MODE=ros2 NAV_ROS_ENV=$HOME/robot_env.sh NAV_MAP_YAML=$HOME/explore_ws/src/guide_robot_nav/maps/peta_lab_cam.yaml TESTING=1 LLM_WARMUP=0 SPEECH_PREWARM=0
exec .venv_jetson/bin/python -I tools/precache_v10.py
