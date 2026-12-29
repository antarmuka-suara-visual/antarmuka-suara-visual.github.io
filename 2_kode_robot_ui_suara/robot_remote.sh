#!/usr/bin/env bash
# Orkestrasi robot pemandu di Jetson (dipanggil oleh perintah `robot` di laptop). Pakai: bash robot_remote.sh <nyala|berhenti|status|ganti-peta NAMA|lokalisasi ...>
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
BASE=$PWD
export XDG_RUNTIME_DIR=/run/user/$(id -u)
export DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus
SC="systemctl --user"
say() { printf '%s\n' "$*"; }

app_pids() { ps -eo pid,args | grep -E "python Robot_Pemandu_v9.py|bash run_jetson_nav.sh|bash ./run_jetson.sh" | grep -v grep | awk '{print $1}' | tr '\n' ' '; }

api() {  # api GET/POST jalur [json]  -> cetak JSON; gagal -> kosong
  "$BASE/.venv_jetson/bin/python" -I - "$@" <<'PY' 2>/dev/null
import json, re, sys, urllib.request
method, path = sys.argv[1], sys.argv[2]
body = sys.argv[3] if len(sys.argv) > 3 else None
b = 'http://127.0.0.1:8765'
tok = re.search(r'X-Robot-Token.:"([^"]+)"', urllib.request.urlopen(b + '/', timeout=4).read().decode()).group(1)
req = urllib.request.Request(b + path, data=None if method == 'GET' else (body or '{}').encode(),
                             headers={'X-Robot-Token': tok, 'Content-Type': 'application/json'})
print(json.dumps(json.load(urllib.request.urlopen(req, timeout=10))))
PY
}

trip_status() { api GET /api/navigation | python3 -c 'import sys,json; print(json.load(sys.stdin).get("status",""))' 2>/dev/null; }

ros_ready() {  # Nav2 aktif? (daemon ros2 direset dulu: sering rusak setelah Nav2 dinyalakan ulang)
  source "$HOME/robot_env.sh" 2>/dev/null
  timeout 12 ros2 lifecycle get /bt_navigator 2>&1 | grep -q 'active \['
}

wait_nav() {
  source "$HOME/robot_env.sh" 2>/dev/null
  ros2 daemon stop >/dev/null 2>&1; sleep 1
  for _ in $(seq 1 60); do ros_ready && return 0; sleep 4; done
  return 1
}

stop_app() {
  bash kiosk_robot.sh stop >/dev/null 2>&1
  local p; p=$(app_pids)
  [[ -n $p ]] && { kill -INT $p 2>/dev/null; sleep 5; kill -TERM $(app_pids) 2>/dev/null; sleep 1; }
  return 0
}

start_app() {
  NAV_MODE=${NAV_MODE:-ros2} bash kiosk_robot.sh start | tail -1
  for _ in $(seq 1 120); do grep -q 'Suara siap' /tmp/robot_kiosk/app.out 2>/dev/null && break; sleep 2; done
  for _ in $(seq 1 30); do bash kiosk_robot.sh status | grep -q 'firefox  : aktif' && break; sleep 1; done
  sleep 6
}

summary() {
  bash cek_kesehatan.sh 2>&1 | grep -E '^\[(WARN|FAIL)\]|^RINGKASAN|^SIAP|^BELUM|lokalisasi:|tujuan siap|peta titik'
}

kamera_status() {
  if $SC is-active --quiet robot-kamera.service 2>/dev/null; then say "pengalir video : layanan aktif"; else say "pengalir video : layanan TIDAK aktif"; fi
  curl -s -m 3 http://127.0.0.1:8767/health 2>/dev/null | python3 -c 'import sys,json
try:
    d=json.load(sys.stdin); print("   camera_ok=%s fps=%s klien=%s jpeg_mentah=%s menyerah=%s perangkat=%s" % (d["camera_ok"], d["fps"], d["clients"], d["raw_jpeg"], d["gave_up"], d["device"]))
except Exception: print("   (tidak ada jawaban dari pengalir)")'
  curl -s -m 3 http://127.0.0.1:8766/presence/health 2>/dev/null | python3 -c 'import sys,json
try:
    d=json.load(sys.stdin); print("penerima presence: tersambung=%s umur=%ss paket=%s" % (d["available"], d["age"], d["received"]))
except Exception: print("penerima presence: tidak ada jawaban (aplikasi belum jalan atau PRESENCE_ENABLE=0)")'
}

