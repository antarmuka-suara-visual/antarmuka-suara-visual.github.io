"""Uji ujung-ke-ujung: aplikasi robot ASLI (mode simulasi) + Firefox headless (Playwright) + paket kehadiran bertanda tangan.

Menguji: layar idle bangun saat disapa, kembali ke awal (5/10 dtk), banner robot berhenti menunggu, reload tidak menyapa ulang.
Persiapan sekali (venv terpisah agar tidak mengotori yang lain):
    python3 -m virtualenv ~/.cache/e2e_venv && ~/.cache/e2e_venv/bin/pip install playwright
    PLAYWRIGHT_BROWSERS_PATH=~/.cache/e2e_browsers ~/.cache/e2e_venv/bin/playwright install firefox
Jalankan:
    PLAYWRIGHT_BROWSERS_PATH=~/.cache/e2e_browsers ~/.cache/e2e_venv/bin/python tests_e2e_ui.py
Butuh salinan backend di ~/robot_pemandu_v10_dev (E2E_BACKEND untuk mengganti)."""
import hashlib
import hmac
import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import time

from playwright.sync_api import sync_playwright

BACKEND = os.path.expanduser(os.environ.get("E2E_BACKEND", "~/robot_pemandu_v10_dev"))
SECRET = "e2e-secret"
sec = tempfile.NamedTemporaryFile("w", delete=False)
sec.write(SECRET)
sec.close()
log_path = tempfile.NamedTemporaryFile("w", delete=False, suffix=".log").name

env = dict(os.environ, TESTING="1", TTS_DISABLED="1", LLM_WARMUP="0", SPEECH_PREWARM="0", NAV_MODE="sim", RETURN_TO_LOBBY="1",
           PRESENCE_ENABLE="1", PRESENCE_PORT="18766", PRESENCE_BIND="127.0.0.1", ROBOT_PRESENCE_SECRET_FILE=sec.name,
           PRESENCE_GREET_COOLDOWN_S="1", PRESENCE_IDLE_AFTER_S="3", PRESENCE_GREET_QUIET_S="0.2", ROBOT_NAME="Tela",
           PRESENCE_IDLE_UNUSED_S="3", PRESENCE_IDLE_NOTOUCH_S="6", PRESENCE_HOLD="1", PRESENCE_HOLD_AFTER_S="1",
           PRESENCE_HOLD_GRACE_S="0.5", PRESENCE_HOLD_MAX_S="60", PRESENCE_RESUME_STABLE_S="0.5", NAV_RETRY_DELAY="0.1",
           NAV_CLEAR_SETTLE="0.1", NAV_DEPART_PAUSE="0.05")
app = subprocess.Popen([sys.executable, "Robot_Pemandu_v9.py", "--no-browser", "--host", "127.0.0.1", "--port", "18765"],
                       cwd=BACKEND, env=env, stdout=open(log_path, "w"), stderr=subprocess.STDOUT)
cur = {"st": None, "lock": 0}
stop = threading.Event()
seq = [0]


def base(**kw):
    s = {"state": "IDLE", "target": None, "verified": False, "lock_id": cur["lock"], "target_distance": None,
         "target_looking": False, "people": 0, "nearest_m": None, "camera_ok": True, "healthy": True, "fps": 12.0,
         "rss_mb": 800, "engaged": False, "visit_id": cur["lock"], "engaged_distance": None, "face_score": None,
         "other_face_max": None}
    s.update(kw)
    return s


def locked(lock):
    cur["lock"] = lock
    return base(state="LOCKED", target=1, verified=True, lock_id=lock, target_distance=0.8, target_looking=True, people=1,
                engaged=True, visit_id=lock, engaged_distance=0.8)


def sender():
    sess = "e2e%f" % time.time()
    while not stop.is_set():
        if cur["st"] is not None:
            seq[0] += 1
            body = json.dumps({"v": 1, "session": sess, "seq": seq[0], "source": "e2e", "ts": time.time(),
                               "state": cur["st"], "events": []}).encode()
            try:
                c = http.client.HTTPConnection("127.0.0.1", 18766, timeout=2)
                c.request("POST", "/presence", body=body,
                          headers={"X-Presence-Sig": hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()})
                c.getresponse().read()
                c.close()
            except Exception:
                pass
        time.sleep(0.2)


threading.Thread(target=sender, daemon=True).start()
ok_all = True


def check(name, cond):
    global ok_all
    print(("OK   " if cond else "GAGAL"), name, flush=True)
    ok_all &= bool(cond)


def wait_screen(pg, name, timeout=6000):
    try:
        pg.wait_for_function(f"window.__robotScreen === '{name}'", timeout=timeout)
        return True
    except Exception:
        return False


def banner_visible(pg):
    return pg.evaluate("(() => { const b = document.getElementById('presence-hold'); "
                       "return !!b && getComputedStyle(b).display !== 'none'; })()")


