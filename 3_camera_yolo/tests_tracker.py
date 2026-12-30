"""Tes tracker dengan gerakan sintetis (tanpa kamera): python tests_tracker.py"""
import numpy as np

from guide.tracker import Tracker

rng = np.random.default_rng(1)


def box(cx, cy=360, w=120, h=300):
    return [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2]


def det(centers, conf=0.9, noise=2.0):
    b = np.array([box(c) for c in centers], np.float32).reshape(-1, 4)
    b += rng.normal(0, noise, b.shape).astype(np.float32)
    return b, np.full(len(centers), conf, np.float32)


def check(name, cond):
    print(("OK   " if cond else "GAGAL"), name)
    if not cond:
        raise SystemExit(1)


# 1. satu orang berjalan: ID tetap, baru muncul setelah min_hits
tr = Tracker()
ids, first = [], None
for f in range(40):
    out = tr.update(*det([200 + 8 * f]))
    if out and first is None:
        first = f
    ids += [t.track_id for t in out]
check("ID baru setelah min_hits (frame ke-2)", first == 1)
check("satu orang berjalan: ID konstan", len(set(ids)) == 1)

# 2. kedipan deteksi 2 frame: tetap satu ID, dilaporkan coasting lalu kembali
tr = Tracker()
seen, coasts = [], 0
for f in range(60):
    c = 300 + 3 * f
    if f in (30, 31):
        out = tr.update(*det([]))
        coasts += sum(t.coasting for t in out)
    else:
        out = tr.update(*det([c]))
    seen += [t.track_id for t in out]
check("kedipan 2 frame: ID tidak berubah", len(set(seen)) == 1)
check("kedipan dilaporkan sebagai coasting (bukan hilang)", coasts == 2)

# 3. hilang lebih lama dari coast_frames: tidak dilaporkan; kembali di dekat posisi → ID sama
tr = Tracker()
ids = []
for f in range(20):
    ids += [t.track_id for t in tr.update(*det([400]))]
reported = 0
for f in range(8):
    reported += len(tr.update(*det([])))
check("hilang >coast_frames: tidak dilaporkan terus-menerus", reported == 3)
out = tr.update(*det([400]))
check("kembali (<max_age) → ID lama", out and out[0].track_id == ids[0])

# 4. hilang lebih dari max_age → ID baru
tr = Tracker(max_age=10)
for f in range(10):
    first_id = [t.track_id for t in tr.update(*det([400]))] or [None]
for f in range(15):
    tr.update(*det([]))
out = []
for f in range(4):
    out = tr.update(*det([400]))
check("hilang >max_age → ID baru", out and out[0].track_id != first_id[-1])

# 5. dua orang berpapasan: ID tidak tertukar (kecepatan berlawanan)
tr = Tracker()
a_ids, b_ids = set(), set()
for f in range(50):
    ca, cb = 150 + 14 * f, 850 - 14 * f
    out = tr.update(*det([ca, cb]))
    if abs(ca - cb) < 160:      # saat kotak saling menimpa penentuan "siapa itu siapa" tidak bermakna
        continue
    for t in out:
        cx = (t.box[0] + t.box[2]) / 2
        (a_ids if abs(cx - ca) < abs(cx - cb) else b_ids).add(t.track_id)
check("papasan: ID orang A konstan", len(a_ids) == 1)
check("papasan: ID orang B konstan", len(b_ids) == 1)
check("papasan: A≠B dan tidak tertukar", a_ids != b_ids)

# 6. deteksi skor rendah mempertahankan track yang sudah mapan, tidak membuka track baru
tr = Tracker()
for f in range(10):
    tr.update(*det([500]))
out = tr.update(*det([500], conf=0.25))
check("skor rendah mempertahankan track (tidak coasting)", out and not out[0].coasting)
tr2 = Tracker()
for f in range(5):
    out2 = tr2.update(*det([500], conf=0.25))
check("skor rendah tidak membuka track baru", not out2)

# 7. dua deteksi sangat berdekatan sekali (false positive 1 frame) tidak membuat ID
tr = Tracker()
for f in range(15):
    tr.update(*det([300]))
before = tr._next
tr.update(*det([300, 900]))      # kedipan false positive hanya 1 frame
tr.update(*det([300]))
tr.update(*det([300]))
check("false positive 1 frame tidak menghabiskan ID", tr._next == before)
print("semua tes tracker lolos")