set_conf() {  # set_conf KUNCI NILAI -> ~/robot.conf (dibaca layanan Nav2 & skrip lain); kunci lain dipertahankan
  python3 - "$1" "$2" <<'PY'
import os, sys
p = os.path.expanduser('~/robot.conf'); k, v = sys.argv[1:3]
rows = [l for l in (open(p).read().splitlines() if os.path.exists(p) else []) if l.strip() and not l.startswith(k + '=')]
open(p + '.tmp', 'w').write('\n'.join(rows + [f'{k}={v}']) + '\n'); os.replace(p + '.tmp', p)
PY
}
conf_get() { grep "^$1=" "$HOME/robot.conf" 2>/dev/null | cut -d= -f2; }

PLANNERS="gng voronoi prm gngklasik nav2"   # gng = DBL-GNG (utama); voronoi/prm/gngklasik = paket eksperimen (robot planner pasang); nav2 = bawaan
planner_pkg() { case $1 in gng) echo dbl_gng_planner;; voronoi) echo voronoi_graph_exp;; prm) echo prm_graph_exp;; gngklasik) echo gng_graph_exp;; esac; }
planner_ok() { [[ $1 == nav2 ]] || [[ -d $HOME/explore_ws/install/$(planner_pkg "$1") ]]; }

cmd=${1:-status}; shift || true
case "$cmd" in
  nyala)
    say "1/4 layanan robot..."
    for s in robot-hardware robot-nav; do $SC is-active --quiet $s.service || { say "   menyalakan $s"; $SC start $s.service; }; done
    say "2/4 menunggu Nav2 aktif (bisa 1-2 menit setelah Jetson baru menyala)..."
    wait_nav || { say "GAGAL: Nav2 belum aktif. Coba: ~/robot.sh nav"; exit 1; }
    say "3/4 menyalakan aplikasi + kiosk layar penuh..."
    if [[ $(app_pids) ]] && [[ $1 != paksa ]] && bash kiosk_robot.sh status | grep -q 'firefox  : aktif'; then say "   sudah berjalan (pakai 'robot ulang' untuk menyalakan ulang)"; else stop_app; start_app; fi
    say "4/4 pemeriksaan..."
    summary
    ;;
  ulang) stop_app; start_app; summary ;;
  berhenti)
    st=$(trip_status)
    [[ $st == navigating || $st == preparing || $st == starting ]] && { say "DITOLAK: robot sedang mengantar (status $st). Batalkan dulu: robot batal"; exit 1; }
    stop_app; say "Aplikasi & kiosk dihentikan, pengaturan layar dikembalikan. Layanan robot (hardware/Nav2) tetap menyala." ;;
  batal)
    api POST /api/navigation/cancel '{}' || say "aplikasi tidak aktif; membatalkan langsung di Nav2"
    source "$HOME/robot_env.sh"; timeout 15 ros2 service call /navigate_to_pose/_action/cancel_goal action_msgs/srv/CancelGoal '{}' >/dev/null 2>&1; say "perintah batal terkirim" ;;
  status) summary ;;
  kamera)
    sub=${1:-status}
    case "$sub" in
      nyala)  # sekali saja: kamera tidak boleh dibuka-tutup berulang (pernah mematikan controller USB Jetson)
        if $SC is-active --quiet robot-kamera.service; then say "pengalir sudah berjalan"
        else
          lsusb | grep -q BRIO || { say "GAGAL: Brio tidak terdeteksi di USB"; exit 1; }
          $SC start robot-kamera.service; sleep 8
        fi
        kamera_status ;;
      berhenti) $SC stop robot-kamera.service; say "pengalir video dihentikan (kamera dilepas dengan bersih)" ;;
      status) kamera_status ;;
      log) journalctl --user -u robot-kamera.service -n 40 --no-pager ;;
      *) say "pakai: kamera nyala | berhenti | status | log"; exit 2 ;;
    esac ;;
  pemetaan-mulai)  # peta BARU: Nav2 & aplikasi dimatikan (peta lama berhenti terbit ke /map); hardware tetap. Arg 'gui' = hanya bersihkan (SLAM dijalankan GUI di laptop)
    st=$(trip_status)
    [[ $st == navigating || $st == preparing || $st == starting ]] && { say "DITOLAK: robot sedang mengantar (status $st)."; exit 1; }
    say "1/3 menghentikan aplikasi..."; stop_app
    if [[ ${1:-} == gui ]]; then
      say "2/3 menghentikan Nav2 dan SLAM robot (hardware tetap)..."; $SC stop robot-nav.service robot-slam.service robot-rtabmap.service; sleep 3
      say "3/3 siap: jalankan GUI pemetaan di laptop (SLAM di laptop)."
    else
      say "2/3 menyalakan SLAM di robot (Nav2 otomatis berhenti)..."; "$HOME/robot.sh" slam | tail -1
      for _ in $(seq 1 20); do $SC is-active --quiet robot-slam.service && break; sleep 1; done
      $SC is-active --quiet robot-slam.service && say "3/3 SLAM aktif. Buka: robot rviz peta ; gerakkan: robot teleop ; simpan: robot pemetaan simpan NAMA" || { say "GAGAL: SLAM tidak aktif (lihat: jrobot log slam)"; exit 1; }
    fi ;;
  pemetaan-simpan)  # simpan peta 2D ke folder peta Nav2 dengan nama baru (tidak menimpa)
    nama=${1:?pakai: pemetaan-simpan NAMA}
    [[ $nama =~ ^[A-Za-z0-9_-]+$ ]] || { say "Nama peta hanya huruf/angka/_/-"; exit 1; }
    M="$HOME/explore_ws/src/guide_robot_nav/maps"; [[ -e $M/$nama.yaml || -e $M/$nama.pgm ]] && { say "DITOLAK: peta $nama sudah ada. Pakai nama lain."; exit 1; }
    "$HOME/robot.sh" simpan "$nama" | tail -3
    [[ -f $M/$nama.pgm ]] || { say "GAGAL: peta tidak tersimpan (SLAM aktif? robot pemetaan mulai)"; exit 1; }
    python3 -I - "$M/$nama" <<'PY'
