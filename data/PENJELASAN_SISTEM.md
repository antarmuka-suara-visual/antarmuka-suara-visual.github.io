# Cara kerja robot pemandu Tela (bagian suara, UI, dan kamera)

## 1. Pembagian perangkat
- Jetson 1: layar sentuh/UI, keputusan perilaku, navigasi, video Brio (port 8767).
- Jetson 2: persepsi kamera (kode folder 3) dan layanan suara (folder 4).

## 2. YOLO: dari mana dan mengapa bisa mendeteksi orang
- Model: Ultralytics YOLO11n, bobot sudah dilatih pada dataset COCO (80 kelas), lisensi AGPL-3.0 (tertulis di metadata berkas `models/yolo11n_640.onnx`). Tidak ada pelatihan ulang sendiri dalam kode ini.
- Dijalankan dengan ONNX Runtime (`guide/detector.py`). Gambar diperkecil ke ukuran model (letterbox), hanya skor kelas 0 (person) yang dipakai, lalu NMS.
- Ambang: 0,40 untuk membuka track baru, 0,15 untuk mempertahankan track (`config.yaml`).
- `guide/tracker.py` memberi nomor ID tiap orang antar bingkai.

## 3. Mengenali siapa orangnya (`guide/perception.py`)
| Hal | Cara | Berkas |
|---|---|---|
| Wajah dan landmark | MediaPipe Face Landmarker | face_landmarker.task |
| Menatap atau tidak | sudut kepala yaw dan pitch maksimal 20 derajat | config.yaml |
| Jarak | lebar antar sudut mata di gambar (model lubang jarum); cadangan: ukuran badan | perception.py |
| Identitas wajah | embedding 512 angka (ArcFace), dibandingkan dengan kemiripan kosinus | w600k_r50.onnx, face_embed.py |
| Identitas tubuh | embedding OSNet-AIN ditambah warna dan pola pakaian | osnet_ain_x0_5.onnx, body_embed.py, clothing.py |

## 4. Kunci pengguna (`guide/state_machine.py`)
- Sapaan dan kunci terpisah. Sapaan: dekat (di bawah 1,5 m menurut kamera), menatap, minimal 1,5 detik.
- Kunci dibuat hanya saat robot dipakai (dalam 12 detik sejak dipakai), pada orang terdekat di bawah 2,2 m. Saat itu wajah, tubuh, dan pakaian disimpan sebagai acuan.
- Status: IDLE, DETECTED, APPROACHING, LOCKED, LOST_SHORT, SEARCHING.
- Dikenali lagi bila wajah cocok dan unggul dari orang lain. Orang lain tidak diterima karena skornya di bawah ambang.
- Catatan: pengenalan ulang lewat tubuh ditandai belum terverifikasi sampai wajah cocok.

## 5. Keputusan robot (`src/presence.py` di folder 2; angka dari config.jetson.env)
- Berhenti: pengguna tidak terverifikasi 2 detik (tenggang 4 detik setelah mulai jalan).
- Mengingatkan setelah 15 detik. Menyerah setelah 45 detik lalu mulai pulang.
- Lanjut: wajah terverifikasi (skor minimal 0,50), stabil 1,5 detik.
- Kamera mati: robot tidak berhenti karena kamera.

## 6. Orang menghalangi (`src/nav_guard.py`, memakai LiDAR, bukan kamera)
Orang di depan: 1,3 m atau kurang saat robot pelan 1 detik, atau 0,9 m atau kurang: "permisi". Lancar lagi: "terima kasih". Tidak maju 20 detik: bilang cari jalan lain.

## 7. Suara
- `src/mic.py`: mikrofon, peredam derau, deteksi awal dan akhir ucapan.
- `suara/service_jetson.py` (folder 4): ucapan ke teks dengan Whisper (large-v3-turbo, GPU); teks ke suara dengan Supertonic.
- `src/llm_robot.py`: model bahasa qwen2.5:1.5b (Ollama) untuk memahami maksud. Perintah antar hanya dijalankan bila kata perintah dan nama tujuan lolos pemeriksaan aturan, bukan dari tebakan model saja.

## 8. Tampilan
`Robot_Pemandu_v9.py` (server UI dan backend), folder `ui/`, `src/v8_backend.py` (alur layar, ucapan, perjalanan).

## Catatan
- Video YOLO pada data uji perilaku digambar di laptop dengan kode yang sama (`1_data/alat/perilaku/rekam_video.py`); status robot pada video berasal dari robot.
- Penjelasan ini ringkasan dari kode per 28 November 2026. Cek kode untuk rincian.
