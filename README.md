# Antarmuka Suara dan Layar Sentuh untuk Robot Pemandu Dalam Ruangan

Source code bagian antarmuka suara, layar sentuh, dan kamera pada robot pemandu Tela.

> **Antarmuka Suara dan Layar Sentuh Terintegrasi pada Robot Pemandu Dalam Ruangan**
> Muhammad Rio Fernanda, Mohamad Yani, Moch. Iskandar Riansyah, Naoyuki Kubota, Fajar Hidayatullah, Bharata Kukuh Hariyanto

![Judul](static/images/thumbnail.jpg)

## Alur sistem

```mermaid
flowchart LR
  M[Mikrofon] --> W[Whisper: suara ke teks]
  W --> I[Aturan + qwen2.5:1.5b: maksud dan tujuan]
  T[Layar sentuh] --> D[Tujuan terdaftar]
  I --> D
  D --> N[Navigasi Nav2]
  I --> S[Supertonic: jawaban suara]
  C[Kamera Brio] --> Y[YOLO11n + face embedding]
  Y --> K[Kunci pengguna, berhenti menunggu]
  K --> N
```

*Planner navigasi DBL-GNG tidak termasuk dalam repositori ini.*

## Isi repositori

| Folder | Isi | Dijalankan di |
|---|---|---|
| `2_kode_robot_ui_suara` | Antarmuka, mikrofon, perintah suara, jembatan navigasi | Jetson 1 |
| `3_kode_kamera_yolo` | Deteksi orang, wajah, kunci pengguna | Jetson 2 |
| `4_kode_layanan_suara_jetson2` | Layanan Whisper dan Supertonic | Jetson 2 |
| `data` | Hasil, protokol, dan alat pengujian | |

## Setup

```bash
# antarmuka dan suara
cd 2_kode_robot_ui_suara
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements_v9.txt
```

```bash
# kamera (dari folder utama, di terminal baru)
cd 3_kode_kamera_yolo
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
# di folder 2_kode_robot_ui_suara, lalu buka http://127.0.0.1:8000/
python Robot_Pemandu_v9.py --port 8000
```

```bash
# di folder 3_kode_kamera_yolo (q keluar, r reset kunci)
python main.py
```

Model (`.pt`, `.onnx`, `.task`, Whisper, Ollama) tidak disertakan dan perlu disiapkan sendiri. Perintah di atas belum diuji dari salinan repositori ini.

## Port layanan

| Layanan | Port |
|---|---|
| Antarmuka web | 8000 |
| Kehadiran pengguna dari kamera | 8766 |
| Video kamera Brio | 8767 |
| Suara (STT dan TTS) | 8768 |
| Ollama | 11434 |

## Hasil pengujian

39 dari 45 perintah suara benar (86,7%), WER 13,7%, median respons 0,9 s. Satu penutur, mode simulasi, kamera mati. Rincian ada di folder `data`.

## Lisensi pihak ketiga

YOLO11n dari Ultralytics berlisensi AGPL-3.0.
