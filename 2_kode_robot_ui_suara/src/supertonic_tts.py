"""
Modul Integrasi Supertonic-3 TTS untuk Robot Pemandu v9
Tuning Khusus: Karakter CLEO Super Ceria, Semangat, Penuh Energi & Natural.
"""

import os
import sys
import time
import hashlib
import threading
from pathlib import Path

_TTS_INSTANCE = None
_STYLE_CACHE = {}
_LOCK = threading.Lock()
_CURRENT_PROC = None

BASE_DIR = Path(__file__).resolve().parent.parent
AUDIO_DIR = BASE_DIR / "audio"
TTS_CACHE_DIR = AUDIO_DIR / "tts_cache"

try:
    import winsound
    HAS_WINSOUND = True
except ImportError:
    HAS_WINSOUND = False


def _get_tts():
    global _TTS_INSTANCE
    with _LOCK:
        if _TTS_INSTANCE is None:
            print("[Supertonic] Memuat model TTS on-device...", flush=True)
            from supertonic import TTS
            _TTS_INSTANCE = TTS(model="supertonic-3", auto_download=True)
            print("[Supertonic] Siap digunakan!", flush=True)
        return _TTS_INSTANCE


def _get_voice_style(tts, voice_name="cleo"):
    v = voice_name.lower().strip()
    if v in _STYLE_CACHE:
        return _STYLE_CACHE[v]

    from supertonic import Style

    if v == "cleo":
        # Profil CLEO WARM STUDIO (Terinspirasi Putri Maharani):
        # 65% F2 (intonasi wanita modern & ekspresif) + 22% F1 (kehangatan vokal dada) + 13% F4 (keluwesan lembut)
        f2 = tts.get_voice_style("F2")
        f1 = tts.get_voice_style("F1")
        f4 = tts.get_voice_style("F4")
        style = Style(
            0.65 * f2.ttl + 0.22 * f1.ttl + 0.13 * f4.ttl,
            0.65 * f2.dp  + 0.22 * f1.dp  + 0.13 * f4.dp
        )
    elif v == "bimo":
        # Racikan Pria Kasual & Asik (65% M3 + 35% M1)
        m3 = tts.get_voice_style("M3")
        m1 = tts.get_voice_style("M1")
        style = Style(
            0.65 * m3.ttl + 0.35 * m1.ttl,
            0.65 * m3.dp  + 0.35 * m1.dp
        )
    elif v.upper() in ["F1", "F2", "F3", "F4", "F5", "M1", "M2", "M3", "M4", "M5"]:
        style = tts.get_voice_style(v.upper())
    else:
        # Default fallback ke racikan Cleo
        f4 = tts.get_voice_style("F4")
        f1 = tts.get_voice_style("F1")
        style = Style(0.60 * f4.ttl + 0.40 * f1.ttl, 0.60 * f4.dp + 0.40 * f1.dp)

    _STYLE_CACHE[v] = style
    return style


def rapikan_teks(text: str) -> str:
    """Mengatur jeda agar intonasi bersemangat dan mengalir alami."""
    t = text.strip()
    t = t.replace("...", ", ")
    t = t.replace(";", ",")
    t = t.replace(" - ", ", ")
    return t


def cache_path(text: str, voice_name: str = None) -> Path:
    """Lokasi file cache untuk teks ini (ada atau belum)."""
    voice = voice_name or os.environ.get("SUPERTONIC_VOICE", "cleo")
    key = hashlib.sha1(f"{voice}_warm_studio_{rapikan_teks(text)}".encode("utf-8")).hexdigest()
    return TTS_CACHE_DIR / f"{key}.wav"


def is_cached(text: str, voice_name: str = None) -> bool:
    p = cache_path(text, voice_name)
    return p.exists() and p.stat().st_size > 1000