try:
    for _ in range(60):
        try:
            c = http.client.HTTPConnection("127.0.0.1", 18765, timeout=1)
            c.request("GET", "/")
            c.getresponse().read()
            c.close()
            break
        except Exception:
            time.sleep(0.5)
    with sync_playwright() as pw:
        br = pw.firefox.launch(headless=True)
        pg = br.new_page(viewport={"width": 1920, "height": 1200})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        pg.goto("http://127.0.0.1:18765/")
        pg.wait_for_function("window.__robotScreen === 'idle'", timeout=15000)
        check("layar awal idle (__robotScreen terpasang)", True)
        check("presence.js terpasang", pg.evaluate("!!window.__presenceInstalled"))
        time.sleep(2)
        check("tanpa presence tetap idle", pg.evaluate("window.__robotScreen") == "idle")
        cur["st"] = base()
        time.sleep(1.5)
        check("ada heartbeat tanpa orang: tetap idle", pg.evaluate("window.__robotScreen") == "idle")

        cur["st"] = locked(1)
        check("orang mendekat -> layar idle pindah ke home", wait_screen(pg, "home", 5000))
        time.sleep(1)
        check("suara sapaan welcome diucapkan sekali", open(log_path).read().count("UCAPAN TOMBOL [welcome]") == 1)

        cur["st"] = base()
        pg.get_by_text("Pilih Tujuan").first.click(timeout=5000)
        time.sleep(0.5)
        check("pindah ke destinations lewat sentuhan", pg.evaluate("window.__robotScreen") == "destinations")
        t0, back = time.time(), False
        while time.time() - t0 < 14:
            if pg.evaluate("window.__robotScreen") == "idle":
                back = True
                break
            time.sleep(0.3)
        check("lama tidak ada orang & tidak disentuh -> kembali idle", back)

        cur["st"] = base()
        pg.evaluate("window.__robotGo('talk')")
        time.sleep(8.5)
        check("layar talk TIDAK dikembalikan otomatis", pg.evaluate("window.__robotScreen") == "talk")
        pg.evaluate("window.__robotGo('idle')")
        time.sleep(0.5)

        cur["st"] = locked(2)
        check("pengguna baru (lock 2) dibangunkan lagi", wait_screen(pg, "home", 6000))

        cur["st"] = base()
        time.sleep(1.5)
        pg.evaluate("window.__robotGo('idle')")
        time.sleep(1.0)
        cur["st"] = locked(3)
        check("disapa (lock 3) -> home", wait_screen(pg, "home", 6000))
        cur["st"] = base()
        t0, back2 = time.time(), False
        while time.time() - t0 < 12:
            if pg.evaluate("window.__robotScreen") == "idle":
                back2 = True
                break
            time.sleep(0.3)
        check("pergi tanpa memakai: layar kembali ke awal (<12 dtk)", back2)

        cur["st"] = locked(4)
        time.sleep(1.0)
        pg.evaluate("window.robotAPI('/api/navigation/start', {key: 'lobby', name: 'Lobi'})")
        t0, started = time.time(), False
        while time.time() - t0 < 10:
            if pg.evaluate("window.robotAPI('/api/navigation').then(r => r)").get("status") == "navigating":
                started = True
                break
            time.sleep(0.3)
        check("perjalanan dimulai (navigating)", started)
        time.sleep(1.2)
        cur["st"] = base()
        t0, shown = time.time(), False
        while time.time() - t0 < 10:
            if banner_visible(pg):
                shown = True
                break
            time.sleep(0.3)
        check("pengguna tertinggal -> banner 'robot berhenti menunggu' tampil", shown)
        check("perjalanan tetap hidup saat berhenti",
              pg.evaluate("window.robotAPI('/api/navigation').then(r => r)").get("status") == "navigating")
        cur["st"] = locked(4)
        t0, hidden = time.time(), False
        while time.time() - t0 < 12:
            if not banner_visible(pg):
                hidden = True
                break
            time.sleep(0.3)
        check("pengguna kembali -> banner hilang", hidden)
        pg.evaluate("window.robotAPI('/api/navigation/cancel', {})")
        time.sleep(1.0)
        pg.evaluate("window.__robotGo('idle')")
        time.sleep(1.5)

        cur["st"] = base()
        time.sleep(1.5)
        pg.evaluate("window.__robotGo('idle')")
        time.sleep(1.0)
        cur["st"] = locked(5)
        check("disapa (kunjungan 5) -> home", wait_screen(pg, "home", 6000))
        t0, back3 = time.time(), False
        while time.time() - t0 < 14:
            if pg.evaluate("window.__robotScreen") == "idle":
                back3 = True
                break
            time.sleep(0.3)
        dt = time.time() - t0
        check(f"orang masih berdiri tapi tak menyentuh: kembali ke awal ({dt:.1f} dtk, harus ±6)", back3 and 4.0 <= dt <= 12.0)
        time.sleep(4)
        check("kunjungan yang sama tidak membangunkan layar lagi", pg.evaluate("window.__robotScreen") == "idle")
        cur["st"] = base()
        time.sleep(1.0)

        pg.reload()
        pg.wait_for_function("window.__robotScreen === 'idle'", timeout=15000)
        time.sleep(2)
        check("reload saat orang masih terkunci: tetap idle (tidak menyapa ulang)", pg.evaluate("window.__robotScreen") == "idle")
        bad = [e for e in errs if "favicon" not in e.lower()]
        check("tanpa galat konsol/halaman", not bad)
        if bad:
            print("   galat:", bad[:5])
        br.close()
finally:
    stop.set()
    app.terminate()
    try:
        app.wait(timeout=8)
    except Exception:
        app.kill()
print("SEMUA OK" if ok_all else "ADA YANG GAGAL")
sys.exit(0 if ok_all else 1)
