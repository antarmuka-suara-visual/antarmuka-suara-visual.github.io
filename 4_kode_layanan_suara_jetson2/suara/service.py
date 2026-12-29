"""Layanan suara di LAPTOP untuk robot pemandu: pengenalan ucapan (Whisper, GPU) dan sintesis suara (Supertonic, suara sama dengan robot).

Robot (Jetson) memanggil layanan ini lebih dulu; bila laptop mati/tak terjangkau, robot memakai proses lokalnya. Suara tetap DIPUTAR di speaker robot,
mikrofon tetap di robot: laptop hanya menghitung (rekaman -> teks, teks -> berkas wav).

  POST /stt?prompt=..&hotwords=..   badan = PCM int16 mono 16 kHz  -> JSON {segments:[{text,avg_logprob,no_speech_prob,compression_ratio}], ms, model}
  POST /tts                         badan = JSON {text, steps, voice}  -> audio/wav
  GET  /health                      -> JSON ringkas
Semua POST wajib bertanda tangan HMAC (voice_auth.py).
"""
import json
import os
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / 'src'))
import numpy as np
import voice_auth

PORT = int(os.environ.get('SUARA_PORT', '8768'))
STT_MODEL = os.environ.get('SUARA_STT_MODEL', 'large-v3-turbo')
BEAM = int(os.environ.get('SUARA_STT_BEAM', '3'))
SECRET = voice_auth.load_secret()
STT_LOCK = threading.Lock()
TTS_LOCK = threading.Lock()
STATE = {'stt': None, 'stt_name': None, 'device': None, 'tts_ready': False, 'tts_device': None, 'started': time.time()}


def log(msg):
    print(time.strftime('%H:%M:%S'), msg, flush=True)


def load_stt():
    from faster_whisper import WhisperModel
    for name, device, compute in ((STT_MODEL, 'cuda', 'float16'), ('small', 'cpu', 'int8')):
        try:
            t = time.time()
            m = WhisperModel(name, device=device, compute_type=compute)
            list(m.transcribe(np.zeros(16000, dtype=np.float32), language='id')[0])   # pemanasan (memastikan pustaka CUDA benar-benar bisa dipakai)
            STATE.update(stt=m, stt_name=f'{name}/{device}', device=device)
            log(f'[STT] {name} {device} {compute} siap ({time.time() - t:.1f} dtk)')
            return
        except Exception as exc:
            log(f'[STT] {name} {device} gagal: {exc}')
    raise SystemExit('tidak ada model Whisper yang bisa dimuat')


def _tts_providers(inst, depth=0, seen=None):
    """Penyedia ONNX yang benar-benar dipakai sesi Supertonic (mencari InferenceSession di dalam objek)."""
    seen = seen if seen is not None else set()
    if inst is None or id(inst) in seen or depth > 3:
        return []
    seen.add(id(inst))
    if hasattr(inst, 'get_providers'):
        return list(inst.get_providers())
    for v in list(getattr(inst, '__dict__', {}).values()):
        r = _tts_providers(v, depth + 1, seen)
        if r:
            return r
    return []


def load_tts():
    """Supertonic di GPU (CUDA) bila bisa; gagal -> CPU. Suara/gaya sama dengan robot (modul supertonic_tts yang sama)."""
    import supertonic_tts as st
    use_gpu = os.environ.get('SUARA_TTS_GPU', '1') == '1'
    for gpu in ((True, False) if use_gpu else (False,)):
        try:
            import supertonic.loader as sl
            sl.DEFAULT_ONNX_PROVIDERS = ['CUDAExecutionProvider', 'CPUExecutionProvider'] if gpu else ['CPUExecutionProvider']
            st._TTS_INSTANCE = None
            t = time.time()
            inst = st._get_tts()                                  # paksa model dimuat (jangan lewat cache berkas: kalimat uji bisa sudah ada)
            style = st._get_voice_style(inst, 'cleo')
            inst.synthesize(text='Tes suara pertama.', voice_style=style, lang='id', speed=1.2, total_steps=4, silence_duration=0.1)
            t1 = time.time()
            inst.synthesize(text='Tes suara kedua yang sedikit lebih panjang.', voice_style=style, lang='id', speed=1.2, total_steps=8, silence_duration=0.1)     # pemanasan kernel GPU
            real = _tts_providers(st._TTS_INSTANCE)
            if gpu and 'CUDAExecutionProvider' not in real:
                raise RuntimeError(f'GPU diminta tetapi sesi memakai {real}')      # ORT diam-diam jatuh ke CPU: jangan berpura-pura
            STATE['tts_ready'] = True
            STATE['tts_device'] = 'cuda' if 'CUDAExecutionProvider' in real else 'cpu'
            log(f'[TTS] Supertonic siap di {STATE["tts_device"].upper()} {real} (muat {t1 - t:.1f} dtk, sintesis uji {time.time() - t1:.2f} dtk)')
            return
        except Exception as exc:
            log(f'[TTS] {"GPU" if gpu else "CPU"} gagal: {exc!r}')


