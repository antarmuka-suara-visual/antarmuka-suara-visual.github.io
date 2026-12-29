# Sesi uji suara Rio, 27 November 2026 (45 ucapan, 1 penutur)
Derau terukur di mikrofon: tenang 48, sedang 56, ramai 67 dB(A) (HP tidak terkalibrasi; sekali ukur per tingkat). Jarak 0,5 / 1,0 / 1,5 m. Aplikasi mode simulasi, kamera mati, mikrofon Brio penguatan 125%.
Tabel dibuat ulang dengan: python3 alat/olah.py

## Penyimpangan dari protokol (wajib ditulis)
1. No 3 dan 5 direkam ulang: alat gagal menyimpan audio percobaan pertama (hasil pertama juga benar; disimpan di dikeluarkan.csv). Tombol terlewat karena jeda alat; diperbaiki sebelum no 6.
2. No 6 percobaan pertama dikeluarkan: ucapan yang terekam bukan kalimat uji (keputusan peneliti); direkam di sesi berikutnya.
3. Jeda sesi beberapa jam setelah blok 1, dan Jetson 1 di-restart antara no 11 dan 12 (penguatan mikrofon dikembalikan 125%).
4. No 21-25: semula tercatat sebagai 1,5 m (56 dB); jarak sebenarnya 0,5 m menurut peneliti, dikoreksi (berkas sebelum koreksi disimpan). No 16-20 direkam sesudahnya pada 1,5 m.
5. Urutan blok mengikuti peneliti (pada 56 dB: 0,5; 1,0; 1,5), bukan urutan acak di formulir.
6. No 19: peneliti memastikan kalimat benar diucapkan; hasil salah kenal dihitung.
7. No 32: robot merespons sendiri pada bunyi pendek (67 dB; kejadian.csv, audio_kejadian/). Yang dihitung ucapan pertama penutur dari log; audio tidak ada (44/45 audio).
8. Baris pertama beberapa blok punya batas tangkap lebih tinggi (0,160) daripada biasanya (0,045-0,12).

## Batas kesimpulan
5 ucapan per kombinasi, satu penutur: selang kepercayaan sangat lebar. Jangan klaim perbedaan antar kombinasi sebagai signifikan.

# Sesi uji sapaan kamera, 27 November 2026 (18 percobaan, 1 orang: Rio)
3 jarak x (3 menatap + 3 tidak menatap), urutan acak per jarak. Derau mati, aplikasi mode simulasi, kamera Brio, persepsi di Jetson 2.
Aba-aba 1 bip = masuk, 2 bip (10 s kemudian) = keluar; jeda antar percobaan 20 s. "Disapa" = log aplikasi mencatat sapaan dalam jendela 10 s.
Jeda dihitung SEJAK BIP, sehingga termasuk waktu berjalan ke titik dan syarat menatap 1,5 s: bukan waktu respons sistem murni.
Arah pandang dilakukan peserta sesuai daftar dan tidak diverifikasi alat. Satu percobaan awal (0,5 m, menatap) tidak dihitung.
Batas sapaan pada kode sekitar 1,5-1,6 m, sehingga 1,5 m berada di tepi batas.
Memori Jetson 2 tersisa sekitar 145 MB saat kamera, suara, dan LLM menyala bersamaan. Uji suara dilakukan dengan kamera MATI.
Jarak menurut kamera saat sapaan (log_kamera_jetson2.txt, person_engaged): lakban 0,5 m -> 0,79 / 0,78 / 0,82 m; lakban 1,0 m -> 1,31 / 1,19 / 1,26 m.
Kamera membaca sekitar 0,2-0,3 m lebih jauh daripada lakban. Pada 1,5 m (perkiraan sekitar 1,75 m menurut kamera) di atas batas 1,5 m,
dan tidak ada satu pun kejadian person_engaged di blok itu. Penjelasan ini sesuai data tetapi jarak kamera pada blok 1,5 m tidak tercatat.

# Uji pengguna dikunci/hilang, mode SIMULASI, 28 November 2026 (sim_02, 1 perjalanan, 3 orang)
Aplikasi simulasi (SIM_SPEED 0.3, robot fisik diam), kamera dan persepsi asli (Jetson 2). Sudut Brio diatur ulang hari ini (beda dari uji sapaan 27 Nov).
Percobaan sebelumnya: uji_diam_01 (uji perekam) dan sim_01 (dihapus atas permintaan peneliti: orang kedua tidak sampai robot menyerah).
sim_02 diterima peneliti walau urutan berbeda dari rencana (lihat hasil/perilaku/sim_02/RINGKASAN.csv). Tidak teruji: orang lain bertahan sampai robot menyerah; orang menghalangi.
Identitas pengguna pada pengenalan ulang disimpulkan dari video dan waktu kejadian, bukan label otomatis. Kotak pada video dihitung di laptop; status robot dari Jetson.

# Uji pengguna dikunci dan hilang, ROBOT NYATA, 28 November 2026 (real_02)
Tujuan: meja Pak Rian. Rekaman diterima peneliti dan dipotong pada detik 235 (sebelum peneliti sengaja menekan Pause saat robot pulang). Kedatangan di lobi tidak diuji. Berkas mentah utuh: data/mentah/perilaku/real_02; versi potong: real_02_potong.
Tidak dipakai: real_01 (rute ditolak), coba_pintu_01 (dibatalkan; halangan dipindah ke lorong). Sebelum real_02, perangkat lunak navigasi robot diperbaiki (rute ditolak walau jalan terbuka).
Perbandingan: hasil/perilaku/PERBANDINGAN_SIM_REAL.docx (menggantikan ringkasan sim_02 yang lama).
