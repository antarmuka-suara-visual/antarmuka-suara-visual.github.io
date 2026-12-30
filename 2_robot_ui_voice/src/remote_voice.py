"""Klien layanan suara di LAPTOP (pengenalan ucapan + sintesis suara). Selalu opsional: gagal/tak terjangkau -> None -> pemanggil memakai proses lokal.

Alamat laptop dibaca dari VOICE_REMOTE_URL atau berkas ~/.cache/robot_voice_url (ditulis `robot suara nyala` dari laptop; dihapus saat berhenti).
Pemutus sirkuit: setelah gagal, laptop dilewati VOICE_DOWN_S detik agar robot tidak menunggu timeout berulang-ulang.
"""
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np

import voice_auth

URL_FILE = Path(os.path.expanduser(os.environ.get('VOICE_URL_FILE', '~/.cache/robot_voice_url')))
_down_until = 0.0
_lock = threading.Lock()
_last_ok = 0.0


def enabled():
    return os.environ.get('VOICE_REMOTE', '1') != '0'


def base_url():
    if not enabled():
        return None
    url = os.environ.get('VOICE_REMOTE_URL', '').strip()
    if not url:
        try:
            url = URL_FILE.read_text().strip()
        except OSError:
            return None
    return url.rstrip('/') or None


def available():
    return base_url() is not None and time.monotonic() >= _down_until


def _mark_down():
    global _down_until
    _down_until = time.monotonic() + float(os.environ.get('VOICE_DOWN_S', '20'))


def _post(path_query, body, timeout, ctype):
    """-> bytes balasan, atau None (dan laptop ditandai 'mati' sementara)."""
    global _last_ok
    base = base_url()
    secret = voice_auth.load_secret()
    if not base or not secret or time.monotonic() < _down_until:
        return None
    ts, sig = voice_auth.sign(secret, path_query, body)
    req = urllib.request.Request(base + path_query, data=body, method='POST',
                                 headers={'Content-Type': ctype, 'X-Ts': ts, 'X-Sig': sig})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
        _last_ok = time.monotonic()
        return data
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 413):          # permintaan kita yang salah, bukan laptop yang mati
            return None
        _mark_down()
        return None
    except Exception:
        _mark_down()
        return None


def stt(audio, prompt='', hotwords='', timeout=None):
    """float32 mono 16 kHz -> daftar segmen [{text, avg_logprob, no_speech_prob, compression_ratio}], atau None."""
    pcm = (np.clip(np.asarray(audio, dtype=np.float32), -1, 1) * 32767).astype('<i2').tobytes()
    q = urllib.parse.urlencode({'prompt': prompt, 'hotwords': hotwords})
    data = _post('/stt?' + q, pcm, timeout or float(os.environ.get('VOICE_STT_TIMEOUT', '6')), 'application/octet-stream')
    if data is None:
        return None
    try:
        return json.loads(data)['segments']
    except Exception:
        return None


def tts(text, dest, steps=24, voice=None, timeout=None):
    """Sintesis di laptop lalu simpan ke `dest` (cache Jetson). True bila berhasil."""
    body = json.dumps({'text': text, 'steps': steps, 'voice': voice}).encode()
    data = _post('/tts', body, timeout or float(os.environ.get('VOICE_TTS_TIMEOUT', '10')), 'application/json')
    if not data or len(data) < 1000 or data[:4] != b'RIFF':
        return False
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix('.tmp')
    tmp.write_bytes(data)
    tmp.replace(dest)            # atomik: pemutar tidak pernah melihat berkas setengah jadi
    return True


def status():
    """Untuk pemeriksa kesehatan: (ok, keterangan). Tidak mengubah status pemutus."""
    base = base_url()
    if not base:
        return False, 'tidak dikonfigurasi (robot memakai proses lokal)'
    try:
        with urllib.request.urlopen(base + '/health', timeout=3) as r:
            d = json.loads(r.read())
        return bool(d.get('ok')), f"laptop {base.split('//')[-1]}: STT {d.get('stt')}, TTS {'siap' if d.get('tts') else 'belum'}"
    except Exception as exc:
        return False, f'laptop tidak terjangkau ({type(exc).__name__}); robot memakai proses lokal'
