#!/usr/bin/env bash
# Pengambilan data suara Rio (dijalankan di LAPTOP). Navigasi SIMULASI: robot tidak bergerak.
#   tools/record_voice.sh siap      pasang alat ke robot, nyalakan aplikasi mode simulasi
#   tools/record_voice.sh mulai     rekam sesuai formulir (bisa berhenti dan lanjut); hasil disalin ke laptop
#   tools/record_voice.sh selesai   kembalikan aplikasi ke mode navigasi NYATA
#   tools/record_voice.sh pulihkan  kembalikan kode robot seperti sebelum uji
set -euo pipefail
D=$(cd "$(dirname "$0")/.." && pwd); IP=$(cat ~/.cache/robot_ctl_ip); H=ros@$IP; S="ssh -o BatchMode=yes -o ConnectTimeout=8 $H"; APP=robot_pemandu_v10; TAG=bak_sebelum_uji_20261127
$S true 2>/dev/null || { echo "Robot ($IP) tidak terjangkau. Nyalakan Jetson, satukan WiFi, lalu: robot ip"; exit 1; }
tunggu_sim() { $S "cd ~/uji_rio && for i in \$(seq 1 60); do m=\$(timeout 10 python3 -c \"import record as rekam;print(rekam.api('/api/health')['navigation'].get('mode'))\" 2>/dev/null); [ \"\$m\" = sim ] && { echo 'Aplikasi: mode SIMULASI (robot tidak bergerak).'; exit 0; }; sleep 2; done; echo \"GAGAL: aplikasi tidak dalam mode simulasi (mode=\$m)\"; exit 1"; }
case "${1:-}" in
  siap)
    $S "mkdir -p ~/uji_rio; cd ~/$APP; for f in src/nav_controller.py src/mic.py ui/nav_map.js; do [ -f \$f.$TAG ] || cp \$f \$f.$TAG; done"
    scp -q -o BatchMode=yes "$D"/tools/robot/src/{nav_controller.py,mic.py,sim_path.py} $H:$APP/src/
    scp -q -o BatchMode=yes "$D"/tools/robot/ui/nav_map.js $H:$APP/ui/
    scp -q -o BatchMode=yes "$D"/tools/robot/record.py "$D"/formulir/1_suara.csv $H:uji_rio/
    $S "cd ~/$APP && bash kiosk_robot.sh stop >/dev/null 2>&1; pkill -TERM -f '[R]obot_Pemandu_v9.py'; sleep 5; pkill -KILL -f '[R]obot_Pemandu_v9.py'; sleep 1; rm -f /tmp/tela_rekam; NAV_MODE=sim bash kiosk_robot.sh start | tail -1"
    tunggu_sim ;;
  mulai)
    tunggu_sim
    ssh -t $H "cd ~/uji_rio && python3 record.py" || true
    mkdir -p "$D/data/mentah" && rsync -a -e "ssh -o BatchMode=yes" $H:uji_rio/hasil/ "$D/data/mentah/suara/" && echo "Hasil disalin ke $D/data/mentah/suara/"
    scp -q -o BatchMode=yes $H:$APP/logs/app_$(date +%Y%m%d).log "$D/data/mentah/suara/" || true ;;
  selesai)
    $S "cd ~/$APP && rm -f /tmp/tela_rekam; bash kiosk_robot.sh stop >/dev/null 2>&1; pkill -TERM -f '[R]obot_Pemandu_v9.py'; sleep 5; pkill -KILL -f '[R]obot_Pemandu_v9.py'; sleep 1; NAV_MODE=ros2 bash kiosk_robot.sh start | tail -1"
    echo "Aplikasi kembali ke mode NYATA. Periksa: robot status" ;;
  pulihkan)
    $S "cd ~/$APP && for f in src/nav_controller.py src/mic.py ui/nav_map.js; do [ -f \$f.$TAG ] && cp \$f.$TAG \$f; done; rm -f src/sim_path.py /tmp/tela_rekam; echo kode dipulihkan; echo 'Jalankan: robot ulang'" ;;
  *) sed -n 2,6p "$0" ;;
esac
