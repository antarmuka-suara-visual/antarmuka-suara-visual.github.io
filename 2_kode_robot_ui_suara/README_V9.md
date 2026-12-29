# Robot Pemandu v9 — UI pengguna + seluruh backend terbaru

## Jalankan di laptop
Unduh ZIP ke Downloads terlebih dahulu:

```bash
cd ~
unzip ~/Downloads/robot_pemandu_ta_v9_terintegrasi.zip -d ~
cd ~/robot_pemandu_ta_v9
source ~/robot_pemandu_ta/.venv/bin/activate
bash run_v9.sh
```

Folder baru tidak menimpa robot_pemandu_ta atau versi v8 sebelumnya.
UI dibuka pada browser lokal. F11 untuk layar penuh, Ctrl+C terminal untuk berhenti.
Launcher menjalankan Robot_Pemandu_v9.py dan mencoba mengaktifkan Ollama lokal
jika Ollama terpasang tetapi belum berjalan. Launcher tidak mengunduh model LLM.
Python langsung: `python Robot_Pemandu_v9.py` (Ollama perlu sudah aktif).
Entry point alternatif: `python ui/touchscreen.py`.
Jalankan file v9 dari paket ini, bukan salinan Python asli di reference/;
salinan asli adalah UI mandiri tanpa integrasi.

## UI
HTML/aset diambil dari Robot_Pemandu_v9.py yang diberikan pengguna. Tambahan
style v9 untuk memperbesar dua menu tujuan/daftar dosen dipertahankan persis.
Tidak mengubah CSS, logo, gambar, layout, animasi mata/mulut, atau nama dosen.
Hanya handler event yang dihubungkan ke backend Python dan pesan percakapan
ramah pengguna yang dipertahankan dari pembaruan sebelumnya.
Versi asli tersimpan di reference/Robot_Pemandu_v9_original.py dan HTML reference.

## Fitur integrasi yang dipertahankan
- 10 dosen dan 56 alias terhubung ke SQLite.
- Nama lengkap dan panggilan Pak Sus, Pak Ubai, Pak Yani, Pak Pang, Bu Orin,
  Bu Fanda, Pak Al, Pak Rian, Pak Roni, Pak Isa.
- Mikrofon laptop -> Faster-Whisper -> intent lokal/LLM -> SQLite -> jawaban TTS.
- Pertanyaan lokasi, 'siapa Pak Sus', nama dosen saja atau 'mau bertemu Pak Sus'
  HANYA menjawab ruang jurusan, tidak menawarkan/memulai pengantaran.
- 'Antarkan saya ke Pak Sus' atau 'Bawa saya ke Bu Orin' memulai navigasi
  otomatis segera setelah target dan waypoint tervalidasi, tanpa menunggu TTS.
- Jawaban 'iya' setelah informasi lokasi bukan izin menjalankan navigasi.
- Tombol manual berbicara saat sapaan, memilih jurusan/dosen, Mulai Navigasi,
  membatalkan dan tiba di tujuan simulasi.
- Ucapan pengantaran: 'Oke, saya antar ke ruangan Pak Sus di ruang Teknik Komputer.'
- Ucapan manual dibatalkan oleh klik berikutnya/mikrofon agar tidak bertumpuk.
- UI tidak menampilkan loading model, transkripsi maupun exception teknis.
  Panel hanya menampilkan pesan sederhana dan jawaban robot.
- Detail proses/error tersedia di terminal/browser console untuk debugging.

## Konfigurasi model/suara
Secara default: Qwen2.5 1.5B pada Ollama, Faster-Whisper base di CPU, dan
edge-tts jika Piper belum dikonfigurasi. Model tidak disertakan.
LLM/Whisper perlu sudah di-cache agar dapat bekerja tanpa unduhan pertama.
Piper dan semua model lokal memerlukan setup yang sesuai di perangkat pengguna.

Jika config.env di folder v9 ada, launcher membacanya. Bila tidak ada, launcher
membaca config.env versi sebelumnya dari ~/robot_pemandu_ta_v8_nav_otomatis
jika tersedia. Gunakan path model ABSOLUT agar tetap valid saat pindah folder.
Environment PIPER_MODEL/OLLAMA_MODEL/WHISPER_MODEL yang diekspor juga didukung.
Python langsung tidak membaca config.env; gunakan shell launcher untuk itu.

Piper: export PIPER_MODEL='/path/lengkap/model.onnx', kemudian bash run_v9.sh.
Piper CLI harus ada di PATH atau ditentukan melalui PIPER_BIN.
Konfigurasi JSON model harus tersedia sesuai instalasi Piper.
Jika PIPER_MODEL disetel tetapi model/Piper gagal, tampil/log alasan error;
tidak mengklaim suara berhasil. Tanpa Piper, edge-tts memerlukan internet.
Pemutaran menggunakan ffplay; Ubuntu dapat memerlukan ffmpeg dan libportaudio2.

## Dependensi
Bila modul belum tersedia, buat environment v9 terpisah agar environment proyek
utama tidak berubah:

```bash
cd ~/robot_pemandu_ta_v9
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements_v9.txt
```

Opsional Piper: python -m pip install piper-tts
Opsional desktop: python -m pip install pywebview
Mode desktop opsional menggunakan `python Robot_Pemandu_v9.py --desktop --fullscreen`;
memerlukan dukungan GUI sistem. Browser biasa tidak memerlukan pywebview.

## Database/ruang/gerak — batas penting
Database paket adalah salinan arsip proyek sebelumnya yang diperbarui;
perubahan database di laptop setelah arsip tersebut tidak otomatis terbawa.
Jangan menimpa database utama dengan database paket.
Semua dosen Komputer -> wp_komputer, Elektro -> wp_elektro, Lobi -> wp_lobi.
Pemetaan mengikuti ruang jurusan UI, bukan pelacakan keberadaan dosen real-time.
Navigasi masih SIMULASI 9 detik, bukan ROS2/motor/kedatangan robot fisik.
Memori percakapan pendek tetap di RAM, tidak diklaim sebagai memori permanen.

## Laptop/Jetson dan performa
Paket tidak mengklaim mempercepat proses. Rekaman default 5 detik dan proses
Whisper/TTS masih mengikuti konfigurasi sebelumnya. Optimasi waktu respons
perlu pengukuran terpisah. Saat pindah ke Jetson, buat environment ARM64 baru;
jangan menyalin .venv laptop. CUDA/Whisper/Piper perlu disesuaikan dengan JetPack.

## Tes
python tests/test_intents.py
python tests/test_strict_navigation.py
python tests/test_manual_speech.py
python tests/test_navigation_wording.py

Uji browser membandingkan 16 screenshot UI v9 original dan terintegrasi pada
1366x768 dengan jam/animasi dibekukan untuk pengujian. Event manual, API teks,
transisi navigasi sebelum TTS selesai, pembatalan/kedatangan simulasi, serta
penyembunyian status teknis diuji. Suara/mikrofon pada uji memakai mock;
perangkat audio, model nyata dan kesiapan Jetson tetap perlu pengujian di perangkat.
