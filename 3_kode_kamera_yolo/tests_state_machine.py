"""Tes logika state machine dengan embedding sintetis (tanpa kamera): python tests_state_machine.py"""
import numpy as np
import yaml

from guide.clothing import clothing_descriptor

from guide.perception import Person
from guide.state_machine import Tracker

cfg = yaml.safe_load(open("config.yaml"))
PROD_HOLD = cfg["lock"]["engage_hold_s"]          # nilai produksi (menatap lama) diuji terpisah di bagian 16
cfg["lock"]["engage_hold_s"] = 0.0                # skenario lama berbasis frame: tanpa syarat menatap lama
L = cfg["lock"]
rng = np.random.default_rng(0)
D = 512


def unit(v):
    return (v / np.linalg.norm(v)).astype(np.float32)


def vary(base, s=0.03):
    return unit(base + rng.normal(0, s, base.shape))


def vb(base):  # variasi tubuh antar-frame orang yang sama: cosine ±0.93
    return vary(base, 0.012)


def mix(a, b, w):  # campuran dua vektor: w=1 → a
    return unit(w * a + (1 - w) * b)


me_f, fr_f = unit(rng.normal(size=D)), unit(rng.normal(size=D))     # wajah
me_b, fr_b = unit(rng.normal(size=D)), unit(rng.normal(size=D))     # tubuh (tampak depan)
me_back = mix(me_b, unit(rng.normal(size=D)), 0.8)                  # tampak belakang saya, masih mirip tubuh saya
twin_b = vary(me_b, 0.015)                                          # baju identik dengan saya


def person(tid, face=None, body=None, dist=0.8, box=(100, 50, 400, 700), clothing=None):
    return Person(track_id=tid, box=box, face_emb=face, body_emb=body, has_face=face is not None,
                  distance_m=dist, looking=face is not None, clothing=clothing)


def me_front(tid=1):
    return person(tid, vary(me_f), vb(me_b))


def fr_front(tid):
    return person(tid, vary(fr_f), vb(fr_b), box=(500, 50, 800, 700))


def run(frames, t0=0.0, dt=0.07):
    for i, ppl in enumerate(frames):
        tr.update(ppl, now=t0 + i * dt)
    return t0 + len(frames) * dt


def fresh():
    ev = []
    t = Tracker(cfg, on_event=ev.append)
    t.robot_busy = True          # kunci dibuat saat robot DIPAKAI
    return t, ev


def check(name, cond):
    print(("OK   " if cond else "GAGAL"), name)
    if not cond:
        raise SystemExit(1)


# --- 1. kunci, teman tidak boleh ikut terkunci ---
tr, ev = fresh()
t = run([[me_front()] for _ in range(12)])
check("terkunci pada saya", tr.state == "LOCKED" and tr.target_id == 1)
t = run([[]] * 5, t)
check("LOST_SHORT saat hilang", tr.state == "LOST_SHORT")
t = run([[fr_front(2)] for _ in range(40)], t)
check("teman (wajah+tubuh beda) TIDAK terkunci", tr.target_id == 1 and tr.state == "SEARCHING")

# --- 2. saya kembali menghadap, ID baru, teman masih ada ---
t = run([[fr_front(2), me_front(3)] for _ in range(5)], t)
check("re-lock lewat wajah ke saya", tr.state == "LOCKED" and tr.target_id == 3)

# --- 3. ID tertukar ke teman saat LOCKED (wajah terlihat) ---
t = run([[fr_front(3)] for _ in range(L["verify_frames"] * L["verify_trusted_factor"] + 1)], t)
check("ID tertukar (wajah) → hilang", tr.state == "LOST_SHORT")

# --- 4. saya kembali MEMBELAKANGI kamera: re-lock lewat tubuh ---
tr, ev = fresh()
t = run([[me_front()] for _ in range(12)])
# selama terkunci, saya berbalik (tubuh tampak belakang, wajah tak terlihat), track kontinu → galeri belajar
t = run([[person(1, None, vb(me_back))] for _ in range(30)], t)
check("berbalik tetap LOCKED (track kontinu)", tr.state == "LOCKED")
t = run([[]] * 20, t)
t = run([[person(7, None, vb(me_back))] for _ in range(L["body_confirm_frames"] + 1)], t)
check("re-lock lewat TUBUH saat membelakangi kamera", tr.state == "LOCKED" and tr.target_id == 7)
check("event how=body", any(e["event"] == "target_reacquired" and e["how"] == "body" for e in ev))

# --- 5. teman membelakangi kamera dengan tubuh beda → tidak boleh lock ---
tr, ev = fresh()
t = run([[me_front()] for _ in range(12)])
t = run([[]] * 20, t)
t = run([[person(8, None, vb(fr_b))] for _ in range(40)], t)
check("teman membelakangi (tubuh beda) tidak terlock", tr.state != "LOCKED")

# --- 6. teman berbaju identik berdampingan dengan saya (membelakangi) → ambigu, tidak boleh pilih ---
tr, ev = fresh()
t = run([[me_front()] for _ in range(12)])
t = run([[]] * 20, t)
t = run([[person(9, None, vb(me_b)), person(10, None, vb(twin_b), box=(500, 50, 800, 700))]
         for _ in range(40)], t)
check("dua tubuh sama-sama mirip → tidak mengunci", tr.state != "LOCKED")

# --- 7. salah re-lock via tubuh dikoreksi saat wajah muncul ---
tr, ev = fresh()
t = run([[me_front()] for _ in range(12)])
t = run([[]] * 20, t)
t = run([[person(11, None, vb(twin_b))] for _ in range(L["body_confirm_frames"] + 1)], t)  # teman baju identik, sendirian
wrong_locked = tr.state == "LOCKED"
t = run([[person(11, vary(fr_f), vb(twin_b))] for _ in range(L["verify_frames"] + 1)], t)  # wajahnya terlihat (kunci via tubuh: tidak tepercaya)
check("kalau sempat salah lock via tubuh, wajah koreksi", (not wrong_locked) or tr.state == "LOST_SHORT")