def do_stt(pcm16, query):
    audio = np.frombuffer(pcm16, dtype='<i2').astype(np.float32) / 32768.0
    t = time.time()
    with STT_LOCK:
        segs, _ = STATE['stt'].transcribe(audio, language='id', beam_size=BEAM, temperature=0.0, vad_filter=True,
                                          vad_parameters=dict(min_silence_duration_ms=250), condition_on_previous_text=False,
                                          initial_prompt=query.get('prompt') or None, hotwords=query.get('hotwords') or None,
                                          no_speech_threshold=0.6)
        out = [dict(text=s.text.strip(), avg_logprob=float(s.avg_logprob), no_speech_prob=float(s.no_speech_prob),
                    compression_ratio=float(s.compression_ratio)) for s in segs]
    ms = int((time.time() - t) * 1000)
    log(f'[STT] {len(audio) / 16000:.1f} dtk audio -> {ms} ms: {" ".join(s["text"] for s in out)[:70]!r}')
    return {'segments': out, 'ms': ms, 'model': STATE['stt_name']}


def do_tts(req):
    import supertonic_tts as st
    text = str(req.get('text') or '').strip()
    if not text or len(text) > 1500:
        raise ValueError('teks kosong/terlalu panjang')
    t = time.time()
    with TTS_LOCK:
        path = st.synthesize_to_file(text, voice_name=req.get('voice') or None, steps=int(req.get('steps') or 24))
    log(f'[TTS] {len(text)} huruf -> {(time.time() - t) * 1000:.0f} ms')
    return Path(path).read_bytes()


class Handler(BaseHTTPRequestHandler):
    server_version = 'SuaraPemandu'

    def log_message(self, *a):
        pass

    def _send(self, code, data, ctype='application/json'):
        body = data if isinstance(data, (bytes, bytearray)) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.split('?')[0] == '/health':
            return self._send(200, {'ok': True, 'stt': STATE['stt_name'], 'tts': STATE['tts_ready'], 'tts_device': STATE['tts_device'], 'uptime': int(time.time() - STATE['started'])})
        self._send(404, {'error': 'tidak ada'})

    def do_POST(self):
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if size < 0 or size > 8_000_000:
                return self._send(413, {'error': 'terlalu besar'})
            body = self.rfile.read(size)
            if not voice_auth.verify(SECRET, self.path, body, self.headers.get('X-Ts'), self.headers.get('X-Sig')):
                log(f'[AUTH] ditolak dari {self.client_address[0]}')
                return self._send(401, {'error': 'tanda tangan tidak sah'})
            route, _, qs = self.path.partition('?')
            query = {k: v[0] for k, v in urllib.parse.parse_qs(qs).items()}
            if route == '/stt':
                if STATE['stt'] is None:
                    return self._send(503, {'error': 'model belum siap'})
                return self._send(200, do_stt(body, query))
            if route == '/tts':
                if not STATE['tts_ready']:
                    return self._send(503, {'error': 'suara belum siap'})
                return self._send(200, do_tts(json.loads(body or b'{}')), 'audio/wav')
            self._send(404, {'error': 'tidak ada'})
        except (ValueError, KeyError) as exc:
            self._send(400, {'error': str(exc)})
        except Exception as exc:
            log(f'[ERR] {exc!r}')
            self._send(500, {'error': 'galat layanan'})


def main():
    if not SECRET:
        raise SystemExit('rahasia bersama ~/.robot_presence_secret tidak ada')
    srv = ThreadingHTTPServer(('0.0.0.0', PORT), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()     # buka dulu: /tts bisa dipakai selagi Whisper masih dimuat
    log(f'layanan suara mendengarkan di :{PORT} (model dimuat di latar belakang)')
    threading.Thread(target=load_tts, daemon=True).start()
    load_stt()
    log('layanan suara SIAP (STT + TTS)')
    threading.Event().wait()


if __name__ == '__main__':
    main()
