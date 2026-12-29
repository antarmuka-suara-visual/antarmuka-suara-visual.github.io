import sys
from pathlib import Path

import sounddevice as sd
import soundfile as sf
from faster_whisper import WhisperModel

from llm_robot import proses_perintah

BASE_DIR = Path(__file__).resolve().parent.parent
AUDIO_DIR = BASE_DIR / "audio"
RECORDING_PATH = AUDIO_DIR / "rekaman_langsung.wav"
SAMPLE_RATE = 16000
DURATION_SECONDS = 5


def rekam_suara():
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    print(f"\nMendengarkan selama {DURATION_SECONDS} detik...")
    print("Silakan berbicara sekarang.")

    audio = sd.rec(
        int(DURATION_SECONDS * SAMPLE_RATE),
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
    )
    sd.wait()
    sf.write(RECORDING_PATH, audio, SAMPLE_RATE)
    print("Rekaman selesai. Memproses suara...")


def transkripsi(model):
    segments, _ = model.transcribe(
        str(RECORDING_PATH),
        language="id",
        beam_size=5,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500},
    )
    return " ".join(segment.text.strip() for segment in segments).strip()


def main():
    print("Memuat Faster-Whisper...")
    model = WhisperModel("base", device="cpu", compute_type="int8")

    print("=" * 60)
    print("MODE SUARA ROBOT PEMANDU")
    print("Tekan Enter untuk berbicara.")
    print("Ketik q lalu Enter untuk keluar.")
    print("=" * 60)

    while True:
        pilihan = input("\nTekan Enter untuk mulai: ").strip().casefold()
        if pilihan in {"q", "keluar", "exit"}:
            print("Mode suara dihentikan.")
            break

        try:
            rekam_suara()
            teks = transkripsi(model)
        except Exception as error:
            print(f"ERROR mikrofon/Whisper: {error}")
            continue

        if not teks:
            print("Ucapan tidak terdengar. Silakan coba lagi.")
            continue

        print(f"Anda: {teks}")

        try:
            hasil = proses_perintah(teks, gunakan_suara=True)
        except Exception as error:
            print(f"ERROR LLM: {error}")
            continue

        print(f"Robot: {hasil['reply']}")
        print(f"Intent: {hasil['intent']}")

        if hasil["destination"]:
            tujuan = hasil["destination"]
            print(f"Tujuan: {tujuan['nama_ruangan']}")
            print(f"Waypoint: {tujuan['waypoint']}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nMode suara dihentikan.")
        sys.exit(0)
