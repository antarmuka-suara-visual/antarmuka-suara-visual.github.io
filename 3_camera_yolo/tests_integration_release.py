"""Integrasi: pelacak + Publisher + penerima + Backend sungguhan (simulasi). Kunci lepas bila robot tidak dipakai.
  TESTING=1 python tests_integration_release.py"""
import os, sys, tempfile, time

os.environ.update(TESTING="1", TTS_DISABLED="1", LLM_WARMUP="0", SPEECH_PREWARM="0", NAV_MODE="sim", PRESENCE_ENABLE="1",
                  PRESENCE_PORT="0", PRESENCE_BIND="127.0.0.1", PRESENCE_BUSY_TOUCH_S="1.5", PRESENCE_GREET_COOLDOWN_S="0.2",
                  PRESENCE_GREET_QUIET_S="0.1", PRESENCE_HOLD="0")
f = tempfile.NamedTemporaryFile("w", delete=False); f.write("rahasia-integrasi"); f.close()
os.environ["ROBOT_PRESENCE_SECRET_FILE"] = f.name
sys.path.insert(0, os.path.expanduser("~/robot_pemandu_v10_dev/src"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np
import yaml

from guide.perception import Person
from guide.publisher import Publisher
from guide.state_machine import Tracker
from service import build_state
from v8_backend import Backend

cfg = yaml.safe_load(open("config.yaml"))
cfg["lock"].update(idle_release_s=3.0, lost_release_s=2.0, engage_frames=5, engage_hold_s=0.5, visit_gap_s=3.0, engage_drop_s=0.5, lock_window_s=12)
b = Backend()
spoken = []
b._speak_unlocked = lambda text, event: spoken.append(text)
pub = Publisher(f"http://127.0.0.1:{b.presence_rx.port}/presence", None, hz=10, source="integrasi", on_log=lambda m: None)
tr = Tracker(cfg, on_event=lambda e: print("   EVENT", e["event"], e.get("reason", ""), flush=True))


class FakeRunner:
    tracker = tr
    camera_ok = True
    fps = 12.0


rng = np.random.default_rng(3)
face, body = rng.normal(size=512).astype(np.float32), rng.normal(size=512).astype(np.float32)
face, body = face / np.linalg.norm(face), body / np.linalg.norm(body)


def me(tid=1):
    return Person(track_id=tid, box=(100, 50, 400, 500), face_emb=face, body_emb=body, has_face=True, distance_m=0.8, looking=True)


def step(people):
    tr.robot_busy = pub.busy_now()
    tr.update(people, now=time.time())
    pub.set_state(build_state(FakeRunner, people, pub, time.time()))


def run(seconds, people_fn):
    end = time.time() + seconds
    while time.time() < end:
        step(people_fn())
        time.sleep(0.07)


def check(name, cond):
    print(("OK   " if cond else "GAGAL"), name)
    if not cond:
        os._exit(1)


try:
    print("1) orang mendekat & menatap, TIDAK memakai robot")
    run(3.0, lambda: [me()])
    check("tercatat engaged (kunjungan 1), tetapi TIDAK terkunci", tr.engaged and tr.visit_id == 1 and tr.state != "LOCKED")
    check("robot menyapa tanpa menunggu kunci", len([t for t in spoken if "selamat datang" in t]) == 1)
    check("robot melaporkan 'tidak dipakai' ke pelacak", pub.busy_now() is False)
    print("2) tetap berdiri 6 dtk tanpa memakai robot -> tetap tidak terkunci, tidak disapa ulang")
    run(6.0, lambda: [me()])
    check("tidak terkunci & tidak disapa ulang", tr.state != "LOCKED" and tr.lock_id == 0
          and len([t for t in spoken if "selamat datang" in t]) == 1)
    print("3) layar disentuh -> robot DIPAKAI -> pengguna dikunci")
    b.touch()
    run(1.0, lambda: [me()])
    check("terkunci saat dipakai", tr.state == "LOCKED" and tr.lock_id == 1 and tr.verified)
    check("robot melihat LOCKED terverifikasi", b.presence.view()["state"] == "LOCKED" and b.presence.view()["verified"])
    print("4) selesai memakai -> kunci dilepas sendiri (3 dtk)")
    run(6.5, lambda: [me()])
    check("kunci dilepas karena tidak dipakai lagi", tr.state != "LOCKED" and tr.target_id is None)
    n_greet = len([t for t in spoken if "selamat datang" in t])
    print("5) pergi lama lalu mendekat lagi (seperti kasus uji lapangan) -> disapa lagi")
    run(4.0, lambda: [])
    run(2.5, lambda: [me(5)])
    check("kunjungan baru -> disapa lagi", tr.visit_id == 2 and len([t for t in spoken if "selamat datang" in t]) == n_greet + 1)
    check("tanpa mengunci siapa pun", tr.state != "LOCKED")
    print("6) perjalanan PULANG ke lobi bukan 'dipakai': orang lewat tidak dikunci")
    b.navigate("lobby", "Lobi", speak=False, home=True)
    time.sleep(0.8)
    run(3.0, lambda: [me(6)])
    check("robot pulang: busy=False dan tidak ada kunci", pub.busy_now() is False and tr.state != "LOCKED")
    b.cancel_nav(speak=False)
    print("7) robot dipakai lalu koneksi putus (status dipakai tak diketahui) -> kunci tidak dilepas")
    b.touch()
    run(1.0, lambda: [me(7)])
    check("terkunci", tr.state == "LOCKED")
    pub.running = False
    time.sleep(0.5)
    run(5.0, lambda: [me(7)])
    check("status tak diketahui: kunci tidak dilepas", tr.state == "LOCKED" and pub.busy_now() is None)
    print("SEMUA OK")
except BaseException:
    import traceback
    traceback.print_exc()
    sys.stdout.flush()
    os._exit(2)
finally:
    pub.running = False
    b.close()
    sys.stdout.flush()
os._exit(0)
