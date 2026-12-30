from faster_whisper import WhisperModel

print("Memuat model Faster-Whisper...")

model = WhisperModel(
    "base",
    device="cpu",
    compute_type="int8"
)

print("Mulai melakukan transkripsi...")

segments, info = model.transcribe(
    "audio/tes_mikrofon.wav",
    language="id",
    beam_size=5
)

hasil = " ".join(segment.text.strip() for segment in segments)

print(f"Bahasa: {info.language}")
print(f"Hasil transkripsi: {hasil}")