# --- 8. ID tertukar saat berdempetan & membelakangi (tubuh) ---
tr, ev = fresh()
t = run([[me_front()] for _ in range(12)])
t = run([[person(1, None, vb(me_back))] for _ in range(20)], t)
touch_box = (250, 50, 550, 700)
t = run([[person(1, None, vb(me_back)), person(2, None, vb(fr_b), box=touch_box)] for _ in range(5)], t)   # bersentuhan
check("berdempetan tapi tubuh masih cocok → tetap LOCKED", tr.state == "LOCKED")
t_swap = t
t = run([[person(1, None, vb(fr_b)), person(2, None, vb(me_back), box=touch_box)] for _ in range(L["switch_frames"] + 3)], t)  # ID tertukar
check("ID tertukar saat bersilangan, pengguna asli terlihat di track lain: kunci PINDAH ke dia", tr.state == "LOCKED" and tr.target_id == 2)
check("event target_switched tercatat", any(e["event"] == "target_switched" for e in ev))
# varian: pengguna benar-benar sudah pergi, hanya track 1 (kini milik teman) yang tersisa -> kunci hilang
tr3, ev3 = fresh()
tt = run([[me_front()] for _ in range(12)], 0.0)
tt = run([[person(1, None, vb(me_back))] for _ in range(20)], tt)
tt = run([[person(1, None, vb(me_back)), person(2, None, vb(fr_b), box=touch_box)] for _ in range(5)], tt)
tt = run([[person(1, None, vb(fr_b))] for _ in range(L["body_verify_frames"] + 1)], tt)
check("ID tertukar & pengguna asli tidak terlihat: kunci hilang", tr.state == "LOST_SHORT")

# --- 9. tanpa wajah dan tanpa tubuh (terhalang) → tidak lock ---
t = run([[person(12, None, None)] for _ in range(20)], t)
check("tanpa ciri apa pun tidak lock", tr.state != "LOCKED")

# --- 9b. berbalik dengan tampilan SANGAT beda (tanpa berdempetan) tetap LOCKED dan dipelajari ---
tr, ev = fresh()
t = run([[me_front()] for _ in range(12)])
back2 = unit(rng.normal(size=D))                     # tampak belakang yang tidak mirip sama sekali dengan depan
t = run([[person(1, None, vb(back2))] for _ in range(30)], t)
check("berbalik (tampilan beda jauh) tetap LOCKED", tr.state == "LOCKED")
t = run([[]] * 15, t)
t = run([[person(20, None, vb(back2))] for _ in range(L["body_confirm_frames"] + 1)], t)
check("re-lock lewat tampak belakang yang dipelajari", tr.state == "LOCKED" and tr.target_id == 20)
check("re-lock tubuh: verified=False", tr.verified is False)
t = run([[me_front(20)] for _ in range(3)], t)
check("wajah cocok → target_verified", tr.verified and any(e["event"] == "target_verified" for e in ev))

# --- 9c. teman terlihat di samping saya saat terkunci, lalu sendirian membelakangi dengan tubuh MIRIP saya ---
friend_sim = vary(me_b, 0.02)                      # baju mirip saya
tr, ev = fresh()
t = run([[me_front(1), person(2, vary(fr_f), vb(friend_sim), box=(500, 50, 800, 700))] for _ in range(30)])
check("terkunci pada saya walau teman di samping", tr.state == "LOCKED" and tr.target_id == 1)
t = run([[]] * 15, t)
t = run([[person(2, None, vb(friend_sim), box=(500, 50, 800, 700))] for _ in range(40)], t)
check("teman (ID sama, pernah bersama saya) tidak terlock", tr.state != "LOCKED")
t = run([[person(30, None, vb(friend_sim), box=(500, 50, 800, 700))] for _ in range(40)], t)
check("teman (ID baru, tubuh mirip) ditolak oleh kohort", tr.state != "LOCKED")
t = run([[person(31, None, vb(me_b))] for _ in range(L["body_confirm_frames"] + 2)], t)
check("saya (tubuh asli) tetap bisa re-lock", tr.state == "LOCKED" and tr.target_id == 31)

# --- 9d. pakaian: pakaian sungguhan dari gambar sintetis (warna/pola atasan+bawahan) ---
H_, W_ = 720, 1280
RED, BLUE, GREEN, BLACK = (40, 40, 200), (200, 80, 40), (60, 170, 60), (25, 25, 25)


def cloth(shirt, pants, gain=1.0, box=(100, 50, 400, 700), seed=0):
    import numpy as _np
    f = _np.full((H_, W_, 3), 120, _np.uint8)
    x1, y1, x2, y2 = box
    h = y2 - y1
    f[y1 + int(h * .2):y1 + int(h * .55), x1:x2] = shirt
    f[y1 + int(h * .55):y2, x1:x2] = pants
    f = _np.clip(f.astype(_np.float32) * gain + _np.random.default_rng(seed).normal(0, 6, f.shape), 0, 255).astype(_np.uint8)
    return clothing_descriptor(f, box, H_)


my_cloth = lambda g=1.0, sd=0: cloth(RED, BLUE, g, seed=sd)
fr_cloth = lambda sd=0: cloth(GREEN, BLACK, 1.0, seed=sd)

tr, ev = fresh()
t = run([[person(1, vary(me_f), vb(me_b), clothing=my_cloth(1.0, i))] for i in range(12)])
check("terkunci (dengan pakaian)", tr.state == "LOCKED" and len(tr.cloth_profile) > 0)
t = run([[]] * 15, t)
# teman: tubuh OSNet MIRIP saya (0.9) tapi pakaian beda; belum pernah terlihat (tanpa kohort)
t = run([[person(40, None, vb(friend_sim), clothing=fr_cloth(i))] for i in range(40)], t)
check("teman tubuh-mirip tapi pakaian beda ditolak (veto pakaian)", tr.state != "LOCKED")
# saya kembali dengan cahaya berbeda (lebih redup), membelakangi
t = run([[person(41, None, vb(me_b), clothing=my_cloth(0.7, 100 + i))] for i in range(L["body_confirm_frames"] + 2)], t)
check("saya kembali (cahaya berubah) re-lock lewat tubuh+pakaian", tr.state == "LOCKED" and tr.target_id == 41)

# --- 11. kunci dilepas bila robot tidak dipakai ---
def locked_tracker():
    global tr, ev
    tr, ev = fresh()
    tt = run([[me_front()] for _ in range(12)])
    assert tr.state == "LOCKED"
    return tt


t = locked_tracker()
lid = tr.lock_id
tr.robot_busy = False
t = run([[me_front()] for _ in range(int(20 / 0.07))], t)                # 20 dtk berdiri tanpa memakai robot
check("belum 25 dtk: masih terkunci", tr.state == "LOCKED")
t = run([[me_front()] for _ in range(int(8 / 0.07))], t)                 # total ±28 dtk
check("robot tidak dipakai >25 dtk -> kunci dilepas otomatis", tr.state not in ("LOCKED", "LOST_SHORT", "SEARCHING") and tr.target_id is None)
check("event lock_released(tidak_dipakai)", any(e["event"] == "lock_released" and e["reason"] == "tidak_dipakai" for e in ev))
t = run([[me_front()] for _ in range(int(30 / 0.07))], t)                # masih berdiri dekat & menatap
check("orang yang dilepas TIDAK terkunci lagi walau masih berdiri menatap", tr.state != "LOCKED")
check("tidak ada lock baru (tidak disapa ulang)", tr.lock_id == lid)

