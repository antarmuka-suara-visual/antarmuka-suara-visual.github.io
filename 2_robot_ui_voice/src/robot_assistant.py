import argparse
import asyncio
import subprocess
from pathlib import Path

import supertonic_tts
from faster_whisper import WhisperModel

from find_destination import cari_tujuan


BASE_DIR = Path(__file__).resolve().parent.parent
AUDIO_DIR = BASE_DIR / "audio"

print("Memuat model Faster-Whisper...")

MODEL = WhisperModel(
    "tiny",
    device="cpu",
    compute_type="int8"
)


def transkripsi_audio(lokasi_audio):
    """
    Mengubah file audio menjadi teks bahasa Indonesia.
    """
    segments, info = MODEL.transcribe(
        str(lokasi_audio),
        language="id",
        beam_size=5
    )

    hasil = " ".join(
        segment.text.strip()
        for segment in segments
    )

    return hasil.strip(), info.language


def buat_respons(hasil_tujuan):
    """
    Menentukan kalimat yang akan disampaikan robot.
    """
    if hasil_tujuan:
        return (
            f"Baik, saya akan mengantarkan Anda menuju "
            f"{hasil_tujuan['nama_ruangan']}."
        )

    return (
        "Maaf, tujuan tersebut belum tersedia. "
        "Silakan pilih tujuan melalui layar."
    )


def simpan_suara(teks, lokasi_output):
    """
    Mengubah teks respons menjadi suara menggunakan Supertonic TTS on-device.
    """
    wav_path = supertonic_tts.synthesize_to_file(teks)
    import shutil
    shutil.copy(str(wav_path), str(lokasi_output))


def putar_suara(lokasi_audio):
    """
    Memutar file suara menggunakan player native / supertonic.
    """
    supertonic_tts.play_audio_file(Path(lokasi_audio))


def main():
    parser = argparse.ArgumentParser(
        description="Sistem suara robot pemandu"
    )

    parser.add_argument(
        "audio",
        help="Lokasi file audio yang akan dikenali"
    )

    parser.add_argument(
        "--play",
        action="store_true",
        help="Putar respons suara setelah dibuat"
    )

    args = parser.parse_args()

    lokasi_input = Path(args.audio)

    if not lokasi_input.exists():
        print(f"ERROR: File audio tidak ditemukan: {lokasi_input}")
        return

    print(f"Memproses audio: {lokasi_input}")

    teks, bahasa = transkripsi_audio(lokasi_input)

    print(f"Bahasa terdeteksi: {bahasa}")
    print(f"Hasil transkripsi: {teks}")

    hasil_tujuan = cari_tujuan(teks)

    if hasil_tujuan:
        print("\nTujuan ditemukan")
        print(f"Ruangan: {hasil_tujuan['nama_ruangan']}")
        print(f"Jurusan: {hasil_tujuan['jurusan']}")
        print(f"Waypoint: {hasil_tujuan['waypoint']}")
    else:
        print("\nTujuan tidak ditemukan.")

    respons = buat_respons(hasil_tujuan)
    print(f"Respons robot: {respons}")

    lokasi_output = AUDIO_DIR / "respons_robot.wav"

    simpan_suara(
        respons,
        lokasi_output
    )

    print(f"Suara disimpan di: {lokasi_output}")

    if args.play:
        putar_suara(lokasi_output)


if __name__ == "__main__":
    main()
