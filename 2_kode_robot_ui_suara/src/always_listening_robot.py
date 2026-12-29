import re
import sys
from collections import deque
from pathlib import Path

import numpy as np
import sounddevice as sd
import soundfile as sf
from faster_whisper import WhisperModel

from llm_robot import proses_perintah

BASE_DIR = Path(__file__).resolve().parent.parent
AUDIO_DIR = BASE_DIR / "audio"
RECORDING_PATH = AUDIO_DIR / "ucapan_otomatis.wav"
SAMPLE_RATE = 16000
FRAME_MS = 30
FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000
PRE_ROLL_FRAMES = 8
START_FRAMES = 4
END_SILENCE_FRAMES = 22
MAX_SPEECH_FRAMES = int(8_000 / FRAME_MS)
MIN_SPEECH_FRAMES = int(350 / FRAME_MS)


def rms(block):
    return float(np.sqrt(np.mean(np.square(block), dtype=np.float64)))


def tunggu_ucapan():
    """Menunggu suara, merekam otomatis, lalu berhenti setelah hening."""
    pre_roll = deque(maxlen=PRE_ROLL_FRAMES)
    recording = []
    active = False
    voiced = 0
    silent = 0
    noise_floor = 0.004

    print("\nRobot: Menunggu Anda berbicara...")

    with sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
        blocksize=FRAME_SAMPLES,
    ) as stream:
        while True:
            block, overflowed = stream.read(FRAME_SAMPLES)
            block = block.copy()
            level = rms(block)

            if not active:
                # Ambang mengikuti suara lingkungan, tetapi tidak terlalu sensitif.
                noise_floor = 0.985 * noise_floor + 0.015 * min(level, 0.04)
                threshold = max(0.015, noise_floor * 3.8)
                pre_roll.append(block)

                if level >= threshold:
                    voiced += 1
                else:
                    voiced = max(0, voiced - 1)

                if voiced >= START_FRAMES:
                    active = True
                    recording.extend(pre_roll)
                    print("Robot: Mendengarkan...")
            else:
                recording.append(block)
                threshold = max(0.013, noise_floor * 3.0)
                if level < threshold:
                    silent += 1
                else:
                    silent = 0

                if silent >= END_SILENCE_FRAMES or len(recording) >= MAX_SPEECH_FRAMES:
                    break

    if len(recording) < MIN_SPEECH_FRAMES:
        return None

    audio = np.concatenate(recording, axis=0)
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    sf.write(RECORDING_PATH, audio, SAMPLE_RATE)
    return RECORDING_PATH


def normalisasi_transkripsi(teks):
    """Merapikan variasi nama yang umum salah dikenali Whisper."""
    teks = re.sub(r"\s+", " ", teks).strip()
    koreksi = {
        r"\b(parian|pa rian|pak riyan|pakrian|perian|prian)\b": "Pak Rian",
        r"\b(pak yani|pakyani|pak nyanyi|pa yani|payani)\b": "Pak Yani",
        r"\b(teknik elektron|teknik electrical|teknik elektro)\b": "Teknik Elektro",
        r"\b(teknik computer|teknik komputer)\b": "Teknik Komputer",
    }
    for pola, pengganti in koreksi.items():
        teks = re.sub(pola, pengganti, teks, flags=re.IGNORECASE)
    return teks


def transkripsi(model, path):
    segments, _ = model.transcribe(
        str(path),
        language="id",
        beam_size=1,
        best_of=1,
        temperature=0.0,
        vad_filter=False,
        condition_on_previous_text=False,
        initial_prompt=(
            "Percakapan robot pemandu kampus dalam bahasa Indonesia. "
            "Nama dosen: Pak Rian dan Pak Yani. "
            "Tujuan: Teknik Elektro, Teknik Komputer, dan Lobi."
        ),
    )
    segments = list(segments)
    teks = " ".join(segment.text.strip() for segment in segments).strip()

    if not teks:
        return ""

    # Abaikan transkripsi dari hening/noise yang sering dihalusinasikan Whisper.
    bersih = re.sub(r"[^\w]", "", teks, flags=re.UNICODE)
    if len(bersih) < 3:
        return ""

    no_speech = [getattr(segment, "no_speech_prob", 0.0) for segment in segments]
    if no_speech and sum(no_speech) / len(no_speech) > 0.72:
        return ""

    halusinasi_hening = (
        "terima kasih telah menonton", "sub indo", "musik", "...",
        "silakan berlangganan", "sampai jumpa di video berikutnya",
    )
    if any(frasa in teks.casefold() for frasa in halusinasi_hening):
        return ""

    return normalisasi_transkripsi(teks)


def main():
    print("Memuat Faster-Whisper sekali saja...")
    model = WhisperModel("tiny", device="cpu", compute_type="int8")
    print("=" * 62)
    print("MODE PERCAKAPAN OTOMATIS")
    print("Tidak perlu menekan Enter. Bicara saja saat robot menunggu.")
    print("Tekan Ctrl+C untuk keluar.")
    print("=" * 62)

    while True:
        path = tunggu_ucapan()
        if not path:
            continue

        print("Robot: Memahami ucapan...")
        teks = transkripsi(model, path)
        if not teks:
            print("Robot: Tidak ada ucapan yang jelas. Kembali menunggu...")
            continue

        print(f"Anda: {teks}")
        hasil = proses_perintah(teks, gunakan_suara=True)
        print(f"Robot: {hasil['reply']}")
        print(f"Intent: {hasil['intent']}")
        if hasil["destination"]:
            print(f"Tujuan: {hasil['destination']['nama_ruangan']}")
            print(f"Waypoint: {hasil['destination']['waypoint']}")
        # Mikrofon baru dibuka lagi setelah TTS selesai agar robot tidak mendengar suaranya sendiri.


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nMode percakapan otomatis dihentikan.")
        sys.exit(0)