def synthesize_to_file(text: str, voice_name: str = None, steps: int = None) -> Path:
    """
    Mensintesis ucapan ke file .wav dengan caching otomatis.
    steps: langkah difusi (bawaan SUPERTONIC_STEPS=24, kualitas penuh); jawaban langsung di Jetson memakai lebih sedikit.
    """
    TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    voice = voice_name or os.environ.get("SUPERTONIC_VOICE", "cleo")
    teks_bersih = rapikan_teks(text)
    output_wav = cache_path(text, voice)

    if output_wav.exists() and output_wav.stat().st_size > 1000:
        return output_wav

    tts = _get_tts()
    style = _get_voice_style(tts, voice)

    # Tempo 1.20x (luwes, natural, conversational) dengan 24 diffusion steps (resolusi tinggi & hangat)
    speed = float(os.environ.get("SUPERTONIC_SPEED", "1.20"))
    steps = int(steps or os.environ.get("SUPERTONIC_STEPS", "24"))

    wav, dur = tts.synthesize(
        text=teks_bersih,
        voice_style=style,
        lang="id",
        speed=speed,
        total_steps=steps,
        silence_duration=0.10
    )
    import numpy as np
    audio = wav.squeeze()
    max_val = np.max(np.abs(audio))
    if max_val > 0:
        audio = audio / max_val * 0.92
    tts.save_audio(audio, str(output_wav))
    return output_wav


def stop_playback():
    """Menghentikan audio yang sedang diputar saat ini secara instan."""
    global _CURRENT_PROC
    if HAS_WINSOUND:
        try:
            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:
            pass
    try:
        import sounddevice as sd
        sd.stop()
    except Exception:
        pass
    if _CURRENT_PROC is not None:
        try:
            if _CURRENT_PROC.poll() is None:
                _CURRENT_PROC.terminate()
        except Exception:
            pass
        _CURRENT_PROC = None


def play_audio_file(file_path: Path, stop_event: threading.Event = None) -> bool:
    """
    Memutar file audio ke speaker (mendukung Windows dan Linux).
    """
    global _CURRENT_PROC
    abs_path = str(file_path.resolve())

    if stop_event and stop_event.is_set():
        return False

    if HAS_WINSOUND:
        try:
            winsound.PlaySound(abs_path, winsound.SND_FILENAME)
            return True
        except Exception as e:
            print(f"[Supertonic Playback Error] {e}", flush=True)

    # Linux / Non-Windows: coba player sistem berurutan; bila satu gagal (mis. pw-play tanpa node PipeWire saat
    # perangkat dipegang PulseAudio), lanjut ke player berikutnya. Urutan bisa diatur TTS_PLAYER="paplay,aplay".
    import shutil
    import subprocess
    order = [p for p in os.environ.get("TTS_PLAYER", "paplay,pw-play,aplay,ffplay").split(",") if p]
    for name in order:
        player = shutil.which(name.strip())
        if not player:
            continue
        args = [player, abs_path]
        if name.strip() == "paplay":  # buffer lebih besar: suara tidak patah-patah saat CPU sibuk (Nav2/LLM/sintesis)
            args = [player, f"--latency-msec={os.environ.get('TTS_LATENCY_MS', '250')}", abs_path]
        if "ffplay" in player:
            args = [player, "-nodisp", "-autoexit", "-loglevel", "quiet", abs_path]
        try:
            proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            _CURRENT_PROC = proc
            while proc.poll() is None:
                if stop_event and stop_event.is_set():
                    proc.terminate()
                    return False
                time.sleep(0.04)
            if proc.returncode == 0:
                return True
            print(f"[Playback] {name} gagal (kode {proc.returncode}); mencoba player berikutnya.", flush=True)
        except Exception as err:
            print(f"[Playback player error] {name}: {err}", flush=True)

    # Fallback Linux: sounddevice
    try:
        import sounddevice as sd
        import soundfile as sf
        data, fs = sf.read(abs_path)
        sd.play(data, fs)
        while sd.get_stream().active:
            if stop_event and stop_event.is_set():
                sd.stop()
                return False
            time.sleep(0.04)
        return True
    except Exception as exc:
        print(f"[Fallback sounddevice error] {exc}", flush=True)

    return False


def bicara(text: str, stop_event: threading.Event = None) -> bool:
    """
    Fungsi utama untuk mengeluarkan suara robot.
    """
    if os.environ.get("TTS_DISABLED") == "1":
        return True

    if not text or not text.strip():
        return True

    if stop_event and stop_event.is_set():
        return False

    try:
        wav_path = synthesize_to_file(text)
        if stop_event and stop_event.is_set():
            return False

        play_audio_file(wav_path, stop_event)
        return True
    except Exception as exc:
        print(f"[Supertonic TTS Error] {exc}", flush=True)
        return False
