# Langkah pengambilan data (urut)

## Sebelum sesi
- [ ] Jetson 1 dan Jetson 2 menyala, kabel LAN antar-Jetson terpasang, laptop satu WiFi. Cek: `robot ip`, `robot status`.
- [ ] Lakban lantai 0,5; 1,0; 1,5 m dari mikrofon robot.
- [ ] Speaker derau di posisi tetap, rekaman keramaian siap. HP pengukur dB siap.
- [ ] Formulir persetujuan Rio.

## Sesi suara (45 ucapan, sekitar 30 menit)
1. `cd ~/data_real_rio/data_baru_fix` lalu `alat/rekam_suara.sh siap` (harus muncul "mode SIMULASI").
2. Percobaan 3 ucapan dulu; setelah lancar hapus hasilnya di robot: `ssh ros@$(cat ~/.cache/robot_ctl_ip) rm -r uji_rio/hasil`.
3. `alat/rekam_suara.sh mulai`
   - Ketik dB terukur saat diminta (tenang maks 48, 55, 65 dB(A) di posisi mikrofon).
   - Tiap baris: Enter -> tekan **Berbicara** di layar -> ucapkan kalimat SEKALI.
   - Tunggu robot selesai bicara; bila layar masih di halaman Berbicara tekan Kembali.
   - Jangan ulangi kalau gagal. `u` hanya untuk gangguan jelas (alasan wajib).
   - `q` berhenti; `mulai` lagi akan melanjutkan.
4. `alat/rekam_suara.sh selesai` (kembali ke mode nyata).

## Uji lain (alat bantu belum dibuat, isi manual di formulir)
5. Sapaan kamera (18, kamera Jetson 2 harus dinyalakan), pengguna hilang (4).
6. Terakhir, satu kali percobaan robot NYATA (setelah `selesai`, kunci lokalisasi dulu).

## Sesudah data lengkap
7. Salin `data/mentah/` sebagai cadangan; olah WER, tingkat tangkap, latensi per jarak dan derau.
8. Putar ulang audio ke model Whisper lain (tanpa Rio).

## Status 27 November (dijeda, lanjut besok)
- Selesai: suara 45/45, sapaan kamera 18/18. Tabel di data/hasil (olah.py, olah_sapaan.py).
- Belum: pengguna hilang (robot NYATA; skenario "diganti orang lain" disarankan, butuh orang kedua), satu percobaan robot nyata.
- Sebelum lanjut: robot ip; kamera Jetson 2 tidak menyala saat boot (sudo systemctl start kamera-pemandu, lalu robot kamera nyala);
  aplikasi robot terakhir mode SIMULASI; untuk mode nyata: alat/rekam_suara.sh selesai, lalu kunci lokalisasi di Lobi.
