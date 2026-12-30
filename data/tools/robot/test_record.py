"""Uji perekam tanpa robot: parser log dan WER."""
import record as r
log = """[UI Click] /api/voice/start -> {}
[MIC] dibuka: x
[MIC] ucapan 2.1 dtk, tingkat 0.123, batas 0.045 (acuan keramaian 0.004)
NAVIGASI SIMULASI disiapkan: Dr. Moch. Iskandar Riansyah, S.ST., M.T. -> wp_elektro

Anda: Antarkan saya ke Pak Rian.
Intent: navigate
Robot: Baik, saya antar ke meja Pak Rian.
[WAKTU] Whisper 1.0s | jawaban 0.0s | suara mulai 0.1s setelah jawaban | dari ucapan selesai sampai suara pertama 1.1s
"""
h = r.urai(log)
assert h['tertangkap'] == 1 and h['maksud'] == 'navigate' and h['stt_s'] == '1.0' and h['sampai_suara_pertama_s'] == '1.1' and 'wp_elektro' in h['tujuan'], h
assert r.salah('Antarkan saya ke Pak Rian', h['transkrip']) == (0, 5)
assert r.salah('Antar saya ke Lobi', 'antar ke lobby') == (2, 4)
assert r.salah('Antar saya ke Lobi', '') == (4, 4)
h = r.urai("[UI Click] /api/voice/start -> {}\n[MIC] diabaikan: tingkat bicara 0.030 < batas 0.045 (minimum)\n[MIC] tak ada ucapan: puncak 0.03\n")
assert h['tertangkap'] == 0 and h['ditolak_level'] == 1 and h['tingkat_suara'] == '0.030' and h['transkrip'] == '', h
print('uji parser dan WER: LULUS')
# potongan interaksi tidak boleh terpotong oleh baris "POST /api/voice/start" (galat yang ditemukan pada uji menyeluruh)
import tempfile, os, pathlib
f = pathlib.Path(tempfile.mkdtemp()) / 'a.log'
f.write_text("[UI Click] /api/voice/start -> {}\n[UI Event] POST /api/voice/start HTTP/1.1\n" + log.split('\n', 1)[1])
r.log_path = lambda: f
assert r.urai(r.tunggu_interaksi(0))['maksud'] == 'navigate'
print('uji potongan interaksi: LULUS')
# tombol yang ditekan sebelum alat siap untuk baris berikut tidak boleh terlewat (galat blok 1, 27 Nov)
satu = lambda t: "[UI Click] /api/announce -> {'kind': 'talk'}\n[UI Click] /api/voice/start -> {}\n[MIC] ucapan 1.0 dtk, tingkat 0.2, batas 0.045\n\nAnda: %s\nIntent: chat\nRobot: x\n[WAKTU] Whisper 0.8s | jawaban 0.0s | a | dari ucapan selesai sampai suara pertama 0.8s\n" % t
f.write_text(satu('kalimat satu é…') + satu('kalimat dua') + satu('kalimat tiga'))
awal, dapat = 0, []
for _ in range(3):
    dapat.append(r.urai(r.tunggu_interaksi(awal, 5, True))['transkrip']); awal = r.akhir_terakhir
assert dapat == ['kalimat satu é…', 'kalimat dua', 'kalimat tiga'], dapat
print('uji tombol tidak terlewat: LULUS')
