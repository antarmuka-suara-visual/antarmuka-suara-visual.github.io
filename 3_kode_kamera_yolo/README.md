# Kamera pemandu (Logitech BRIO)

Mendeteksi orang, mengunci pengguna robot (menatap + dekat), memverifikasi identitas lewat face embedding,
dan mencari/mengunci ulang jika hilang.

## Jalankan (laptop)
```bash
cd ~/kamera_pemandu
./.venv/bin/python main.py              # preview; q = keluar, r = reset kunci
./.venv/bin/python main.py --no-gui     # hanya event JSON
./.venv/bin/python calibrate.py 1.0     # kalibrasi jarak (berdiri 1.0 m dari lensa)
./.venv/bin/python tests_state_machine.py   # tes logika tanpa kamera
```
Preview: kotak hijau tebal = target terkunci, `ID` = embedding wajah terbaca, `match` = kemiripan dengan target.

## State
`IDLE → DETECTED → APPROACHING → LOCKED → LOST_SHORT → SEARCHING → IDLE`
- Kunci butuh: jarak < `near_m`, menatap kamera, wajah terbaca, selama `engage_frames`.
- Saat LOCKED identitas dicek terus; jika wajah di track target tidak cocok `verify_frames` frame berturut-turut → `target_lost (identity_mismatch)`.
- Re-lock dicoba sejak hilang: wajah harus ≥ `face_accept`, unggul `face_margin` dari kandidat lain, selama `face_confirm_frames` frame.
- Wajah tidak terlihat (mis. pengguna membelakangi kamera): identitas memakai **embedding tubuh** (OSNet-AIN). Galeri tubuh belajar dari berbagai sudut selama target terkunci dan track kontinu, jadi tampak belakang ikut dipelajari saat pengguna berbalik.
- Wajah terlihat selalu menang atas tubuh (wajah bisa memveto). Jika sempat salah re-lock lewat tubuh (mis. baju kembar), wajah mengoreksinya begitu terlihat.
- Orang yang berdempetan (bbox tumpang tindih) tidak di-embed supaya ciri tidak tercampur.
- **Pakaian eksplisit** (`guide/clothing.py`): warna (hue + hitam/abu/putih, pembobotan lembut agar tahan eksposur) dan pola (arah tepi, kerapatan tepi) untuk atasan dan bawahan. Bawahan dilewati jika badan terpotong batas bawah frame. Skor tubuh = `body_embed_weight`·OSNet + (1−bobot)·pakaian; pakaian yang jelas beda (`clothing_veto`) menekan skor.
- **Kohort**: orang lain yang terlihat bersama target (track tepercaya) disimpan; kandidat harus lebih mirip target daripada mereka (`body_neg_margin`). Track yang pernah bersama target di-blacklist.
- **`verified`**: re-lock lewat tubuh berstatus `verified=false` sampai wajah cocok terlihat (event `target_verified`). Robot sebaiknya menunda aksi besar (bicara panjang, bergerak jauh) sampai `verified=true`.

## Event (JSON)
`person_detected, person_approaching, person_engaged, target_lost{reason}, searching, target_reacquired{how,score,verified}, target_verified, give_up, person_lost_before_lock`

## Pindah ke Jetson Orin Nano
1. Salin folder ini (tanpa `.venv`). Model `.task` dan `.onnx` di `models/` ikut (`face_landmarker.task`, `w600k_mbf.onnx`, `osnet_ain_x0_5.onnx`).
2. Pasang PyTorch + torchvision build JetPack (dari NVIDIA/jetson-ai-lab), lalu:
   `pip install ultralytics opencv-python-headless mediapipe pyyaml` dan `onnxruntime-gpu` build Jetson (opsional; CPU juga cukup untuk embedding).
3. `python export_tensorrt.py` (sekali) → ubah `detector.model` di `config.yaml` ke `yolo11n.engine`.
4. Kamera dicari otomatis lewat nama (`camera.name_match: BRIO`); tidak perlu mengubah `/dev/videoN`.
5. ROS 2: `source /opt/ros/humble/setup.bash && python3 ros2/guide_node.py --ros-args -p config:=config.yaml`
   → topic `/guide/event` dan `/guide/state` (String JSON).
6. Headless di robot: pakai `--no-gui`.