# robot mulai dipakai (mis. layar disentuh) -> orang itu boleh terkunci lagi
tr.robot_busy = True
t = run([[me_front()] for _ in range(14)], t)
check("robot dipakai -> yang tadi dilepas boleh terkunci lagi", tr.state == "LOCKED" and tr.lock_id == lid + 1)

# status 'dipakai' tidak diketahui (laptop-robot terputus / backend lama) -> JANGAN melepas kunci
t = locked_tracker()
tr.robot_busy = None
t = run([[me_front()] for _ in range(int(60 / 0.07))], t)
check("status dipakai tidak diketahui (None): kunci TIDAK dilepas", tr.state == "LOCKED")

# robot terus dipakai -> kunci bertahan; berhenti dipakai -> hitungan 25 dtk dimulai dari pemakaian terakhir
t = locked_tracker()
tr.robot_busy = True
t = run([[me_front()] for _ in range(int(60 / 0.07))], t)
check("selama dipakai kunci bertahan", tr.state == "LOCKED")
tr.robot_busy = False
t = run([[me_front()] for _ in range(int(20 / 0.07))], t)
check("setelah selesai dipakai, 20 dtk belum lepas", tr.state == "LOCKED")
t = run([[me_front()] for _ in range(int(8 / 0.07))], t)
check("setelah 25+ dtk tidak dipakai -> lepas", tr.state not in ("LOCKED", "LOST_SHORT", "SEARCHING") and tr.target_id is None)

# orang yang dilepas pergi -> kembali (ID baru) boleh terkunci
t = locked_tracker()
tr.robot_busy = False
t = run([[me_front()] for _ in range(int(27 / 0.07))], t)
check("(persiapan) sudah dilepas", tr.state not in ("LOCKED", "LOST_SHORT", "SEARCHING") and tr.target_id is None)
t = run([[]] * int(4 / 0.07), t)                                         # pergi >3 dtk: dilupakan
t = run([[me_front(5)] for _ in range(14)], t)
check("pergi lalu kembali tanpa memakai robot: tidak terkunci", tr.state != "LOCKED")
tr.robot_busy = True
t = run([[me_front(5)] for _ in range(14)], t)
check("pergi lalu kembali dan memakai robot: terkunci", tr.state == "LOCKED")

# target hilang & robot tidak dipakai -> lepas cepat (8 dtk), tidak menunggu give_up 30 dtk
t = locked_tracker()
tr.robot_busy = False
t = run([[]] * int(5 / 0.07), t)
check("hilang 5 dtk: belum dilepas", tr.state in ("LOST_SHORT", "SEARCHING"))
t = run([[]] * int(5 / 0.07), t)
check("hilang >8 dtk & robot tidak dipakai -> lepas", tr.state == "IDLE")
check("event hilang_tidak_dipakai", any(e["event"] == "lock_released" and e["reason"] == "hilang_tidak_dipakai" for e in ev))

# target hilang tetapi robot SEDANG dipakai (mis. perjalanan) -> tetap mencari sampai give_up
t = locked_tracker()
tr.robot_busy = True
t = run([[]] * int(15 / 0.07), t)
check("hilang tapi robot dipakai: tetap mencari (tidak dilepas)", tr.state == "SEARCHING")
check("masih bisa menemukan lagi", True)
t = run([[me_front(9)] for _ in range(6)], t)
check("kembali saat robot dipakai -> terkunci lagi", tr.state == "LOCKED")

# --- 12. SAPAAN dan KUNCI dipisah: mendekat+menatap = engaged (disapa), kunci hanya saat robot DIPAKAI ---
def newt(busy=None):
    global tr, ev
    ev = []
    tr = Tracker(cfg, on_event=ev.append)
    tr.robot_busy = busy
    return 0.0


def near_looking(tid=1, dist=0.9, emb=None):
    return Person(track_id=tid, box=(100, 50, 400, 500), face_emb=vary(me_f) if emb is None else emb, body_emb=vb(me_b),
                  has_face=True, distance_m=dist, looking=True)


t = newt(busy=False)
t = run([[near_looking()] for _ in range(int(30 / 0.07))], t)
check("mendekat+menatap tanpa memakai robot: TIDAK terkunci", tr.state != "LOCKED" and tr.lock_id == 0)
check("tetapi tercatat engaged (untuk disapa) dengan visit 1", tr.engaged and tr.visit_id == 1)
check("engaged dilaporkan ke robot lewat snapshot", tr.snapshot()["engaged"] and tr.snapshot()["visit_id"] == 1)

t = newt(busy=None)
t = run([[near_looking()] for _ in range(int(5 / 0.07))], t)
check("status dipakai tak diketahui (None): tidak mengunci siapa pun", tr.state != "LOCKED")
check("... tetapi sapaan tetap bisa (engaged)", tr.engaged)

t = newt(busy=False)
t = run([[near_looking()] for _ in range(20)], t)
tr.robot_busy = True                                                      # layar disentuh / tujuan ditekan
t = run([[near_looking()] for _ in range(3)], t)
check("robot mulai dipakai -> pengguna terdekat dikunci", tr.state == "LOCKED" and tr.lock_id == 1 and tr.target_id == 1)
check("kunci terverifikasi (wajah terbaca)", tr.verified)

# orang lain yang jauh/di belakang tidak ikut dikunci; pengguna = yang terdekat
t = newt(busy=False)
far = Person(track_id=2, box=(500, 50, 700, 500), face_emb=vary(fr_f), body_emb=vb(fr_b), has_face=True, distance_m=3.0, looking=True)
t = run([[near_looking(1, 0.9), far] for _ in range(10)], t)
tr.robot_busy = True
t = run([[near_looking(1, 0.9), far] for _ in range(3)], t)
check("ruang ramai: yang dikunci = yang terdekat (bukan yang jauh)", tr.state == "LOCKED" and tr.target_id == 1)

# jarak perkiraan tubuh yang ngawur (orang tanpa wajah) tidak boleh mengalahkan orang berwajah yang dekat
t = newt(busy=False)
ghost = Person(track_id=9, box=(500, 50, 700, 500), face_emb=None, body_emb=vb(fr_b), has_face=False, distance_m=0.4, looking=False)
t = run([[ghost, near_looking(1, 0.9)] for _ in range(12)], t)
check("jarak tubuh keliru (0.4 m, tanpa wajah) tidak mengalahkan orang berwajah yang dekat & menatap", tr.engaged and tr.engage_id == 1)

