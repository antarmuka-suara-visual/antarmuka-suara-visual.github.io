#!/usr/bin/env bash
# Pasang integrasi kamera ke robot. TIDAK menyalakan ulang aplikasi/Nav2 dan TIDAK membuka kamera.
#   bash tools/deploy_jetson.sh            pasang (menolak bila berkas robot berubah di luar sepengetahuan skrip)
#   FORCE=1 bash tools/deploy_jetson.sh    paksa timpa
set -Eeuo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
DEV=${DEV_V10:-$HOME/robot_pemandu_v10_dev}
JIP=${ROBOT_IP:-$(bash "$HOME/robot_pemandu_ctl.sh" ip)}
R="ros@$JIP"; SO=(-o BatchMode=yes -o ConnectTimeout=8)
RS() { ssh "${SO[@]}" "$R" "$@"; }
say() { printf '%s\n' "$*"; }
FILES=(src/v8_backend.py Robot_Pemandu_v9.py tools/cek_kesehatan.py robot_remote.sh config.jetson.env)
say "robot: $JIP"

# 1. keamanan: berkas di robot harus sama dengan yang saya tarik (baseline) atau hasil pemasangan sebelumnya
LAST="$HERE/deploy/last_deployed.sha256"
cur=$(RS "cd ~/robot_pemandu_v10 && sha256sum ${FILES[*]}")
ok=1
for f in "${FILES[@]}"; do
  c=$(grep " $f\$" <<<"$cur" | cut -d' ' -f1)
  b=$(grep " $f\$" "$HERE/deploy/baseline.sha256" | cut -d' ' -f1)
  l=$( [[ -f $LAST ]] && grep " $f\$" "$LAST" | cut -d' ' -f1 || true)
  if [[ $c != "$b" && $c != "$l" ]]; then say "BERUBAH di robot (bukan baseline/pemasangan sebelumnya): $f"; ok=0; fi
done
[[ $ok == 1 || ${FORCE:-0} == 1 ]] || { say "DIBATALKAN: tarik ulang dulu berkas robot ke $DEV (rsync) lalu gabungkan perubahan. (FORCE=1 untuk menimpa)"; exit 1; }

# 2. rahasia bersama (laptop <-> robot), izin 600
[[ -f ~/.robot_presence_secret ]] || (cd "$HERE" && ./.venv/bin/python tools/secret.py)
chmod 600 ~/.robot_presence_secret
l=$(sha256sum ~/.robot_presence_secret | cut -d' ' -f1)
r=$(RS 'sha256sum ~/.robot_presence_secret 2>/dev/null' | cut -d' ' -f1 || true)
if [[ $l != "$r" ]]; then scp -q "${SO[@]}" ~/.robot_presence_secret "$R:.robot_presence_secret"; RS 'chmod 600 ~/.robot_presence_secret'; say "rahasia bersama dipasang di robot"; fi

# 3. cadangan satu kali, lalu salin
RS "cd ~/robot_pemandu_v10 && for f in ${FILES[*]}; do [ -f \$f.bak_sebelum_kamera ] || cp -p \$f \$f.bak_sebelum_kamera; done"
rsync -az "$DEV/src/presence.py" "$DEV/src/v8_backend.py" "$R:robot_pemandu_v10/src/"
rsync -az "$DEV/Robot_Pemandu_v9.py" "$DEV/robot_remote.sh" "$DEV/config.jetson.env" "$R:robot_pemandu_v10/"
rsync -az "$DEV/ui/presence.js" "$R:robot_pemandu_v10/ui/"
rsync -az "$DEV/tools/cek_kesehatan.py" "$R:robot_pemandu_v10/tools/"
rsync -az "$DEV/tests/test_presence.py" "$R:robot_pemandu_v10/tests/"
RS 'mkdir -p ~/robot_pemandu_v10/kamera ~/.config/systemd/user'
rsync -az "$HERE/camera_stream.py" "$R:robot_pemandu_v10/kamera/"
rsync -az "$HERE/deploy/robot-kamera.service" "$R:.config/systemd/user/"
RS 'export XDG_RUNTIME_DIR=/run/user/$(id -u); systemctl --user daemon-reload; cd ~/robot_pemandu_v10 && python3 -m py_compile src/presence.py src/v8_backend.py Robot_Pemandu_v9.py tools/cek_kesehatan.py kamera/camera_stream.py && bash -n robot_remote.sh && echo "sintaks di robot OK"'
RS "cd ~/robot_pemandu_v10 && sha256sum ${FILES[*]}" > "$LAST"

# 4. laptop: unit layanan kamera
mkdir -p ~/.config/systemd/user
cp "$HERE/deploy/kamera-pemandu.service" ~/.config/systemd/user/
systemctl --user daemon-reload
say "SELESAI. Aplikasi robot BELUM dimulai ulang (perlu: robot ulang) dan kamera BELUM dibuka (perlu: robot kamera nyala)."
