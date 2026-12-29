"""
Pre-cache ucapan UI Robot Pemandu v9 versi SUPER CERIA & PENUH ENERGI
"""
import sys
from pathlib import Path

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR / "src") not in sys.path:
    sys.path.insert(0, str(BASE_DIR / "src"))

import supertonic_tts
from v8_backend import DOSEN

daftar_ucapan = [
    # Layar Awal / Sapaan
    "Halo semuanya! Selamat datang di Telkom University! Wah, senang banget bisa berjumpa dengan Anda hari ini. Perkenalkan, saya Cleo, robot pemandu pintar yang siap menemani perjalanan Anda. Silakan pilih tujuan di layar, atau tekan tombol bicara kalau ingin mengobrol langsung dengan saya ya!",
    "Halo! Saya Cleo, robot pemandu kampus Telkom University Surabaya. Senang sekali Anda menyapa saya! Ada yang bisa saya bantu?",
    "Asik! Silakan pilih jurusan atau area yang ingin Anda tuju. Kita punya gedung Teknik Komputer, Teknik Elektro, dan juga area Lobi utama. Mau menuju ke mana hari ini?",
    "Hai hai! Senang sekali Anda ingin mengobrol dengan saya. Langsung saja tekan tombol mikrofon di layar, lalu tanyakan apa saja yang ingin Anda ketahui ya. Saya siap mendengarkan!",
    "Pilihan keren! Anda memilih jurusan Teknik Komputer. Di jurusan ini ada banyak dosen hebat dan ruangan praktikum yang canggih lho. Yuk, silakan pilih nama dosen yang ingin Anda temui di layar!",
    "Mantap sekali! Anda memilih jurusan Teknik Elektro. Di sini terdapat laboratorium robotika dan sistem kontrol yang sangat menarik. Yuk, silakan pilih nama dosen yang ingin Anda temui di layar!",
    "Anda memilih Lobi utama kampus. Di sana terdapat area tunggu yang nyaman dan pusat informasi. Silakan tekan tombol Mulai Navigasi jika ingin saya antarkan sekarang!",
    # Navigasi & Selesai
    "Siap, dengan senang hati! Yuk ikuti langkah saya menuju area Lobi utama kampus. Harap tetap berhati-hati saat berjalan ya!",
    "Baik, siap! Navigasinya kita batalkan dulu ya. Santai saja, silakan pilih kembali tujuan yang diinginkan di layar kapan pun Anda siap!",
    "Horeee, kita sudah tiba di Teknik Komputer! Perjalanan kita sampai dengan aman dan lancar. Semoga urusan Anda menyenangkan ya. Jika butuh bantuan lagi, panggil saya kembali. Terima kasih banyak!",
    "Horeee, kita sudah tiba di Teknik Elektro! Perjalanan kita sampai dengan aman dan lancar. Semoga urusan Anda menyenangkan ya. Jika butuh bantuan lagi, panggil saya kembali. Terima kasih banyak!",
    "Horeee, kita sudah tiba di Lobi! Perjalanan kita sampai dengan aman dan lancar. Semoga urusan Anda menyenangkan ya. Jika butuh bantuan lagi, panggil saya kembali. Terima kasih banyak!",
]

departments = {'computer': 'Teknik Komputer', 'electrical': 'Teknik Elektro'}
for dept_key, full_name, nickname, _ in DOSEN:
    dept_name = departments[dept_key]
    teks_pilih = f"Pilihan yang tepat! Anda memilih {nickname}, {full_name}, dosen kebanggaan {dept_name}. Ruangan beliau sudah siap untuk kita tuju nih. Silakan langsung tekan tombol Mulai Navigasi ya, biar saya antarkan dengan aman!"
    teks_antar = f"Yeee, asik! Yuk langsung ikuti langkah saya ya. Saya akan memandu Anda menuju ruangan {nickname} di ruang {dept_name}. Tetap berjalan di dekat saya dan mari kita berangkat!"
    daftar_ucapan.append(teks_pilih)
    daftar_ucapan.append(teks_antar)

print("=" * 65)
print(f"  ⚡ PRE-CACHING {len(daftar_ucapan)} UCAPAN SUPER CERIA & ENERJIK")
print("=" * 65)

for idx, kalimat in enumerate(daftar_ucapan, 1):
    p = supertonic_tts.synthesize_to_file(kalimat)
    print(f"[{idx:02d}/{len(daftar_ucapan)}] Cached: \"{kalimat[:45]}...\" -> {p.name}")

print("=" * 65)
print("✓ Semua ucapan ceria & enerjik berhasil di-cache!")