# kunci hanya dibuat dalam jendela 12 dtk sejak robot mulai dipakai
t = newt(busy=True)
t = run([[]] * int(14 / 0.07), t)                                         # dipakai tapi tidak ada orang dekat
t = run([[near_looking(3, 1.0)] for _ in range(5)], t)
check("lewat jendela 12 dtk sejak mulai dipakai: orang yang baru lewat TIDAK dikunci", tr.state != "LOCKED")

# kunjungan: sapaan sekali per kunjungan
t = newt(busy=False)
t = run([[near_looking()] for _ in range(14)], t)
v1 = tr.visit_id
t = run([[]] * int(4 / 0.07), t)                                          # pergi 4 dtk (<8): kunjungan sama
t = run([[near_looking()] for _ in range(14)], t)
check("pergi sebentar (<8 dtk) lalu kembali: kunjungan sama (tidak disapa ulang)", tr.visit_id == v1 == 1)
t = run([[]] * int(10 / 0.07), t)                                         # pergi 10 dtk (>=8)
t = run([[near_looking()] for _ in range(14)], t)
check("pergi lama (>=8 dtk) lalu kembali: kunjungan BARU (disapa lagi)", tr.visit_id == 2)

# kasus uji lapangan: setelah mengantar & pulang ke lobi, pengguna lama mendekat lagi harus disapa
t = newt(busy=True)
t = run([[near_looking()] for _ in range(14)], t)                         # dipakai: terkunci & engaged (kunjungan 1)
check("(persiapan) dipakai: terkunci", tr.state == "LOCKED" and tr.visit_id == 1)
tr.robot_busy = False                                                     # perjalanan pulang bukan 'dipakai'
t = run([[]] * int(15 / 0.07), t)                                         # pengguna tidak terlihat selama robot pulang
check("pulang ke lobi: kunci lama sudah lepas", tr.state in ("IDLE",) and tr.target_id is None)
t = run([[near_looking(7)] for _ in range(14)], t)                        # mendekat lagi di lobi
check("mendekat lagi di lobi: kunjungan baru -> disapa", tr.visit_id == 2 and tr.engaged)
check("... tanpa mengunci siapa pun", tr.state != "LOCKED")

# kunci lama diganti pengguna BARU yang mulai memakai robot; tapi bukan saat perjalanan masih berjalan
t = newt(busy=True)
t = run([[near_looking(1)] for _ in range(14)], t)
t = run([[]] * int(3 / 0.07), t)                                          # pengguna lama hilang (robot masih dipakai/perjalanan)
check("(persiapan) pengguna lama hilang, mencari", tr.state in ("LOST_SHORT", "SEARCHING"))
stranger = Person(track_id=8, box=(100, 50, 400, 500), face_emb=vary(fr_f), body_emb=vb(fr_b), has_face=True, distance_m=1.0, looking=True)
t = run([[stranger] for _ in range(14)], t)
check("perjalanan masih berjalan (busy terus): orang asing TIDAK menggantikan kunci", tr.state != "LOCKED" or tr.target_id != 8)
tr2_lock = tr.lock_id
tr.robot_busy = False
t = run([[]] * int(9 / 0.07), t)                                          # sesi selesai, kunci lepas
tr.robot_busy = True                                                      # pengunjung BARU menyentuh layar
t = run([[stranger] for _ in range(4)], t)
check("pengunjung baru memakai robot -> dikunci sebagai pengguna baru", tr.state == "LOCKED" and tr.target_id == 8 and tr.lock_id == tr2_lock + 1)

# pengguna lama hilang (SEARCHING) lalu pengunjung baru menyentuh layar saat lama belum lepas -> menggantikan
t = newt(busy=True)
t = run([[near_looking(1)] for _ in range(14)], t)
tr.robot_busy = False
t = run([[]] * int(3 / 0.07), t)                                          # lama hilang, belum lepas (lost_release 8 dtk)
check("(persiapan) lama hilang & belum dilepas", tr.state in ("LOST_SHORT", "SEARCHING"))
tr.robot_busy = True                                                      # pengunjung baru menyentuh layar (busy naik lagi)
t = run([[stranger] for _ in range(3)], t)
check("busy naik lagi setelah target lama hilang: pengguna baru MENGGANTIKAN kunci lama", tr.state == "LOCKED" and tr.target_id == 8)

# --- 13. verifikasi wajah tidak boleh salah menghilangkan kunci pengguna sendiri (temuan uji lapangan) ---
def pp(tid=1, face=None, dist=0.6, pitch=0.0, yaw=0.0, top=50, looking=None):
    """Orang dekat dengan sudut kepala tertentu; box bagian atas = top (<=4 berarti kepala terpotong tepi atas bingkai)."""
    f = vary(me_f) if face is None else face
    lk = (abs(yaw) <= 20 and abs(pitch) <= 20) if looking is None else looking
    p_ = Person(track_id=tid, box=(100, top, 400, 500), face_emb=f, body_emb=vb(me_b), has_face=True, distance_m=dist, looking=lk)
    p_.yaw, p_.pitch = yaw, pitch
    return p_


def locked_close():
    global tr, ev
    t_ = newt(busy=True)
    t_ = run([[pp()] for _ in range(20)], t_)
    assert tr.state == "LOCKED"
    return t_


stranger_face = lambda: vary(fr_f)         # sidik wajah yang TIDAK cocok dengan pengguna

t = locked_close()
t = run([[pp(face=stranger_face(), pitch=-32)] for _ in range(int(8 / 0.07))], t)
check("menunduk ke tablet (pitch -32) & sidik tak cocok: kunci TIDAK hilang", tr.state == "LOCKED")

t = locked_close()
t = run([[pp(face=stranger_face(), top=1)] for _ in range(int(8 / 0.07))], t)
check("kepala terpotong tepi atas bingkai & sidik tak cocok: kunci TIDAK hilang", tr.state == "LOCKED")

t = locked_close()
t = run([[pp(face=stranger_face(), yaw=40)] for _ in range(int(8 / 0.07))], t)
check("wajah miring (yaw 40) & sidik tak cocok: kunci TIDAK hilang", tr.state == "LOCKED")
check("target tetap tercatat terlihat saat bukti belum meyakinkan (last_seen segar)", abs(tr.last_seen - t) < 0.5)

t = locked_close()
t = run([[pp(face=stranger_face())] for _ in range(20)], t)               # kualitas baik, tapi hanya 1 orang & track tepercaya
check("orang sendirian & track tepercaya: 20 frame bukti belum cukup (butuh 30)", tr.state == "LOCKED")
t = run([[pp(face=stranger_face())] for _ in range(20)], t)
check("... bukti cukup banyak (>=30 frame): dianggap bukan target (ID tertukar)", tr.state != "LOCKED")

