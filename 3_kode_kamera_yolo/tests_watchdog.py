"""Tes penjaga kemacetan: python tests_watchdog.py"""
import time

from guide.watchdog import Watchdog


def check(name, cond):
    print(("OK   " if cond else "GAGAL"), name)
    if not cond:
        raise SystemExit(1)


tripped = []
w = Watchdog(1.0, "uji", on_trip=lambda: tripped.append(time.time()), log=lambda m: None)
for _ in range(12):                      # ditendang tiap 0,2 dtk selama 2,4 dtk: tidak boleh terpicu
    time.sleep(0.2)
    w.kick()
check("proses sehat (ditendang berkala) tidak dipicu", not tripped)
t0 = time.time()
time.sleep(2.0)                          # berhenti menendang = macet
check("macet > batas: terpicu", len(tripped) == 1)
check("terpicu dalam waktu wajar (<= batas + 1 dtk)", tripped and tripped[0] - t0 < 2.0)
time.sleep(1.5)
check("terpicu sekali saja", len(tripped) == 1)

t2 = []
w2 = Watchdog(0.8, "jeda", on_trip=lambda: t2.append(1), log=lambda m: None)
w2.paused = True
time.sleep(2.0)
check("dijeda: tidak terpicu", not t2)
w2.paused = False
w2.kick()
time.sleep(0.4)
check("setelah dilanjutkan & ditendang: tidak langsung terpicu", not t2)
w2.stop()
time.sleep(1.5)
check("dihentikan: tidak pernah terpicu", not t2)
print("semua tes watchdog lolos")
