# Uji pengguna dikunci dan hilang: simulasi dan robot nyata

28 November 2026. Satu perjalanan simulasi (sim_02) dan satu perjalanan robot nyata (real_02).

| No | Tahap | Harapan | Simulasi | Robot nyata |
|---|---|---|---|---|
| 1 | Pengguna dikunci, robot berangkat | dikunci lalu berangkat | sesuai (13:14:41) | sesuai (13:52:03) |
| 2 | Orang menghalangi di lorong | berhenti, bilang permisi, lalu terima kasih | tidak diuji (mode simulasi) | sesuai: berhenti, permisi; terima kasih 2,5 s kemudian (orang terdeteksi LiDAR 0,68 m) (13:52:10) |
| 3 | Pengguna pergi | robot berhenti menunggu | sesuai: 2,0 s sejak tak terlihat (13:14:50) | sesuai: 2,0 s sejak tak terlihat (13:52:36) |
| 4 | Dua orang lain, pengguna belum ada | tidak diterima, robot tetap berhenti | sesuai: sekitar 8 s (sekitar 13:15:07) | sesuai: sekitar 12 s (sekitar 13:52:46) |
| 5 | Pengguna bergabung (3 orang) | pengguna dikenali, lanjut | sesuai: wajah 0,84 (13:15:16) | sesuai: wajah 0,84 (13:52:59) |
| 6 | Pengguna pergi, orang lain di depan kamera | tidak diterima | sesuai: 1 orang, sekitar 6 s (13:15:35) | sesuai: 2 orang, lalu 1 orang lain sampai robot menyerah (13:53:15) |
| 7 | Pengguna tidak kembali | mengingatkan, menyerah, mulai pulang | sesuai: ingatkan 15,1 s; menyerah 45,0 s; mulai pulang (13:16:38) | sesuai: ingatkan 15,4 s; menyerah 45,4 s; mulai pulang (13:54:01) |
| + | Tambahan: pengguna sempat tak terlihat lalu kembali | berhenti, lalu lanjut | sesuai: wajah 0,76 (13:15:42) | sesuai: wajah 0,65 (13:52:14 / 13:52:23) |

Keterangan:

- Mode simulasi: robot fisik diam; kamera dan pengenalan orang asli.
- Kedatangan kembali di lobi tidak diuji. Pada sesi nyata peneliti menghentikan perjalanan pulang secara sengaja; rekaman dipotong sebelum penghentian.
- Identitas orang pada video dicocokkan dari cuplikan; skor wajah dari catatan kamera robot.
- Tiap tahap dijalankan satu kali pada tiap mode: contoh perilaku, bukan tingkat keberhasilan.