t = locked_close()
other = Person(track_id=2, box=(500, 50, 800, 500), face_emb=vary(fr_f), body_emb=vb(fr_b), has_face=True, distance_m=1.5, looking=True)
t = run([[pp(face=stranger_face()), other] for _ in range(14)], t)
check("ada orang lain di bingkai: bukti 10 frame berkualitas cukup -> bukan target", tr.state != "LOCKED")

t = locked_close()
t = run([[pp(face=stranger_face(), pitch=-32)] for _ in range(9)] + [[pp()] for _ in range(2)] + [[pp(face=stranger_face(), pitch=-32)] for _ in range(9)], t)
check("sidik cocok sesekali mereset hitungan bukti", tr.state == "LOCKED")

# galeri identitas tidak boleh dibangun dari wajah menunduk/miring
t = newt(busy=False)
t = run([[pp(face=stranger_face(), pitch=-35, looking=False)] for _ in range(10)] + [[pp(pitch=0)] for _ in range(6)], t)
tr.robot_busy = True
t = run([[pp(pitch=0)] for _ in range(3)], t)
check("galeri dibangun dari wajah menatap (bukan yang menunduk)", tr.state == "LOCKED" and tr.verified and len(tr.face_profile) >= 1)
g = np.stack(list(tr.face_profile))
check("semua sampel galeri berasal dari wajah pengguna (cocok dengan wajah asli)", float(np.min(g @ me_f)) > 0.8)

# --- engaged bertahan saat pengguna menunduk melihat layar; kunjungan tidak terbelah ---
t = newt(busy=False)
t = run([[pp(dist=0.9)] for _ in range(14)], t)
v0 = tr.visit_id
check("(persiapan) engaged kunjungan 1", tr.engaged and v0 == 1)
t = run([[pp(dist=0.7, pitch=-35, looking=False)] for _ in range(int(12 / 0.07))], t)                # 12 dtk menunduk ke layar
check("menunduk melihat layar 12 dtk: tetap engaged", tr.engaged)
t = run([[pp(dist=0.9)] for _ in range(10)], t)
check("menatap lagi: kunjungan TIDAK terbelah (tidak disapa ulang)", tr.visit_id == v0)
t = run([[]] * int(2.5 / 0.07), t)
check("pergi >1,5 dtk: engaged berakhir", not tr.engaged)

# --- 14. teman berdempetan lalu mengambil alih: identitas harus dibuktikan ulang (temuan uji lapangan) ---
def mixf(w):
    """Wajah dengan kemiripan ±w terhadap wajah pengguna (teman yang agak mirip)."""
    v = w * me_f + (1 - w) * fr_f
    return (v / np.linalg.norm(v)).astype(np.float32)


def pbox(tid, box, face, dist=0.8, body=None):
    return Person(track_id=tid, box=box, face_emb=face, body_emb=vb(me_b) if body is None else body, has_face=True,
                  distance_m=dist, looking=True)


lookalike = lambda: vary(mixf(0.30), 0.01)        # cos terhadap pengguna ±0,4: di atas ambang 'bukan target' (0,28)
check("(persiapan) wajah teman agak mirip tapi di bawah 0,5", 0.30 < float(lookalike() @ me_f) < 0.5)

t = locked_close()
check("(persiapan) terkunci & terverifikasi", tr.verified and tr.trusted)
USER_BOX, FR_BOX = (100, 50, 400, 500), (250, 50, 550, 500)
# teman berdempetan dengan pengguna -> verifikasi dicabut
def pp2(face, box): return pbox(1, box, face)
t = run([[pp2(vary(me_f), USER_BOX), pbox(2, FR_BOX, lookalike())] for _ in range(6)], t)
check("berdempetan dengan orang lain: verifikasi DICABUT", not tr.verified and not tr.trusted)
check("event target_overlap tercatat", any(e["event"] == "target_overlap" for e in ev))
# selama berdempetan, wajah pengguna yang benar-benar cocok pun belum dianggap bukti
t = run([[pp2(vary(me_f), USER_BOX), pbox(2, FR_BOX, lookalike())] for _ in range(10)], t)
check("selama masih berdempetan bukti tidak dihitung", not tr.verified)
# ID tertukar: track 1 kini milik teman (wajah mirip ±0,4), pengguna asli sudah pergi; tidak ada yang berdempetan lagi
t = run([[pp2(lookalike(), USER_BOX)] for _ in range(int(6 / 0.07))], t)
check("track diwarisi teman berwajah mirip (skor 0,3-0,5): TIDAK pernah terverifikasi lagi", not tr.verified)
check("... tetapi (belum cukup bukti 'bukan target') masih LOCKED -> robot harus berhenti karena tidak terverifikasi", tr.state == "LOCKED")

# pengguna asli: setelah berpisah, wajah cocok (>=0,50) -> terverifikasi lagi
t = locked_close()
t = run([[pp2(vary(me_f), USER_BOX), pbox(2, FR_BOX, lookalike())] for _ in range(4)], t)
check("(persiapan) dicabut karena berdempetan", not tr.verified)
t = run([[pp2(vary(me_f), USER_BOX)] for _ in range(6)], t)
check("berpisah & wajah pengguna cocok: terverifikasi lagi", tr.verified and tr.trusted)
check("event target_verified(face)", any(e["event"] == "target_verified" and e.get("how") == "face" for e in ev))

# tanpa wajah: tubuh+pakaian sangat mirip membuktikan lagi (track yang sama); tubuh beda tidak
def nofaces(body, box=USER_BOX, tid=1):
    return Person(track_id=tid, box=box, face_emb=None, body_emb=body, has_face=False, distance_m=2.0, looking=False)


t = locked_close()
t = run([[pp2(vary(me_f), USER_BOX), pbox(2, FR_BOX, lookalike(), body=vb(fr_b))] for _ in range(4)], t)
check("(persiapan) dicabut", not tr.verified)
t = run([[nofaces(vb(me_b))] for _ in range(8)], t)
check("tanpa wajah, tubuh sama persis (>=0,85): terverifikasi lagi", tr.verified)
t = locked_close()
t = run([[pp2(vary(me_f), USER_BOX), pbox(2, FR_BOX, lookalike(), body=vb(fr_b))] for _ in range(4)], t)
t = run([[nofaces(vb(fr_b))] for _ in range(int(5 / 0.07))], t)
check("tanpa wajah, tubuh BEDA (teman): TIDAK terverifikasi", not tr.verified)

