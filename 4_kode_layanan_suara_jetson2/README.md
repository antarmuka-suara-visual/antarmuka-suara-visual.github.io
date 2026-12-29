# Jetson 2: LLM, suara, dan kamera robot pemandu

Jetson 2 menggantikan peran laptop: model bahasa (LLM), suara (STT dan TTS), dan kamera Brio (persepsi).
Jetson 1 (di robot) tetap memegang navigasi (Nav2), UI layar, mikrofon, speaker, dan Brio fisik.

Jaringan kabel pribadi (tidak bergantung WiFi): jetson1 192.168.77.1, jetson2 192.168.77.2, laptop 192.168.77.10.

## Peta folder
| Folder | Isi |
|---|---|
| `llm/` | Ollama dan model bahasa (`qwen2.5:1.5b` saat ini), catatan model, uji kecepatan |
| `suara/` | Layanan suara: pengenalan ucapan (Whisper) dan sintesis (Supertonic), port 8768; `audio_cache/` untuk kalimat tetap |
| `kamera/` | Layanan kamera pemandu: deteksi orang, kunci pengguna, face/body embedding; `model/` berisi bobot; port 8766 (presence ke Jetson 1) |
| `konfigurasi/` | Berkas konfigurasi (alamat, port, rahasia). Rahasia HMAC `~/.robot_presence_secret` tetap di home, izin 600 |
| `skrip/` | Skrip nyalakan, hentikan, dan cek kesehatan semua layanan |
| `log/` | Log layanan |
| `cadangan/` | Cadangan sebelum perubahan |

## Port
| Layanan | Port | Pemanggil |
|---|---|---|
| Suara (STT dan TTS) | 8768 | Jetson 1 (`remote_voice.py`) |
| LLM Ollama | 11434 | Jetson 1 (`OLLAMA_URL`) |
| Kamera: keadaan kehadiran dikirim ke | 8766 di Jetson 1 | dari Jetson 2 |
| Video Brio dibaca dari | 8767 di Jetson 1 | oleh layanan kamera |

Konvensi: nama folder dan berkas memakai bahasa Indonesia, sama seperti di Jetson 1 (`kamera`, `suara`).