Catatan: wheel MediaPipe aarch64 ada untuk Python 3.10 (JetPack 6). Jika gagal dipasang, ganti modul wajah di `guide/perception.py` (`_face_info`) — hanya fungsi itu yang bergantung pada MediaPipe.

## Model Re-ID tubuh
`models/osnet_ain_x0_5.onnx` dibuat dengan `tools/export_reid_onnx.py` (OSNet-AIN Torchreid, MIT, bobot dari LibreYOLO). Bobot dilatih di dataset riset (MSMT17, DukeMTMC-reID, CUHK03) yang punya ketentuan riset; cek ketentuannya jika robot dipakai komersial.


## Perintah harian di laptop (terpadu dengan UI + Nav2)
| Perintah | Fungsi |
|---|---|
| `robot nyala` | Nav2 + aplikasi UI + kiosk **+ kamera Brio** (pengalir di robot dibuka sekali, persepsi di laptop). Aman diulang: kamera yang sudah jalan tidak dibuka ulang. Brio tidak terpasang/laptop bermasalah = dilewati, robot tetap normal. |
| `robot ulang` | Restart aplikasi + kiosk saja. **Kamera tidak disentuh**; layanan laptop menyambung sendiri begitu aplikasi siap. |
| `robot berhenti` | Hentikan aplikasi + kiosk (ditolak saat mengantar). Kamera dibiarkan jalan. |
| `robot status` | Kesehatan lengkap, termasuk kamera, status USB, dan layanan kamera di laptop. |
| `robot kamera status\|nyala\|berhenti\|log\|log-robot` | Kendali kamera saja. |
| `robot kamera aktifkan` | Kamera menyala otomatis saat laptop login dan Jetson boot (opsional). |
| `robot kamera pasang` | Salin ulang kode kamera/backend ke robot (tidak restart, tidak membuka kamera). |


## Aturan perilaku robot terhadap pengguna (kamera)
**Sapaan dan kunci dipisah.** Mendekat dan menatap hanya memicu sapaan. Kunci identitas baru dibuat saat robot benar-benar dipakai.

| Situasi | Perilaku robot |
|---|---|
| Orang **dekat (<1 m)** dan menatap robot **terus-menerus ±2,5 dtk**, wajah terbaca (**engaged**). Yang menatap dari **jauh tidak disapa**; hitungan menatap hanya berjalan selama ia di dalam 1 m, jadi baru disapa setelah **mendekat**. Menoleh sebentar tidak disapa; kedipan deteksi <0,4 dtk tidak memutus hitungan | Menyapa sekali per **kunjungan** (`welcome`) bila jaraknya <=1,2 m (status engaged dipertahankan sampai 2,0 m setelah disapa), layar pindah ke `home`. **Tidak mengunci siapa pun.** |
| Sapaan saat robot **sibuk** (mengantar/pulang) atau layar belum kembali ke awal (mis. halaman "tiba") | **Ditunda, bukan dibuang**: begitu robot siap dan layar di awal, orang yang masih berdiri disapa (menunggu sampai 120 dtk). Dibuang hanya bila pengunjung sedang MEMAKAI layar (layar bukan di awal dan disentuh <30 dtk). |
| Orang pergi <8 dtk lalu kembali | Kunjungan yang sama: tidak disapa ulang. |
| Orang pergi ≥8 dtk lalu mendekat lagi (mis. setelah diantar dan robot pulang ke lobi) | Kunjungan **baru**: disapa lagi. |
| Layar disentuh / tujuan ditekan / dialog suara (robot **dipakai**) | Orang **terdekat** (<1,8 m, yang menatap didahulukan) dalam 12 dtk pertama **dikunci**. |
| Ruang ramai | Kandidat dipilih dari orang **berwajah** terbaca (jarak dari wajah), bukan dari perkiraan jarak tubuh yang bisa keliru. |
| Pengunjung baru menyentuh layar setelah pengguna lama hilang | Kunci lama **diganti** pengguna baru. Orang asing yang lewat saat perjalanan masih berjalan tidak menggantikan. |
| Terkunci tetapi robot **tidak dipakai** 25 dtk | Kunci **dilepas otomatis**. |
| Pengguna terkunci hilang dan robot tidak dipakai 8 dtk | Kunci dilepas lebih cepat. |
| Perjalanan **pulang** ke lobi | Bukan "dipakai": tidak membuat kunci, kunci lama dilepas. |
| Status "dipakai" tidak diketahui (robot lama/koneksi putus) | Tidak mengunci dan tidak melepas (gagal-aman). |
| Mengantar, pengguna terkunci **hilang** >4 dtk (setelah 6 dtk sejak robot berjalan) | Robot **berhenti**, "Sepertinya Anda tertinggal…", banner di layar. Perjalanan tetap hidup. |
| Pengguna kembali (wajah **terverifikasi** stabil 1,5 dtk, <3,5 m) | Perjalanan **dilanjutkan** ke tujuan yang sama. Kemiripan tubuh saja tidak cukup. |
| Menunggu 20 dtk / 45 dtk | Pengingat sekali / menyerah, perjalanan diakhiri, robot pulang ke lobi. |
| Tombol **Batalkan** saat berhenti | Perjalanan langsung dibatalkan. |
| Kamera/laptop mati | Robot tetap berjalan seperti biasa; tidak berhenti karena kamera. |
| Orang yang disapa **pergi** (tidak lagi di dekat robot) saat robot masih menyapa dan layar tidak disentuh | **Ucapan sapaan dihentikan** ±1 dtk setelah ia pergi (`PRESENCE_GREET_ABORT_S`), lalu layar kembali ke awal **3 dtk** kemudian (`PRESENCE_IDLE_UNUSED_S`). Dihitung dari "orang yang disapa pergi", bukan "bingkai kosong": orang lain yang lewat tidak menunda. Terukur: ucapan berhenti ±1,1 dtk, perintah kembali ke awal ±4,4 dtk setelah pergi (ditambah ±1 dtk pelacak menyadari orangnya pergi). |
| Disapa, orang **masih berdiri** tetapi tidak menyentuh layar 10 dtk | Layar kembali ke awal. Kunjungan yang sama tidak membangunkan layar lagi. |
| Sudah memakai layar lalu pergi | Layar kembali ke `idle` setelah 45 dtk tanpa orang dan tanpa sentuhan. |