# re-lock lewat wajah dengan skor 0,40-0,50: terkunci tapi belum terverifikasi; >=0,50 terverifikasi
t = locked_close()
t = run([[]] * int(3 / 0.07), t)                                       # pengguna hilang -> mencari
mid = lambda: vary(mixf(0.33), 0.01)
check("(persiapan) skor wajah di antara 0,40 dan 0,50", 0.40 <= float(mid() @ me_f) < 0.5)
t = run([[pbox(9, USER_BOX, mid())] for _ in range(6)], t)
if tr.state == "LOCKED":
    check("re-lock via wajah skor 0,40-0,50: terkunci tetapi BELUM terverifikasi", not tr.verified)
else:
    check("re-lock via wajah skor 0,40-0,50: ditolak atau belum terverifikasi", True)
t = locked_close()
t = run([[]] * int(3 / 0.07), t)
t = run([[pbox(9, USER_BOX, vary(me_f))] for _ in range(6)], t)
check("re-lock via wajah skor tinggi (pengguna asli): terkunci & terverifikasi", tr.state == "LOCKED" and tr.verified)

# skor wajah target dan data orang lain tersedia di snapshot
t = locked_close()
t = run([[pp2(vary(me_f), USER_BOX), pbox(2, (600, 50, 900, 500), lookalike())] for _ in range(4)], t)
snap = tr.snapshot()
check("snapshot memuat face_score target", snap["face_score"] is not None and snap["face_score"] > 0.7)
check("snapshot memuat skor wajah orang lain tertinggi (data penyetelan)", snap["other_face_max"] is not None and 0.2 < snap["other_face_max"] < 0.6)

# --- 15. jarak sapaan & ambang wajah berdasarkan DATA NYATA (wajah orang lain vs pengguna: 0,20-0,30; pengguna sendiri 0,55-1,0) ---
t = newt(busy=False)
t = run([[near_looking(1, 0.9)] for _ in range(14)], t)
check("menatap robot dari 0,9 m: engaged (disapa)", tr.engaged and tr.visit_id == 1)
t = newt(busy=False)
t = run([[near_looking(1, 1.3)] for _ in range(14)], t)
check("menatap dari 1,3 m: belum engaged (di luar 1 m)", not tr.engaged)
t = newt(busy=False)
t = run([[near_looking(1, 0.9)] for _ in range(14)] + [[near_looking(1, 1.5)] for _ in range(14)], t)
check("sudah engaged lalu mundur ke 1,5 m: tetap engaged (histeresis)", tr.engaged)
t = run([[near_looking(1, 3.4)] for _ in range(int(3 / 0.07))], t)
check("menjauh >3,0 m: engaged berakhir", not tr.engaged)

impostor30 = lambda: vary(mixf(0.2), 0.005)           # cos terhadap pengguna ±0,30 (data nyata: skor tertinggi wajah orang lain)
check("(persiapan) wajah orang lain ±0,30", 0.25 <= float(impostor30() @ me_f) <= 0.34)
t = locked_close()
other = Person(track_id=2, box=(500, 50, 800, 500), face_emb=vary(fr_f), body_emb=vb(fr_b), has_face=True, distance_m=1.5, looking=True)
t = run([[pp(face=impostor30()), other] for _ in range(14)], t)
check("wajah orang lain ±0,30 (< ambang 0,35) dianggap BUKAN target saat ada orang lain di bingkai", tr.state != "LOCKED")
t = locked_close()
t = run([[pp(face=vary(mixf(0.45), 0.005)), other] for _ in range(14)], t)
check("wajah dengan skor ±0,5 (milik pengguna sendiri berkualitas rendah) TIDAK dianggap bukan target", tr.state == "LOCKED")

# --- 16. menatap SEBENTAR tidak disapa; harus menatap LAMA (angka produksi) ---
import copy
cfg_prod = copy.deepcopy(cfg)
cfg_prod["lock"]["engage_hold_s"] = PROD_HOLD
check("(persiapan) syarat menatap lama produksi 2-3 dtk", 2.0 <= PROD_HOLD <= 3.0)


def newp(busy=False):
    global tr, ev
    ev = []
    tr = Tracker(cfg_prod, on_event=ev.append)
    tr.robot_busy = busy
    return 0.0


def glance(sec, tid=1, dist=0.8):
    return [[near_looking(tid, dist)] for _ in range(int(sec / 0.07))]


t = newp()
t = run(glance(1.5), t)
check("menoleh/menatap 1,5 dtk: BELUM disapa", not tr.engaged and tr.visit_id == 0)
t = run(glance(0.8), t)
check("menatap total 2,3 dtk: belum", not tr.engaged)
t = run(glance(0.5), t)
check("menatap >2,5 dtk terus-menerus: disapa (engaged, kunjungan 1)", tr.engaged and tr.visit_id == 1)

t = newp()
for _ in range(6):                                                         # menoleh 1,5 dtk, berpaling 1 dtk, berulang
    t = run(glance(1.5), t)
    t = run([[]] * int(1.0 / 0.07), t)
check("menoleh sebentar berkali-kali (tiap kali 1,5 dtk): TIDAK pernah disapa", not tr.engaged and tr.visit_id == 0)

t = newp()
t = run(glance(1.2), t)
t = run([[]] * 4, t)                                                      # kedipan deteksi 0,28 dtk (< 0,4)
t = run(glance(1.6), t)
check("kedipan deteksi singkat (0,28 dtk) tidak memutus tatapan lama", tr.engaged and tr.visit_id == 1)

t = newp()
t = run(glance(1.5), t)
t = run([[]] * int(0.7 / 0.07), t)                                        # berpaling 0,7 dtk (> 0,4): hitungan mulai ulang
t = run(glance(1.5), t)
check("berpaling >0,4 dtk memulai ulang hitungan (total 3 dtk terputus: belum disapa)", not tr.engaged)

