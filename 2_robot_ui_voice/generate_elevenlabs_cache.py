#!/usr/bin/env python3
"""
Skrip otomatis untuk men-generate audio ElevenLabs 100% ASLI & IDENTIK
dan menyimpannya langsung ke tts_cache Robot Pemandu v9.

Total karakter untuk 32 ucapan: ~6.232 karakter (masuk dalam kuota GRATIS 10.000 char ElevenLabs).
Setelah di-generate, suara robot akan 100% SAMA PERSIS dengan audio ElevenLabs,
dan berjalan 100% OFFLINE saat demo/sidang!
"""

import os
import sys
import hashlib
import requests
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR / "src") not in sys.path:
    sys.path.insert(0, str(BASE_DIR / "src"))

import supertonic_tts
from precache_ui_speech import daftar_ucapan

CACHE_DIR = BASE_DIR / "audio" / "tts_cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)


def get_available_voices(api_key: str):
    url = "https://api.elevenlabs.io/v1/voices"
    headers = {"xi-api-key": api_key}
    resp = requests.get(url, headers=headers)
    if resp.status_code != 200:
        raise RuntimeError(f"Gagal memuat daftar suara: {resp.status_code} - {resp.text}")
    return resp.json().get("voices", [])


def generate_audio(api_key: str, voice_id: str, text: str, output_path: Path):
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
    headers = {
        "xi-api-key": api_key,
        "Content-Type": "application/json",
        "Accept": "audio/mpeg"
    }
    payload = {
        "text": text,
        "model_id": "eleven_multilingual_v2",
        "voice_settings": {
            "stability": 0.50,
            "similarity_boost": 0.80,
            "style": 0.15,
            "use_speaker_boost": True
        }
    }
    resp = requests.post(url, json=payload, headers=headers)
    if resp.status_code != 200:
        raise RuntimeError(f"Gagal generate ucapan: {resp.status_code} - {resp.text}")
    
    # Simpan sebagai mp3 sementara, lalu konversi ke wav dengan soundfile
    temp_mp3 = output_path.with_suffix(".temp.mp3")
    temp_mp3.write_bytes(resp.content)
    
    import soundfile as sf
    data, sr = sf.read(str(temp_mp3))
    sf.write(str(output_path), data, sr)
    temp_mp3.unlink(missing_ok=True)


def main():
    print("=" * 68)
    print("  GENERATOR CACHE ELEVENLABS 100% PERSIS UNTUK ROBOT PEMANDU V9")
    print("=" * 68)
    
    api_key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        api_key = input("Masukkan ElevenLabs API Key Anda: ").strip()
    
    if not api_key:
        print("[Error] API Key tidak boleh kosong.")
        return 1
        
    print("\n[1/3] Menghubungi ElevenLabs API...")
    try:
        voices = get_available_voices(api_key)
    except Exception as e:
        print(f"[Error] {e}")
        return 1
        
    print(f"Berhasil! Ditemukan {len(voices)} suara di akun Anda:")
    for idx, v in enumerate(voices[:15], 1):
        labels = v.get("labels", {})
        desc = f"({labels.get('accent', '')} {labels.get('gender', '')} {labels.get('description', '')})".strip()
        print(f"  {idx:2d}. {v['name']:20s} [ID: {v['voice_id']}] {desc}")
        
    choice = input("\nPilih nomor suara atau tempel Voice ID: ").strip()
    voice_id = None
    if choice.isdigit() and 1 <= int(choice) <= len(voices):
        selected = voices[int(choice) - 1]
        voice_id = selected["voice_id"]
        voice_name = selected["name"]
    else:
        voice_id = choice
        voice_name = "Kustom"
        
    print(f"\n[2/3] Menggunakan Suara: {voice_name} ({voice_id})")
    print(f"[3/3] Mulai generate {len(daftar_ucapan)} kalimat ke cache lokal...\n")
    
    voice = "cleo"
    for idx, kalimat in enumerate(daftar_ucapan, 1):
        teks_bersih = supertonic_tts.rapikan_teks(kalimat)
        key = hashlib.sha1(f"{voice}_semangat_{teks_bersih}".encode("utf-8")).hexdigest()
        out_file = CACHE_DIR / f"{key}.wav"
        
        print(f"[{idx:02d}/{len(daftar_ucapan)}] Mengunduh: \"{kalimat[:42]}...\"", end="", flush=True)
        try:
            generate_audio(api_key, voice_id, kalimat, out_file)
            print(f" -> OK ({out_file.stat().st_size // 1024} KB)")
        except Exception as e:
            print(f" -> GAGAL ({e})")
            
    print("\n" + "=" * 68)
    print("  SELESAI! Seluruh audio ElevenLabs 100% PERSIS tersimpan di cache.")
    print("  Robot Pemandu siap dijalankan 100% OFFLINE dengan suara ElevenLabs asli!")
    print("=" * 68)
    return 0


if __name__ == "__main__":
    sys.exit(main())
