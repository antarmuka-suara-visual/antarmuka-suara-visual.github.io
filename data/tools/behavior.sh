#!/usr/bin/env bash
# Rekam satu perjalanan (laptop). TIDAK mengirim tujuan.   tools/behavior.sh mulai <nama> | stop | olah <nama>
set -euo pipefail
D=$(cd "$(dirname "$0")/.." && pwd); H=ros@$(cat ~/.cache/robot_ctl_ip); S="ssh -o BatchMode=yes $H"; M="$D/data/mentah/perilaku"; PY=$HOME/kamera_pemandu/.venv/bin/python
case "${1:-}" in
  mulai) N=$2; O="$M/$N"; [ -e "$O/meta.json" ] && { echo "sudah ada: $O"; exit 1; }; mkdir -p "$O"
    scp -q -o BatchMode=yes "$D"/tools/behavior/record_robot.py $H:uji_rio/
    a=$(date +%s.%N); r=$($S date +%s.%N); b=$(date +%s.%N); python3 -c "import json;print(json.dumps({'nama':'$N','jam_robot_dikurangi_laptop_s':round($r-($a+$b)/2,3)}))" > "$O/meta.json"
    $S "source ~/robot_env.sh 2>/dev/null; cd ~/uji_rio && rm -rf perilaku/$N && (nohup python3 -u record_robot.py perilaku/$N > record_robot.log 2>&1 &)"
    (PYTHONDONTWRITEBYTECODE=1 nohup $PY "$D/tools/behavior/record_video.py" "$O" > "$O/record_video.log" 2>&1 &)
    echo "$N" > "$M/aktif"
    for i in $(seq 1 40); do sleep 1; [ -s "$O/kamera_mentah.mp4" ] && $S "[ \$(wc -l < uji_rio/perilaku/$N/robot.csv 2>/dev/null || echo 0) -gt 3 ]" && { echo "MEREKAM: $N"; exit 0; }; done
    echo "GAGAL mulai. Log:"; tail -3 "$O/record_video.log"; $S "tail -3 uji_rio/record_robot.log"; exit 1 ;;
  stop) N=$(cat "$M/aktif"); O="$M/$N"; touch "$O/stop"; $S "touch uji_rio/perilaku/$N/stop"; sleep 4
    rsync -a -e "ssh -o BatchMode=yes" $H:uji_rio/perilaku/$N/ "$O/"
    ssh -o BatchMode=yes -J $H ros2@192.168.77.2 "journalctl -u guide-camera --since '-30 min' --no-pager" > "$O/log_kamera_jetson2.txt" || true
    ls "$O" ;;
  olah) PYTHONPATH= $PY "$D/tools/behavior/analyze_behavior.py" "$M/$2" ;;
  *) sed -n 2p "$0" ;;
esac