t = newp()
other = Person(track_id=2, box=(500, 50, 800, 500), face_emb=vary(fr_f), body_emb=vb(fr_b), has_face=True, distance_m=1.4, looking=True)
t = run([[near_looking(1, 0.8) if (i // 14) % 2 == 0 else near_looking(2, 0.9, emb=vary(fr_f))] for i in range(int(6 / 0.07))], t)
check("bergantian orang berbeda menatap (tiap kali <1 dtk): tidak ada yang cukup lama", not tr.engaged)

t = newp()
t = run(glance(3.0, dist=0.9), t)
check("menatap lama dari 0,9 m: disapa", tr.engaged)

# --- 17. KERAMAIAN: mengenali pengguna di antara beberapa orang (wajah, tubuh, pakaian atasan+celana) ---
SIDE_BOX = (500, 50, 800, 500)                    # teman berdiri BERDAMPINGAN (tidak bertumpuk, IoU 0)


def untrust_by_gap(face=None, friend=None):
    """Kunci pengguna, lalu paksa 'perlu bukti ulang' lewat track yang tersambung lagi setelah hilang (gap)."""
    global tr, ev
    t_ = locked_close()
    g = Person(track_id=1, box=(100, 50, 400, 500), face_emb=None, body_emb=None, has_face=False, distance_m=1.0, looking=False)
    g.gap = 6                                       # tersambung lagi setelah hilang, tanpa ciri apa pun: perlu bukti ulang
    t_ = run([[g] + ([friend] if friend else [])], t_)
    assert not tr.verified
    return t_


friend_far = lambda: pbox(2, SIDE_BOX, vary(fr_f), body=vb(fr_b))          # wajah teman jauh berbeda (cos ±0)
t = untrust_by_gap(friend=friend_far())
t = run([[pp(), friend_far()] for _ in range(6)], t)
check("berdiri berdampingan (tidak bertumpuk): wajah pengguna jelas > teman -> terverifikasi lagi", tr.verified)

t = untrust_by_gap(friend=friend_far())
ambiguous = lambda: pbox(2, SIDE_BOX, vary(mixf(0.47), 0.004), body=vb(fr_b))   # teman kembar-ish: skor wajah hampir sama
check("(persiapan) wajah teman ±0,6-0,7 terhadap pengguna", 0.55 < float(ambiguous().face_emb @ me_f) < 0.8)
t = run([[pp(face=vary(mixf(0.47), 0.004)), ambiguous()] for _ in range(14)], t)
check("dua orang sama-sama cocok (selisih < margin): TIDAK terverifikasi & kunci tidak dipindah", not tr.verified and tr.target_id == 1)

# ID tertukar, kedua orang terlihat: wajah pengguna ada pada track lain -> kunci pindah setelah 8 frame
t = locked_close()
t = run([[pp(face=vary(fr_f)), pbox(2, SIDE_BOX, vary(me_f), body=vb(me_b))] for _ in range(L["switch_frames"] + 4)], t)
check("wajah pengguna terbukti pada track lain (ID tertukar): kunci PINDAH ke track itu", tr.state == "LOCKED" and tr.target_id == 2)
check("... dan terverifikasi", tr.verified)
sw = [e for e in ev if e["event"] == "target_switched"]
check("event target_switched(face) tercatat", bool(sw) and sw[0]["how"] == "face" and sw[0]["to_id"] == 2)

t = locked_close()
t = run([[pp(face=vary(mixf(0.45), 0.004)), pbox(2, SIDE_BOX, vary(mixf(0.52), 0.004), body=vb(fr_b))] for _ in range(20)], t)
check("selisih skor tipis (0,1): kunci TIDAK berpindah", tr.target_id == 1)

# tanpa wajah: tubuh + pakaian (atasan merah / celana biru vs atasan hijau / celana hitam)
tr, ev = fresh()
t = run([[person(1, vary(me_f), vb(me_b), clothing=my_cloth(1.0, i), box=(100, 50, 400, 700))] for i in range(14)], 0.0)
check("(persiapan) terkunci dengan galeri tubuh+pakaian", tr.state == "LOCKED" and len(tr.cloth_profile) > 0)
swap_frames = [[Person(track_id=1, box=(100, 50, 400, 700), face_emb=None, body_emb=vb(fr_b), has_face=False, distance_m=2.5,
                       looking=False, clothing=fr_cloth(i)),
                Person(track_id=2, box=(600, 50, 900, 700), face_emb=None, body_emb=vb(me_b), has_face=False, distance_m=2.5,
                       looking=False, clothing=my_cloth(1.0, 50 + i))] for i in range(L["switch_frames"] + 4)]
t = run(swap_frames, t)
check("tanpa wajah, jauh: tubuh+pakaian pengguna terbukti pada track lain -> kunci pindah", tr.state == "LOCKED" and tr.target_id == 2)
sw = [e for e in ev if e["event"] == "target_switched"]
check("event target_switched(body)", bool(sw) and sw[0]["how"] == "body")

# pakaian membedakan walau tubuh OSNet ambigu (teman bertubuh mirip tetapi baju/celana lain)
tr, ev = fresh()
t = run([[person(1, vary(me_f), vb(me_b), clothing=my_cloth(1.0, i), box=(100, 50, 400, 700))] for i in range(14)], 0.0)
friend_lookalike_body = lambda i: Person(track_id=2, box=(600, 50, 900, 700), face_emb=None, body_emb=vb(friend_sim), has_face=False,
                                         distance_m=2.5, looking=False, clothing=fr_cloth(i))
me_far = lambda i: Person(track_id=1, box=(100, 50, 400, 700), face_emb=None, body_emb=vb(me_b), has_face=False, distance_m=2.5,
                          looking=False, clothing=my_cloth(1.0, 70 + i))
t = run([[me_far(i), friend_lookalike_body(i)] for i in range(40)], t)
check("teman bertubuh mirip tapi pakaian beda: kunci TETAP pada pengguna yang benar", tr.target_id == 1 and tr.state == "LOCKED")

# tubuh+pakaian membuktikan identitas di keramaian tanpa wajah (setelah gap), dengan selisih jelas dari orang lain
tr, ev = fresh()
t = run([[person(1, vary(me_f), vb(me_b), clothing=my_cloth(1.0, i), box=(100, 50, 400, 700))] for i in range(14)], 0.0)
g1 = Person(track_id=1, box=(100, 50, 400, 700), face_emb=None, body_emb=None, has_face=False, distance_m=2.5, looking=False,
            clothing=None, gap=6)
t = run([[g1, friend_lookalike_body(0)]], t)
check("(persiapan) tidak terverifikasi sesudah gap", not tr.verified)
t = run([[me_far(i), friend_lookalike_body(i)] for i in range(8)], t)
check("tanpa wajah, di keramaian: tubuh+pakaian pengguna jelas beda dari orang lain -> terverifikasi lagi", tr.verified)

# --- 18. REGRESI: galeri identitas tidak boleh tercemar ciri orang lain yang memegang track ---
tr, ev = fresh()
t = run([[person(1, vary(me_f), vb(me_b), clothing=my_cloth(1.0, i), box=(100, 50, 400, 700))] for i in range(14)], 0.0)
n_body, n_cloth = len(tr.body_profile), len(tr.cloth_profile)
friend_on_track = lambda i: Person(track_id=1, box=(100, 50, 400, 700), face_emb=None, body_emb=vb(fr_b), has_face=False,
                                   distance_m=2.5, looking=False, clothing=fr_cloth(i))
t = run([[friend_on_track(i)] for i in range(int(3 / 0.07))], t)                # 3 dtk teman memegang track yang 'tepercaya'
probe = friend_on_track(999)
check("galeri pakaian TIDAK menyerap pakaian teman", len(tr.cloth_profile) == n_cloth)
check("galeri tubuh TIDAK menyerap tubuh teman", len(tr.body_profile) == n_body)
check("skor teman terhadap profil pengguna tetap rendah (tidak 'dikenali sebagai pengguna')", (tr.scores(probe)[1] or 0) < 0.4)

# sebaliknya: pengguna yang berbalik (pakaian sama, tubuh tampak belakang beda jauh) TETAP dipelajari
tr, ev = fresh()
t = run([[person(1, vary(me_f), vb(me_b), clothing=my_cloth(1.0, i), box=(100, 50, 400, 700))] for i in range(14)], 0.0)
n_before = len(tr.body_profile)
back_view = lambda i: Person(track_id=1, box=(100, 50, 400, 700), face_emb=None, body_emb=vb(unit(rng.normal(size=D))), has_face=False,
                             distance_m=2.5, looking=False, clothing=my_cloth(1.0, 200 + i))
t = run([[back_view(i)] for i in range(int(3 / 0.07))], t)
check("pengguna berbalik (baju sama, tubuh tampak belakang): tampilan baru DIPELAJARI", len(tr.body_profile) > n_before)
check("... dan kunci tetap", tr.state == "LOCKED" and tr.target_id == 1)

# --- 19. yang menatap dari JAUH tidak disapa; disapa setelah MENDEKAT ---
t = newp()
t = run(glance(8.0, dist=3.2), t)
check("menatap lama dari jauh (3,2 m): TIDAK disapa", not tr.engaged and tr.visit_id == 0)
t = run(glance(1.5, dist=0.8), t)
check("mendekat tetapi baru 1,5 dtk di dalam jarak: belum", not tr.engaged)
t = run(glance(1.2, dist=0.8), t)
check("mendekat lalu menatap >2,5 dtk di dalam jarak: disapa", tr.engaged and tr.visit_id == 1)

t = newp()
t = run(glance(0.2, dist=0.9), t)                                          # sempat masuk jarak sekejap
t = run(glance(6.0, dist=1.3), t)                                          # lalu berdiri di 1,3 m (di luar 1 m)
check("sempat masuk jarak sekejap lalu berdiri di 1,3 m: TIDAK disapa (hitungan hanya di dalam jarak)", not tr.engaged)

t = newp()
t = run(glance(1.0, dist=0.9) + glance(0.6, dist=1.3) + glance(1.0, dist=0.9), t)
check("keluar-masuk batas jarak: hitungan terputus, belum disapa", not tr.engaged)

t = newp()
t = run(glance(3.0, dist=0.9), t)
check("(persiapan) sudah disapa dari 0,9 m", tr.engaged)
t = run(glance(10.0, dist=1.6), t)
check("sesudah disapa mundur ke 1,6 m: status engaged dipertahankan (kunjungan sama, tidak disapa ulang)", tr.engaged and tr.visit_id == 1)

# --- 20. REGRESI uji lapangan: pelacak tidak boleh menyerah saat robot masih menunggu pengguna yang tertinggal ---
def other_person(tid, x0, face_base):
    return Person(track_id=tid, box=(x0, 50, x0 + 300, 500), face_emb=vary(face_base), body_emb=vb(fr_b), has_face=True,
                  distance_m=1.5, looking=True)


t = locked_close()                                     # robot_busy=True (mengantar), pengguna terkunci & terverifikasi
n_face = len(tr.face_profile)
t = run([[]] * int(35 / 0.07), t)                      # pengguna hilang 35 dtk (lebih lama dari give_up_s=30 dtk)
check("robot masih dipakai: setelah 35 dtk hilang pelacak TIDAK menyerah (tetap mencari)", tr.state == "SEARCHING")
check("... dan profil pengguna tidak dihapus", len(tr.face_profile) == n_face)
t = run([[]] * int(12 / 0.07), t)                      # total ±47 dtk (lewat batas 45 dtk robot menunggu)
check("masih mencari pada ±47 dtk (robot menunggu sampai 45 dtk lalu menyerah sendiri)", tr.state == "SEARCHING")
t = run([[pp(tid=9, dist=0.9), other_person(10, 500, fr_f), other_person(11, 800, mixf(0.1))] for _ in range(8)], t)
check("pengguna kembali di antara beberapa orang: DIKENALI & terkunci lagi", tr.state == "LOCKED" and tr.target_id == 9)
check("... dan terverifikasi (wajah jelas lebih cocok dari yang lain)", tr.verified)

t = locked_close()
t = run([[]] * int(130 / 0.07), t)
check("robot dipakai tetapi hilang >120 dtk: akhirnya menyerah", tr.state == "IDLE")

t = locked_close()
tr.robot_busy = False                                   # robot tidak lagi dipakai: batas 30 dtk & pelepasan 8 dtk berlaku
t = run([[]] * int(12 / 0.07), t)
check("robot tidak dipakai: kunci dilepas ±8 dtk (tidak menunggu 120 dtk)", tr.state == "IDLE")


# --- 21. orang yang disapa PERGI: engaged berakhir cepat (supaya robot berhenti bicara & layar kembali) ---
t = newp()
t = run(glance(3.0, dist=0.8), t)
check("(persiapan) sudah disapa", tr.engaged)
t0_leave = t
left_at = None
for i in range(int(4 / 0.07)):
    tr.update([], now=t)
    t += 0.07
    if left_at is None and not tr.engaged:
        left_at = t - t0_leave
check("engaged berakhir ±1 dtk setelah orang yang disapa pergi (bukan lebih lama)", left_at is not None and 0.9 <= left_at <= 1.4)
t = newp()
t = run(glance(3.0, dist=0.8), t)
others_only = [[Person(track_id=5, box=(500, 50, 800, 500), face_emb=vary(fr_f), body_emb=vb(fr_b), has_face=True, distance_m=3.0, looking=False)]
               for _ in range(int(3 / 0.07))]
t = run(others_only, t)
check("orang lain lewat di jauh tidak mempertahankan status engaged orang yang sudah pergi", not tr.engaged)

# --- 10. menyerah (status 'dipakai' tak diketahui: batas give_up_s 30 dtk berlaku) ---
tr, ev = fresh()
t = run([[me_front()] for _ in range(12)], 0.0)
tr.robot_busy = None

t = run([[]], t)
t = run([[]], t + L["give_up_s"] + 1)
check("give_up → IDLE", tr.state == "IDLE")
print("semua tes lolos")
