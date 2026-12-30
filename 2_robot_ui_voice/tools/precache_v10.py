"""Siapkan cache suara robot untuk semua kalimat tetap (sekali; hasil tersimpan permanen di audio/tts_cache)."""
import sys, time
sys.path.insert(0, 'src')
from v8_backend import Backend
b = Backend()
t = time.time()
while not b.controller.health()['bridge'] and time.time() - t < 15:
    time.sleep(0.2)
b._prewarm_speech()
b.controller.shutdown()
print('PRECACHE SELESAI', flush=True)
