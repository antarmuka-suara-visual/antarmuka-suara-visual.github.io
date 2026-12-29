#!/usr/bin/env bash
# Kembalikan pengaturan keselamatan ke ASLI sebelum 28 Okt (radius robot 0.27, zona STOP +-0.28).
# Pakai: bash kembalikan_celah_sempit.sh   lalu lokalisasi ulang (RViz 2D Pose Estimate atau lokalisasi.sh terapkan ...)
set -Eeo pipefail
C=$HOME/explore_ws/src/guide_robot_nav/config
cp "$C/nav2_real_params.yaml.bak_sebelum_radius024_20261028" "$C/nav2_real_params.yaml"
cp "$C/collision_monitor.yaml.bak_sebelum_celah_sempit_20261028" "$C/collision_monitor.yaml"
source "$HOME/robot_env.sh"
timeout 15 ros2 param set /collision_monitor PolygonStop.points "[0.45, 0.28, 0.45, -0.28, 0.15, -0.28, 0.15, 0.28]" || true
echo "Berkas dikembalikan: robot_radius 0.27, zona STOP +-0.28. Menyalakan ulang Nav2..."
"$HOME/robot.sh" nav
echo "SELESAI. AMCL akan kembali ke pose awal; set posisi robot lagi (RViz 2D Pose Estimate) sebelum navigasi."
