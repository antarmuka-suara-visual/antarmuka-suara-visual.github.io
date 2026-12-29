# Ucapan navigasi dan idle setelah tiba
Patch untuk ~/robot_pemandu_ta_v9 yang sudah terpasang, bukan aplikasi mandiri.
Hentikan aplikasi dengan Ctrl+C sebelum memasang.

unzip -o ~/Downloads/patch_v9_ikuti_saya_idle.zip -d ~
cd ~/robot_pemandu_ta_v9
source ~/robot_pemandu_ta/.venv/bin/activate
bash run_v9.sh

Ucapan mulai navigasi manual maupun suara diakhiri "Silakan ikuti saya."
Contoh: "Oke, saya antar ke ruangan Pak Sus di ruang Teknik Komputer.
Silakan ikuti saya." Tujuan Lobi juga mendapat ajakan yang sama.

Saat layar tiba, aplikasi menunggu ucapan tiba selesai. Setelah itu, bila
10 detik tidak ada interaksi, layar otomatis kembali idle. Sentuhan/klik,
keyboard atau scroll mengulang waktu tunggu. Gerakan mouse tanpa klik tidak
mengulang timer. Tombol Kembali ke Beranda tetap berfungsi langsung.
Timer dibersihkan saat meninggalkan layar tiba agar tidak mengganggu pengguna
berikutnya. ARRIVAL_IDLE_SECONDS bisa diatur pada konfigurasi yang dibaca
launcher, antara 1 dan 600 detik; default 10 detik.

UI tetap memakai v9 tanpa perubahan CSS/layout, tombol tambahan atau countdown.
Aturan lokasi tidak mengantar, navigasi otomatis dari perintah antar, suara
manual, nama panggilan, dan penyembunyian teks teknis tetap dipertahankan.
Tidak mengganti database, config.env atau folder proyek utama.

Kembali idle hanya perubahan layar, BUKAN robot bergerak kembali ke lobi.
Navigasi masih simulasi 9 detik. Browser diuji dengan timer 2 detik untuk
mempercepat pengujian; default paket divalidasi tetap 10 detik. Audio pada uji
memakai mock; uji speaker/Whisper/model nyata tetap di perangkat pengguna.
