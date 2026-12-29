---
title: "Protokol data baru: suara dan interaksi robot Tela"
subtitle: "Revisi 3, 27 November 2026. Satu penutur (Rio). Belum ada data yang diambil."
---

# 1. Tingkat derau (desibel)
Diukur di posisi **mikrofon robot**, satuan dB(A), aplikasi pengukur suara yang sama di satu HP, respons lambat, selama 10 detik, saat tidak ada yang berbicara.

| Nama | Target di mikrofon | Boleh | Cara |
|---|---|---|---|
| Tenang | suara ruangan apa adanya | maksimal 48 dB(A) | tanpa speaker; catat angka terukur |
| Sedang | 55 dB(A) | 53 - 57 | putar rekaman keramaian, atur volume |
| Ramai | 65 dB(A) | 63 - 67 | putar rekaman yang sama, volume dinaikkan |

- Ukur sebelum tiap blok derau dan tulis di kolom `dba_terukur`.
- Posisi speaker derau dan rekaman yang diputar tidak diubah.
- Bila ruangan tenang sudah di atas 48 dB(A), cari waktu atau ruang lain.
- HP tidak terkalibrasi; sebutkan nama HP dan aplikasi di laporan.

# 2. Jarak
0,5; 1,0; 1,5 meter dari mikrofon robot ke mulut Rio (berdiri, menghadap robot). Tandai lantai dengan lakban. Rio bicara dengan volume normal yang sama di semua jarak (tidak dikeraskan saat jauh atau ramai).

# 3. Kalimat uji (sama di setiap kombinasi)
| No | Kalimat | Maksud yang diharapkan | Robot berangkat? | Kata |
|---|---|---|---|---|
| 1 | Antarkan saya ke Pak Rian | minta diantar (dosen Elektro) | Ya | 5 |
| 2 | Di mana ruangan Pak Yani? | tanya lokasi (dosen Komputer) | Tidak | 5 |
| 3 | Tolong antar saya ke Bu Fanda | minta diantar (kalimat sopan) | Ya | 6 |
| 4 | Antar saya ke Lobi | minta diantar ke ruang | Ya | 4 |
| 5 | Ruangan apa saja yang bisa dituju? | tanya daftar tujuan | Tidak | 6 |

# 4. Jumlah data
| Uji | Rancangan | Jumlah | Formulir |
|---|---|---|---|
| U1 Suara Rio | 3 derau x 3 jarak x 5 kalimat | 45 ucapan (5 per kombinasi, tiap kalimat 9 kali) | 1_suara.csv |
| U2 Dengar suara robot | DIBATALKAN atas keputusan peneliti (27 Nov) | 0 | - |
| U3 Sapaan kamera | 3 jarak x (3 menatap + 3 tidak menatap), urutan acak per jarak, tanpa derau tambahan | 18 (3 per kombinasi) | 3_sapaan_kamera.csv |
| U4 Pengguna hilang | 4 skenario x 1 (termasuk diganti orang lain, perlu orang kedua), robot nyata; hanya demonstrasi, bukan statistik | 4 perjalanan | 4_pengguna_hilang.csv |
| U5 Orang menghalangi | 1 kali, robot nyata; orang bukan pengguna berdiri di jalur lalu minggir (deteksi LiDAR) | 1 kejadian | 5_orang_menghalangi.csv |

Perkiraan: sekitar 1 sampai 1,5 jam seluruhnya.

# 5. Aturan
- Satu konfigurasi robot (dua Jetson), tidak diubah selama pengambilan. Kamera MATI selama uji suara dan dengar (sapaan otomatis akan mengganggu rekaman); menyala hanya pada uji sapaan dan pengguna hilang.
- Ikuti urutan nomor di formulir.
- Setiap kalimat diucapkan **satu kali**. Tidak tertangkap = dicatat 0, tidak diulang.
- Diulang hanya bila ada gangguan jelas (orang lain bicara, alat mati), tulis alasannya.
- Uji suara memakai mode simulasi navigasi: robot diam, gerak hanya tampak di peta layar (mengikuti lorong, dipercepat 2 m per detik, sehingga waktu tempuhnya BUKAN data). Gerak robot nyata hanya dicoba sekali di akhir.

# 6. Ukuran hasil
| Ukuran | Definisi |
|---|---|
| Tingkat tangkap | ucapan tertangkap / 45, dirinci per jarak dan derau |
| WER | (ganti + hapus + sisip) / kata kalimat acuan. Dilaporkan untuk yang tertangkap, dan untuk semua (tidak tertangkap = 100%) |
| Perintah benar | maksud dan tujuan sesuai tabel kalimat / semua ucapan |
| Salah gerak | robot akan berangkat padahal seharusnya tidak, atau ke tujuan salah |
| Latensi | akhir ucapan sampai suara pertama robot (median, minimum, maksimum) |
| Jarak efektif | jarak terjauh dengan perintah benar minimal 4 dari 5, pada tiap derau (batas ditetapkan sebelum pengambilan) |
| Sapaan | disapa saat menatap; salah sapa saat tidak menatap; jeda |
| Pengguna hilang | berhenti, jeda, keputusan sesuai skenario |

# 7. Batas kesimpulan (wajib ditulis)
Satu penutur, 5 data per kombinasi: hasil menggambarkan sistem dengan suara Rio di ruang uji, bukan pengguna umum. Aplikasi sengaja menolak ucapan pelan, sehingga jarak tangkap dipengaruhi pengaturan itu. Jarak uji hanya sampai 1,5 m, jadi batas terjauh sistem tidak diuji. Sapaan pada kode dibatasi sekitar 1,5 - 1,6 m.

# 8. Sebelum mulai
1. Perekam otomatis (alat/rekam_suara.sh, lihat alat/LANGKAH.md) dipasang ke robot dan dicoba dengan 3 ucapan.
2. Kamera Jetson 2 dinyalakan dan dicek.
3. Coba 3 ucapan untuk memastikan alur.