import os, re, sys
b = sys.argv[1]
if os.environ.get('PETA_ABU_TIDAK_DIKETAHUI') == '1' and open(b + '.pgm', 'rb').read().count(b'\xcd') > 100:   # opt-in (bawaan mati): free_thresh 0.25 membaca piksel 205 sebagai BEBAS
    s = open(b + '.yaml').read(); open(b + '.yaml', 'w').write(re.sub(r'^free_thresh:.*$', 'free_thresh: 0.196', s, count=1, flags=re.M))
    print('free_thresh diset 0.196 (area belum dipetakan dibaca TIDAK DIKETAHUI)')
PY
    say "Tersimpan: $M/$nama.(pgm|yaml). SLAM masih jalan: lanjut memetakan, atau pakai peta ini: robot pemetaan selesai $nama" ;;
  pemetaan-selesai)  # pakai peta hasil pemetaan: SLAM berhenti, Nav2 + UI menyala dengan peta itu
    exec bash "$0" ganti-peta "${1:?pakai: pemetaan-selesai NAMA}" ;;
  peta-info)
    python3 -I tools/peta_ctl.py daftar-peta; say "planner global aktif: $(conf_get ROBOT_PLANNER | grep . || echo gng)  (gng = DBL-GNG + A*, nav2 = planner bawaan Nav2)" ;;
  peta-impor) python3 -I tools/peta_ctl.py impor-peta "$@" ;;
  planner-daftar)
    act=$(conf_get ROBOT_PLANNER | grep . || echo gng)
    for p in $PLANNERS; do planner_ok "$p" && st="terpasang" || st="BELUM dipasang (robot planner pasang)"; printf '%s %-10s %s\n' "$([[ $p == "$act" ]] && echo '*' || echo ' ')" "$p" "$st"; done
    say "(* = planner global aktif; peta aktif: $(conf_get ROBOT_MAP))" ;;
  planner-build)  # bangun paket planner eksperimen yang sudah disalin ke ~/explore_ws/src
    source "$HOME/robot_env.sh" 2>/dev/null; cd "$HOME/explore_ws" || exit 1
    colcon build --symlink-install --packages-select voronoi_graph_exp prm_graph_exp gng_graph_exp 2>&1 | tail -4 ;;
  planner)  # ganti planner global tanpa ganti peta: robot_remote.sh planner gng|voronoi|prm|gngklasik|nav2
    exec bash "$0" ganti-peta "$(conf_get ROBOT_MAP)" "${1:?pakai: planner gng|voronoi|prm|gngklasik|nav2}" ;;
  ganti-peta)
    nama=$1; planner=${2:-}; [[ -f "$HOME/explore_ws/src/guide_robot_nav/maps/$nama.yaml" ]] || { say "Peta $nama tidak ada di Jetson"; exit 1; }
    if [[ -n $planner ]]; then
      [[ " $PLANNERS " == *" $planner "* ]] || { say "Planner harus salah satu: $PLANNERS (bukan $planner)"; exit 1; }
      planner_ok "$planner" || { say "Planner $planner belum dipasang di robot. Jalankan dari laptop: robot planner pasang"; exit 1; }
    fi
    st=$(trip_status)
    [[ $st == navigating || $st == preparing || $st == starting ]] && { say "DITOLAK: robot sedang mengantar (status $st)."; exit 1; }
    say "1/4 menghentikan aplikasi..."; stop_app
    say "2/4 menyiapkan titik untuk peta $nama..."; python3 -I tools/peta_ctl.py aktifkan-peta "$nama"
    [[ -n $planner ]] && { set_conf ROBOT_PLANNER "$planner"; say "   planner global: $planner"; }
    say "3/4 pindah peta Nav2 + membangun roadmap DBL-GNG (bisa 1 menit)..."; timeout 300 "$HOME/robot.sh" nav "$nama" 2>&1 | tail -2
    wait_nav || { say "GAGAL: Nav2 tidak aktif setelah ganti peta"; exit 1; }
    say "4/4 menyalakan aplikasi..."; start_app; summary ;;
  lokalisasi)
    sub=${1:-cek}; shift || true
    export NAV_MAP_YAML=$HOME/explore_ws/src/guide_robot_nav/maps/$(grep -o 'ROBOT_MAP=.*' "$HOME/robot.conf" | cut -d= -f2).yaml
    case "$sub" in
      cek) bash lokalisasi.sh cek 2>&1 | grep -E '"x"|"y"|"yaw"|"ok"|"skor"|catatan|kandidat_lain|GAGAL' ;;
      terapkan) bash lokalisasi.sh terapkan "$@" ;;
      di)  # robot berdiri di sebuah titik yang dikenal (meja dosen / Lobi / Teknik ...): pose AMCL = koordinat titik itu (robot tidak bergerak)
        nama=${1:?pakai: lokalisasi di \"Pak Pang\"|Lobi|\"Teknik Komputer\"}
        xyz=$(python3 -I - "$nama" <<'PY'
import json, re, sys
q = re.sub(r'\s+', ' ', sys.argv[1].casefold().strip())
d = json.load(open('config/waypoints_real.json'))
tbl = {'dosen:' + k.casefold(): v for k, v in (d.get('dosen') or {}).items()}
tbl.update({'lobi': d['waypoints']['wp_lobi'], 'lobby': d['waypoints']['wp_lobi'], 'teknik komputer': d['waypoints']['wp_komputer'], 'teknik elektro': d['waypoints']['wp_elektro']})
hit = tbl.get('dosen:' + q) or tbl.get(q)
if not hit or hit.get('x') is None: sys.exit(1)
print(hit['x'], hit['y'], hit.get('yaw') or 0.0)
PY
) || { say "Titik '$nama' tidak ada. Lihat: robot titik lihat"; exit 1; }
        set -- $xyz; say "Pose awal = titik $nama: x=$1 y=$2 yaw=$3 (robot harus berdiri di sekitar titik itu, menghadap searah yaw)"
        bash lokalisasi.sh terapkan --dekat "$1" "$2" "$3" 2>&1 | grep -E 'Haluskan|Pose dikirim|PERINGATAN|GAGAL'; sleep 6; bash cek_kesehatan.sh 2>&1 | grep -E 'lokalisasi:' ;;
      otomatis)  # kandidat skor tertinggi dikirim ke AMCL walau ambigu, lalu diverifikasi lewat kecocokan scan-peta AMCL (robot tidak bergerak)
        bash lokalisasi.sh terapkan --terbaik 2>&1 | grep -E 'skor|PERINGATAN|TIDAK dikirim|GAGAL|Pose dikirim|catatan'
        sleep 8; r=$(bash cek_kesehatan.sh 2>&1 | grep -E 'lokalisasi:'); say "$r"
        [[ $r == *'[OK'* ]] || say "KECOCOKAN RENDAH: kandidat kemungkinan salah. Pindahkan robot ke area yang jelas di peta lalu ulangi, atau set manual: robot lokalisasi terapkan X Y YAW" ;;
      putar) source "$HOME/robot_env.sh"; python3 tools/lokalisasi_putar.py --terapkan ;;
      *) say "pakai: lokalisasi cek | di NAMA_TITIK | otomatis | terapkan --x X --y Y --yaw YAW | putar"; exit 2 ;;
    esac ;;
  *) say "perintah tidak dikenal: $cmd"; exit 2 ;;
esac
