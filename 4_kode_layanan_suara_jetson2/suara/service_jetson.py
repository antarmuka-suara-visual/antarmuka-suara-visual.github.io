"""Layanan suara di JETSON 2 (varian dari layanan laptop; STT = Whisper PyTorch fp16 GPU) untuk robot pemandu: pengenalan ucapan (Whisper, GPU) dan sintesis suara (Supertonic, suara sama dengan robot).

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
SECRET = voice_auth.load_secret()
STT_LOCK = threading.Lock()
NOSPEECH_ID = None
BEAM_RETRY_LP = float(os.environ.get('SUARA_BEAM_RETRY_LP', '-0.6'))
EXTRA_PROMPT = ''      # petunjuk tambahan menyebabkan Whisper menyalin frasa akhir (iya -> 'Tidak usah.'): dimatikan
TTS_MAX_STEPS = int(os.environ.get('SUARA_TTS_MAX_STEPS', '12'))      # 24 langkah ~2x lebih lambat; 12 masih jernih
TTS_LOCK = threading.Lock()
STATE = {'stt': None, 'stt_name': None, 'device': None, 'tts_ready': False, 'tts_device': None, 'started': time.time()}


def log(msg):
    print(time.strftime('%H:%M:%S'), msg, flush=True)


import re as _re
DENOISE = os.environ.get('SUARA_DENOISE', '1') == '1'
_ECHO = ('nama dosen kampus', 'contoh ucapan', 'teknik komputer teknik elektro', 'pak sus pak ubai', 'pak ubai pak yani', 'bu orin bu fanda', 'pak rian pak roni')


def _norm_words(t):
    return _re.sub(r'[^a-z0-9 ]', ' ', t.lower()).split()


def _bad_text(text):
    """Halusinasi di tempat ramai: gema petunjuk (daftar nama dosen) atau pengulangan kata/frasa."""
    w = _norm_words(text)
    j = ' '.join(w)
    if any(m in j for m in _ECHO):
        return 'gema-petunjuk'
    if len(w) >= 6:
        for n in (1, 2, 3):
            grams = [' '.join(w[i:i + n]) for i in range(len(w) - n + 1)]
            if grams and max(grams.count(g) for g in set(grams)) >= (4 if n == 1 else 3):
                return 'pengulangan'
    return None


def _denoise(audio):
    """Pengurangan derau spektral (noisereduce, non-stasioner). Uji: suara bersih tidak berubah; berderau jauh lebih baik."""
    try:
        import noisereduce as nr
        return nr.reduce_noise(y=audio, sr=16000, stationary=False, prop_decrease=0.9).astype(np.float32)
    except Exception as exc:
        log(f'[STT] denoise dilewati: {exc!r}')
        return audio


def load_stt():
    """Whisper di GPU Jetson 2 lewat PyTorch fp16 (CTranslate2 tidak punya build CUDA aarch64). Greedy: beam 5 tidak menambah akurasi tetapi +0,26 dtk."""
    import torch
    from transformers import WhisperForConditionalGeneration, WhisperProcessor
    name = 'openai/' + ('whisper-' + STT_MODEL if not STT_MODEL.startswith('whisper') else STT_MODEL)
    t = time.time()
    proc = WhisperProcessor.from_pretrained(name)
    model = WhisperForConditionalGeneration.from_pretrained(name, torch_dtype=torch.float16, low_cpu_mem_usage=True).cuda().eval()
    global NOSPEECH_ID
    for tk in ('<|nospeech|>', '<|nocaptions|>'):
        i = proc.tokenizer.convert_tokens_to_ids(tk)
        if isinstance(i, int) and i != proc.tokenizer.unk_token_id:
            NOSPEECH_ID = i
            break
    log(f'[STT] token tanpa-ucapan id={NOSPEECH_ID}')
    STATE.update(stt=(proc, model), stt_name=f'{name.split("/")[-1]}/cuda-fp16', device='cuda')
    _transcribe(np.zeros(16000, dtype=np.float32), '')
    _transcribe(np.random.randn(32000).astype(np.float32) * 0.01, '')
    log(f'[STT] {name} cuda fp16 siap ({time.time() - t:.1f} dtk)')


def _transcribe(audio, prompt):
    import torch
    import zlib
    proc, model = STATE['stt']
    if len(audio) < 1600 or float(np.sqrt(np.mean(audio ** 2))) < 0.002:       # hening: jangan beri Whisper kesempatan berhalusinasi
        return []
    if prompt:
        prompt = prompt.rstrip() + EXTRA_PROMPT          # frasa persetujuan pendek yang sering diucapkan setelah robot menawarkan antar
    if DENOISE:
        audio = _denoise(audio)
    feats = proc(audio, sampling_rate=16000, return_tensors='pt').input_features.to('cuda', torch.float16)
    kw = {}
    if prompt:
        kw["prompt_ids"] = torch.tensor(proc.get_prompt_ids(prompt[-400:])).to("cuda")
    with torch.inference_mode():
        enc = model.model.encoder(feats)                    # encoder sekali, dipakai ulang untuk skor "tidak ada ucapan" dan decoding
        nsp = 0.0
        if NOSPEECH_ID is not None:
            sot = proc.tokenizer.convert_tokens_to_ids('<|startoftranscript|>')
            lg = model(encoder_outputs=enc, decoder_input_ids=torch.tensor([[sot]], device='cuda')).logits[0, -1].float()
            nsp = float(torch.softmax(lg, -1)[NOSPEECH_ID])
        best = None
        short = len(audio) < 24000                          # ucapan < 1,5 dtk (iya/tidak/nama): petunjuk bisa menyesatkan
        attempts = [(1, True), (1, False)] if short else [(1, True), (5, True)]     # pendek: coba tanpa petunjuk (cepat); panjang: beam search
        thr = -0.4 if short else BEAM_RETRY_LP
        for beams, use_prompt in attempts:               # greedy dulu; keyakinan rendah -> beam search / tanpa petunjuk, ambil yang paling yakin
            out = model.generate(encoder_outputs=enc, language='id', task='transcribe', num_beams=beams, max_new_tokens=min(96, int(len(audio) / 16000 * 7) + 12),
                                 return_dict_in_generate=True, output_scores=True, **(kw if use_prompt else {}))
            seq = out.sequences
            if beams == 1:
                ts = model.compute_transition_scores(seq, out.scores, normalize_logits=True)
                lp = float(ts[0].float().mean()) if ts.shape[1] else -5.0
            else:
                lp = float(out.sequences_scores[0])
            if best is None or lp > best[0]:
                best = (lp, seq)
            if best[0] >= thr:
                break
        lp, seq = best
    ids = seq[0].tolist()
    nots = proc.tokenizer.convert_tokens_to_ids('<|notimestamps|>')
    if nots in ids:                       # buang petunjuk (prompt) yang ikut dikeluarkan sebelum ucapan sebenarnya
        ids = ids[len(ids) - ids[::-1].index(nots):]
    text = proc.tokenizer.decode(ids, skip_special_tokens=True).strip()
    why = _bad_text(text)
    if why:                                           # halusinasi: coba sekali lagi TANPA petunjuk, bila masih buruk -> kosong
        log(f'[STT] hasil ditolak ({why}): {text[:60]!r}')
        with torch.inference_mode():
            o2 = model.generate(encoder_outputs=enc, language='id', task='transcribe', num_beams=1, max_new_tokens=min(96, int(len(audio) / 16000 * 7) + 12),
                                return_dict_in_generate=True, output_scores=True)
            ts2 = model.compute_transition_scores(o2.sequences, o2.scores, normalize_logits=True)
        i2 = o2.sequences[0].tolist()
        if nots in i2:
            i2 = i2[len(i2) - i2[::-1].index(nots):]
        t2 = proc.tokenizer.decode(i2, skip_special_tokens=True).strip()
        if not t2 or _bad_text(t2):
            return []
        text, lp = t2, (float(ts2[0].float().mean()) if ts2.shape[1] else -5.0)
    if not text:
        return []
    raw = text.encode()
    cr = len(raw) / max(1, len(zlib.compress(raw)))
    del out, enc, feats
    torch.cuda.empty_cache()
    return [dict(text=text, avg_logprob=lp, no_speech_prob=nsp, compression_ratio=cr)]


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


def _ort_tuning(on):
    """Suntik opsi hemat memori ke sesi ONNX CUDA (pemuat Supertonic membuang opsi berbentuk tuple): arena tidak membengkak, cuDNN tanpa workspace maksimum."""
    import onnxruntime as ort
    if not hasattr(ort, '_IS_ASLI'):
        ort._IS_ASLI = ort.InferenceSession
    asli = ort._IS_ASLI
    if not on:
        ort.InferenceSession = asli
        return

    class _IS(asli):
        def __init__(self, path, sess_options=None, providers=None, **kw):
            if providers and 'CUDAExecutionProvider' in providers:
                providers = [('CUDAExecutionProvider', {'arena_extend_strategy': 'kSameAsRequested', 'cudnn_conv_algo_search': 'HEURISTIC',
                                                        'cudnn_conv_use_max_workspace': '0'}) if p == 'CUDAExecutionProvider' else p for p in providers]
            super().__init__(path, sess_options=sess_options, providers=providers, **kw)
    ort.InferenceSession = _IS


def _trim():
    """Kembalikan memori bebas ke sistem (gc + cache CUDA + malloc_trim)."""
    import gc
    import ctypes
    gc.collect()
    try:
        import torch
        torch.cuda.empty_cache()
    except Exception:
        pass
    try:
        ctypes.CDLL('libc.so.6').malloc_trim(0)
    except Exception:
        pass


def load_tts():
    """Supertonic di GPU (CUDA) bila bisa; gagal -> CPU. Suara/gaya sama dengan robot (modul supertonic_tts yang sama)."""
    import supertonic_tts as st
    use_gpu = os.environ.get('SUARA_TTS_GPU', '1') == '1'
    for mode in (('tuned', 'plain', 'cpu') if use_gpu else ('cpu',)):
        gpu = mode != 'cpu'
        _ort_tuning(mode == 'tuned')
        try:
            import supertonic.loader as sl
            sl.DEFAULT_ONNX_PROVIDERS = ["CUDAExecutionProvider", "CPUExecutionProvider"] if gpu else ['CPUExecutionProvider']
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
            log(f'[TTS] mode {mode} gagal: {exc!r}')


def do_stt(pcm16, query):
    audio = np.frombuffer(pcm16, dtype='<i2').astype(np.float32) / 32768.0
    t = time.time()
    with STT_LOCK:
        out = _transcribe(audio, ((query.get('prompt') or '') + ' ' + (query.get('hotwords') or '')).strip())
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
        path = st.synthesize_to_file(text, voice_name=req.get('voice') or None, steps=min(int(req.get('steps') or 24), TTS_MAX_STEPS))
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
    for _ in range(90):
        if STATE['tts_ready']:
            break
        time.sleep(1)
    _trim()
    log('layanan suara SIAP (STT + TTS)')
    threading.Event().wait()


if __name__ == '__main__':
    main()