"Dipakai" = sentuhan layar <10 dtk, dialog suara, perjalanan non-pulang, atau dialog "sudah jelas?". Ucapan robot sendiri dan perjalanan pulang tidak dihitung.
Pengaturan ada di `config.yaml` (laptop: `lock.*`, `zones.*`) dan `config.jetson.env` (robot: `PRESENCE_*`). Matikan fitur berhenti: `PRESENCE_HOLD=0`.

### Mengapa angka-angkanya begini (waktu berhenti saat pengguna hilang)
Robot berjalan ±0,3 m/s. Dari saat pengguna hilang dari pandangan: pelacak melaporkan hilang ±0,25 dtk (koasting 3 frame), lalu menunggu `PRESENCE_HOLD_AFTER_S`=**2 dtk**, lalu membatalkan goal (±0,1–1 dtk). Total ±2,2–3,5 dtk ≈ 0,7–1 m jarak tempuh.
- **Lebih kecil dari ~1,5 dtk** berisiko salah berhenti (tertutup orang lewat, kedipan deteksi, menoleh).
- **Lebih besar dari ~3 dtk** robot sudah terlalu jauh dari pengguna.
`PRESENCE_HOLD_GRACE_S`=4 dtk: beri waktu pengguna mulai mengikuti setelah robot berangkat. Pengikut dikenali pada 20 dtk pertama perjalanan.
Verifikasi identitas wajah hanya dihitung dari frame berkualitas (yaw<=25, pitch<=20, kepala tidak terpotong tepi atas); orang sendirian di bingkai dengan track tepercaya butuh bukti 3x lebih banyak (menunduk ke tablet dari jarak <0,7 m pernah membuat kunci pengguna sendiri hilang).

