#!/usr/bin/env bash
# Kiosk TERKUNCI untuk UI Robot Pemandu di layar Jetson (layar penuh, tidak bisa keluar lewat sentuhan).
# Pakai (dari SSH atau terminal):
#   bash kiosk_robot.sh start      # nyalakan aplikasi (bila belum) + kiosk + penjaga, kunci gestur GNOME
#   bash kiosk_robot.sh stop       # buka kunci: hentikan penjaga & kiosk, kembalikan pengaturan GNOME
#   bash kiosk_robot.sh status
# Mode navigasi mengikuti run_jetson_nav.sh (NAV_MODE=sim untuk uji tanpa gerak robot).
set -Eeo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
BASE=$PWD
PORT=${KIOSK_PORT:-8765}
URL="http://127.0.0.1:$PORT/"
PROFILE=$HOME/snap/firefox/common/robot_kiosk
SAVED=$BASE/config/gnome_sebelum_kiosk.txt
STATE=/tmp/robot_kiosk
mkdir -p "$STATE" "$PROFILE" logs
export DISPLAY=${DISPLAY:-:0}
export XAUTHORITY=${XAUTHORITY:-$HOME/.Xauthority}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=/run/user/$(id -u)/bus}
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
AUDIO_FLAG=$STATE/suspend_on_idle_dimatikan

# schema|key|nilai terkunci
GNOME_LOCK=(
  "org.gnome.desktop.interface|enable-hot-corners|false"
  "org.gnome.mutter|overlay-key|''"
  "org.gnome.mutter|edge-tiling|false"
  "org.gnome.desktop.notifications|show-banners|false"
  "org.gnome.desktop.a11y.applications|screen-keyboard-enabled|false"
  "org.gnome.desktop.session|idle-delay|uint32 0"
  "org.gnome.desktop.screensaver|lock-enabled|false"
  "org.gnome.desktop.screensaver|idle-activation-enabled|false"
  "org.gnome.desktop.wm.keybindings|minimize|@as []"
  "org.gnome.desktop.wm.keybindings|close|@as []"
  "org.gnome.desktop.wm.keybindings|toggle-fullscreen|@as []"
  "org.gnome.desktop.wm.keybindings|unmaximize|@as []"
  "org.gnome.desktop.wm.keybindings|switch-applications|@as []"
  "org.gnome.desktop.wm.keybindings|switch-windows|@as []"
  "org.gnome.desktop.wm.keybindings|show-desktop|@as []"
  "org.gnome.desktop.wm.keybindings|panel-main-menu|@as []"
  "org.gnome.shell.keybindings|toggle-overview|@as []"
  "org.gnome.shell.keybindings|toggle-application-view|@as []"
)
KIOSK_OFF_EXTENSIONS=(ubuntu-dock@ubuntu.com ding@rastersoft.com)   # dock & ikon desktop disembunyikan selama terkunci
SAVED_EXT=$BASE/config/gnome_ekstensi_sebelum_kiosk.txt

lock_gnome() {
  if [[ ! -f $SAVED ]]; then  # simpan nilai asli sekali saja
    for item in "${GNOME_LOCK[@]}"; do
      IFS='|' read -r schema key _ <<<"$item"
      printf '%s|%s|%s\n' "$schema" "$key" "$(gsettings get "$schema" "$key")" >> "$SAVED"
    done
  fi
  for item in "${GNOME_LOCK[@]}"; do
    IFS='|' read -r schema key value <<<"$item"
    gsettings set "$schema" "$key" "$value"
  done
}

lock_extensions() {
  if [[ ! -f $SAVED_EXT ]]; then
    gnome-extensions list --enabled > "$SAVED_EXT" 2>/dev/null || true
  fi
  for e in "${KIOSK_OFF_EXTENSIONS[@]}"; do gnome-extensions disable "$e" 2>/dev/null || true; done
}

unlock_extensions() {
  [[ -f $SAVED_EXT ]] || return 0
  for e in "${KIOSK_OFF_EXTENSIONS[@]}"; do
    grep -qx "$e" "$SAVED_EXT" && gnome-extensions enable "$e" 2>/dev/null || true
  done
  rm -f "$SAVED_EXT"
}

lock_audio() {  # speaker HDMI tidak 'tidur' saat diam -> ketukan langsung bersuara, suku kata pertama tidak terpotong
  if pactl list short modules 2>/dev/null | grep -q module-suspend-on-idle; then
    pactl unload-module module-suspend-on-idle 2>/dev/null && touch "$AUDIO_FLAG"
  fi
}

unlock_audio() {
  [[ -f $AUDIO_FLAG ]] || return 0
  pactl load-module module-suspend-on-idle >/dev/null 2>&1 || true
  rm -f "$AUDIO_FLAG"
}

unlock_gnome() {
  unlock_audio
  unlock_extensions
  [[ -f $SAVED ]] || return 0
  while IFS='|' read -r schema key value; do
    gsettings set "$schema" "$key" "$value" || true
  done < "$SAVED"
  rm -f "$SAVED"
}

write_prefs() {  # matikan gestur/zoom/menu tahan-lama/pemulihan di profil kiosk; mikrofon browser (animasi gelombang suara) diizinkan tanpa pertanyaan
  cat > "$PROFILE/user.js" <<'EOF'
user_pref("browser.gesture.swipe.left", "");
user_pref("browser.gesture.swipe.right", "");
user_pref("browser.gesture.swipe.up", "");
user_pref("browser.gesture.swipe.down", "");
user_pref("browser.gesture.pinch.in", "");
user_pref("browser.gesture.pinch.out", "");
user_pref("widget.disable-swipe-tracker", true);
user_pref("apz.allow_zooming", false);
user_pref("apz.allow_double_tap_zooming", false);
user_pref("apz.overscroll.enabled", false);
user_pref("ui.click_hold_context_menus", false);
user_pref("layout.accessiblecaret.enabled", false);
user_pref("browser.sessionstore.resume_from_crash", false);
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("browser.aboutwelcome.enabled", false);
user_pref("browser.startup.homepage_override.mstone", "ignore");
user_pref("datareporting.policy.dataSubmissionPolicyBypassNotification", true);
user_pref("browser.translations.enable", false);
user_pref("browser.tabs.warnOnClose", false);
user_pref("dom.disable_window_move_resize", true);
user_pref("media.navigator.permission.disabled", true);
user_pref("permissions.default.microphone", 1);
EOF
}

app_up() { curl -fs --max-time 2 -o /dev/null "$URL"; }
ff_pids() { pgrep -f -- "--profile $PROFILE" || true; }

start_app() {
  app_up && return 0
  nohup bash run_jetson_nav.sh --no-browser --port "$PORT" > "$STATE/app.out" 2>&1 &
  echo $! > "$STATE/app.pid"
  for _ in $(seq 1 60); do app_up && return 0; sleep 1; done
  echo "Aplikasi belum siap; lihat $STATE/app.out" >&2; return 1
}

start_firefox() {
  nohup firefox --kiosk --new-instance --profile "$PROFILE" "$URL" > "$STATE/firefox.out" 2>&1 &
}

watch() {  # penjaga: UI selalu di depan & layar penuh
  while true; do
    if [[ -z $(ff_pids) ]]; then
      app_up && start_firefox
      sleep 8
      continue
    fi
    if [[ $(gdbus call --session --dest org.gnome.Shell --object-path /org/gnome/Shell \
          --method org.freedesktop.DBus.Properties.Get org.gnome.Shell OverviewActive 2>/dev/null) == "(<true>,)" ]]; then
      gdbus call --session --dest org.gnome.Shell --object-path /org/gnome/Shell \
        --method org.freedesktop.DBus.Properties.Set org.gnome.Shell OverviewActive "<false>" >/dev/null 2>&1 || true
    fi
    win=$(xdotool search --onlyvisible --classname Navigator 2>/dev/null | head -n1)   # jendela utama Firefox kiosk
    if [[ -n $win ]]; then
      if ! xprop -id "$win" _NET_WM_STATE 2>/dev/null | grep -q FULLSCREEN; then
        wmctrl -i -r "$win" -b add,fullscreen 2>/dev/null || true     # keluar layar penuh -> kembalikan
        echo "$(date +%T) layar penuh dikembalikan"
      fi
      if [[ $(xdotool getactivewindow 2>/dev/null) != "$win" ]]; then
        xdotool windowactivate "$win" 2>/dev/null || true
      fi
    fi
    sleep 0.3
  done
}

case "${1:-}" in
  start)
    lock_gnome
    lock_extensions
    lock_audio
    write_prefs
    start_app
    if [[ -f $STATE/watch.pid ]] && kill -0 "$(cat "$STATE/watch.pid")" 2>/dev/null; then
      echo "Penjaga sudah berjalan."
    else
      nohup bash "$0" _watch > "$STATE/watch.out" 2>&1 &
      echo $! > "$STATE/watch.pid"
    fi
    echo "Kiosk terkunci aktif di layar Jetson ($URL). Keluar: bash kiosk_robot.sh stop" ;;
  _watch) watch ;;
  stop)
    [[ -f $STATE/watch.pid ]] && kill "$(cat "$STATE/watch.pid")" 2>/dev/null || true
    rm -f "$STATE/watch.pid"
    for p in $(ff_pids); do kill "$p" 2>/dev/null || true; done
    if [[ -f $STATE/app.pid ]]; then  # hanya aplikasi yang dinyalakan oleh skrip ini
      for p in $(pgrep -f "Robot_Pemandu_v9.py --no-browser --port $PORT" || true); do kill -INT "$p" 2>/dev/null || true; done
      rm -f "$STATE/app.pid"
    fi
    unlock_gnome
    echo "Kiosk dibuka: penjaga & Firefox kiosk berhenti, pengaturan GNOME dikembalikan." ;;
  status)
    echo "aplikasi : $(app_up && echo aktif || echo mati)"
    echo "firefox  : $( [[ -n $(ff_pids) ]] && echo aktif || echo mati)"
    echo "penjaga  : $( [[ -f $STATE/watch.pid ]] && kill -0 "$(cat "$STATE/watch.pid")" 2>/dev/null && echo aktif || echo mati)"
    echo "GNOME    : $( [[ -f $SAVED ]] && echo terkunci || echo normal)" ;;
  *) sed -n 2,7p "$0"; exit 2 ;;
esac