### Identitas pengikut: mengapa robot tidak boleh terus berjalan untuk orang yang salah
Robot menganggap pengikut ADA hanya bila **terkunci DAN terverifikasi** (bukan sekadar `LOCKED`).
- **Berdempetan dengan orang lain** (bounding box bersentuhan) mencabut verifikasi, karena ID tracker bisa tertukar saat orang saling menutupi (kasus teman yang "menggantikan"). Selama berdempetan bukti tidak dihitung; setelah berpisah identitas harus dibuktikan lagi: wajah cocok >= `lock.face_reverify` (0,50, lebih ketat dari pengunci awal 0,40) atau, pada track yang sama tanpa wajah, kemiripan tubuh+pakaian >= `lock.body_reverify` (0,85).
- **Track yang tersambung lagi setelah hilang >= 4 frame** diperlakukan sama (`lock.gap_untrust_frames`). Track yang hilang disimpan hanya 15 frame (`tracker.max_age_frames`).
- **Re-lock lewat wajah dengan skor 0,40-0,50** terkunci tetapi belum terverifikasi; **re-lock lewat tubuh** belum terverifikasi sampai wajah cocok terlihat.
- Tidak terverifikasi >2 dtk saat mengantar -> robot berhenti (sama seperti pengikut hilang). Melanjutkan perjalanan butuh terverifikasi **dan** skor wajah >= `PRESENCE_RESUME_FACE_MIN` (0,48) bila wajah terlihat.
- Model wajah: ArcFace ResNet50 (`models/w600k_r50.onnx`, ±7 ms/wajah di GPU laptop), lebih membedakan wajah mirip daripada MobileFaceNet sebelumnya.
- **Data penyetelan:** layanan laptop mencatat `DATA wajah orang lain vs target: X` (skor tertinggi wajah orang LAIN terhadap pengguna). Bila X mendekati 0,4-0,5 untuk orang yang jelas berbeda, naikkan `face_accept`/`face_reverify`. Lihat: `robot kamera log | grep DATA`.

### Penjaga kemacetan
- Layanan persepsi di laptop: bila satu putaran tak selesai dalam 25 dtk (GPU/inferensi menggantung) proses keluar dengan kode 77 dan systemd memulainya ulang (`service.watchdog_s`).
- Pengalir video di robot: bila kamera terbuka tetapi tak ada frame 45 dtk, proses keluar dan systemd memulainya ulang (batas 4x/jam; jeda 30 dtk) agar USB tidak dibuka-tutup berulang. Berlaku setelah pengalir di-restart berikutnya.
- Sinyal kembali-ke-awal dikunci 3 dtk; sapaan ditunda, bukan dibuang; hold berakhir paling lama 45 dtk.
- Ambang wajah (ArcFace R50, dari data nyata: wajah orang lain vs pengguna 0,20-0,30; pengguna sendiri 0,55-1,0): `face_accept` 0,45, `face_mismatch` 0,35, `face_reverify` 0,50.

### Mengenali pengguna di keramaian (lobi ramai)
Pengguna = orang yang **memakai** robot saat kunci dibuat. Selama terkunci, tiap frame robot menilai SEMUA orang yang terlihat terhadap profil pengguna (wajah, tubuh OSNet, dan pakaian atasan + celana yang digabung jadi skor tubuh):
- **Verifikasi memakai selisih (margin):** pengguna harus jelas lebih cocok daripada semua orang lain (wajah: selisih >= 0,10; tubuh+pakaian tanpa wajah: >= 0,15). Dua orang sama-sama cocok = tidak terverifikasi, robot menunggu.
- **Berdempetan** = kotak bertumpuk IoU >= 0,15 (`lock.overlap_iou`); berdiri berdampingan tidak mencabut verifikasi.
- **ID pelacak tertukar** (mis. dua orang bersilangan): bila identitas pengguna jelas terbukti pada track LAIN selama 8 frame (wajah >= 0,55 dan selisih >= 0,15, atau tubuh+pakaian >= 0,85 dan selisih >= 0,20), kunci **dipindah** ke track itu (`target_switched`).
- **Pakaian membedakan** orang bertubuh mirip: pakaian yang jelas beda menekan skor tubuh (veto).
- **Galeri identitas tidak boleh tercemar:** tampilan baru (mis. pengguna berbalik) hanya dipelajari bila pakaian konsisten (`lock.learn_cloth_min` 0,60). Dulu galeri bisa menyerap ciri orang lain yang memegang track (bug ditemukan lewat tes).

### Pelacak tidak menyerah saat robot masih menunggu pengguna
Pelacak dulu menyerah 30 dtk setelah target hilang, padahal robot menunggu sampai 45 dtk (`PRESENCE_HOLD_MAX_S`). Akibatnya profil pengguna terhapus dan pengguna yang kembali (apalagi di antara banyak orang) tidak dikenali, robot tak bisa melanjutkan. Sekarang selama robot masih dipakai (mengantar) batasnya `lock.give_up_busy_s` = 120 dtk (harus lebih lama dari hold maksimum). Saat robot tidak dipakai berlaku batas lama (30 dtk) dan pelepasan 8 dtk.
