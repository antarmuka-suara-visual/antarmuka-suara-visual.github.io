"""Mikrofon robot: pemilihan perangkat, peredam derau, dan perekaman satu ucapan dengan deteksi akhir bicara (VAD).

Rancangan (lihat juga catatan USB Brio di memori proyek):
- Mikrofon dibuka SEKALI lewat satu proses `parec` dan dipertahankan (ditutup bila tidak dipakai MIC_IDLE_CLOSE dtk). Membuka-tutup
  webcam Brio berulang pernah memutus controller USB, jadi tidak ada buka-tutup per putaran bicara.
- Peredam derau: modul PulseAudio `module-echo-cancel` (WebRTC: noise suppression + high-pass + gain otomatis) dimuat otomatis di atas
  mikrofon pilihan (MIC_PREFER, bawaan 'brio'); bila gagal, jatuh ke mikrofon mentah.
- Akhir ucapan: energi per bingkai 20 ms terhadap lantai derau adaptif; berhenti MIC_HANG_S dtk setelah suara berhenti.
"""
import collections
import os
import subprocess
import threading
import time

import numpy as np

RATE = 16000
FRAME = 320                      # 20 ms
FRAME_S = FRAME / RATE
DENOISE_SOURCE = 'robot_mic'
# Tanpa gain otomatis: diukur di lab ramai, AGC justru mengangkat derau/orang jauh (derau naik, rasio ucapan/derau turun)
DENOISE_ARGS = 'noise_suppression=1 high_pass_filter=1 digital_gain_control=0 analog_gain_control=0 voice_detection=0'
HDMI_FALLBACK_SINK = 'alsa_output.platform-3510000.hda.hdmi-stereo'


class MicError(RuntimeError):
    """Mikrofon tidak bisa dibuka/macet (pesan teknis hanya untuk log)."""


class NoSpeech(Exception):
    """Tidak ada ucapan dalam batas waktu (bukan galat: layar tetap tenang)."""


# ------------------------------------------------------------------ PulseAudio
def _pactl(*args, run=subprocess.run):
    env = dict(os.environ)
    env.setdefault('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')
    try:
        r = run(['pactl', *args], capture_output=True, text=True, timeout=8, env=env)
        return r.returncode, (r.stdout or '').strip()
    except Exception as exc:
        return 1, str(exc)


def list_sources(run=subprocess.run):
    """Nama sumber suara bukan-monitor, urutan pactl."""
    rc, out = _pactl('list', 'short', 'sources', run=run)
    names = []
    for line in out.splitlines():
        parts = line.split('\t') if '\t' in line else line.split()
        if len(parts) >= 2 and not parts[1].endswith('.monitor'):
            names.append(parts[1])
    return names if rc == 0 else []


def choose_master(sources, prefer='brio'):
    """Sumber suara yang dipakai: yang namanya memuat `prefer`; bila tidak ada, mikrofon USB lain; bila tidak ada, None."""
    prefer = (prefer or '').strip().lower()
    usb = [s for s in sources if s != DENOISE_SOURCE and 'usb' in s.lower()]
    if prefer and prefer != 'auto':
        for s in usb:
            if prefer in s.lower():
                return s
    for s in usb:
        if 'brio' not in s.lower():
            return s
    return usb[0] if usb else None


def prepare_source(env=None, run=subprocess.run):
    """-> (nama sumber untuk parec atau None=default, keterangan). Memuat peredam derau bila diminta; tidak pernah melempar galat."""
    env = os.environ if env is None else env
    sources = list_sources(run)
    master = choose_master(sources, env.get('MIC_PREFER', 'brio'))
    if master is None:
        return None, 'tidak ada mikrofon USB; memakai sumber default sistem'
    if env.get('MIC_DENOISE', '1') != '1':
        _pactl('set-default-source', master, run=run)
        return master, f'{master} (tanpa peredam derau)'
    if DENOISE_SOURCE in sources and _denoise_master_ok(master, run):
        _pactl('set-default-source', DENOISE_SOURCE, run=run)   # browser (animasi gelombang suara di layar) memakai mikrofon yang sama
        return DENOISE_SOURCE, f'{master} + peredam derau WebRTC'
    _unload_denoise(run)
    sink = env.get('PULSE_SINK') or HDMI_FALLBACK_SINK
    args = env.get('MIC_DENOISE_ARGS', DENOISE_ARGS)
    rc, out = _pactl('load-module', 'module-echo-cancel', 'use_master_format=1', 'aec_method=webrtc', f'aec_args="{args}"',
                     f'source_master={master}', f'sink_master={sink}', f'source_name={DENOISE_SOURCE}', 'sink_name=robot_echo_unused', run=run)
    if rc == 0:
        _pactl('set-default-source', DENOISE_SOURCE, run=run)
        return DENOISE_SOURCE, f'{master} + peredam derau WebRTC (modul {out})'
    _pactl('set-default-source', master, run=run)
    return master, f'{master} (peredam derau gagal dimuat: {out[:80]})'


def _denoise_master_ok(master, run):
    """Modul peredam masih terpasang pada mikrofon yang sama (bukan sisa perangkat yang sudah dicabut)."""
    rc, out = _pactl('list', 'short', 'modules', run=run)
    return rc == 0 and any(f'source_master={master}' in l for l in out.splitlines() if 'module-echo-cancel' in l)


def _unload_denoise(run=subprocess.run):
    rc, out = _pactl('list', 'short', 'modules', run=run)
    for l in out.splitlines() if rc == 0 else []:
        if 'module-echo-cancel' in l and DENOISE_SOURCE in l:
            _pactl('unload-module', l.split()[0], run=run)


# ------------------------------------------------------------------ pembaca mikrofon
class ParecStream:
    """Satu proses `parec` mono 16 kHz s16le; callback(frame_float32[320]) per 20 ms. close() menghentikannya."""

    def __init__(self, source, callback):
        cmd = ['parec', '--raw', '--format=s16le', f'--rate={RATE}', '--channels=1', '--latency-msec=40']
        if source:
            cmd.append(f'--device={source}')
        env = dict(os.environ)
        env.setdefault('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, bufsize=0)
        self.callback = callback
        self.alive = True
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()

    def _read(self):
        need = FRAME * 2
        buf = b''
        try:
            while True:
                chunk = self.proc.stdout.read(need - len(buf))
                if not chunk:
                    break
                buf += chunk
                if len(buf) >= need:
                    self.callback(np.frombuffer(buf, dtype='<i2').astype(np.float32) / 32768.0)
                    buf = b''
        except Exception:
            pass
        self.alive = False

    def close(self):
        self.alive = False
        try:
            self.proc.terminate()
            self.proc.wait(timeout=2)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass


def rms(x):
    return float(np.sqrt(np.mean(np.square(x)))) if len(x) else 0.0


NOISE_CAP = float(os.environ.get('MIC_NOISE_CAP', '0.08'))


class NoiseRef:
    """Acuan derau latar: persentil ke-75 dari ~8 dtk terakhir, dengan lonjakan dipotong (ucapan/letupan tidak menaikkannya banyak).
    Berbeda dari 'lantai minimum': di ruang ramai yang berfluktuasi, acuan ini mengikuti tingkat keramaian sebenarnya."""

    def __init__(self, seconds=8.0, pct=75.0, default=0.01):
        self.hist = collections.deque(maxlen=int(seconds / FRAME_S))
        self.pct = pct
        self.ref = default
        self.n = 0
        self.frozen = False      # dibekukan selama ucapan berlangsung: suara pengguna sendiri tidak boleh menaikkan 'tingkat keramaian'

    def high(self, pct=90.0):
        """Lonjakan suara latar (mis. orang lain berbicara sesekali): persentil tinggi riwayat; dasar pembeda penutur dekat."""
        return max(self.ref, float(np.percentile(self.hist, pct))) if len(self.hist) >= 50 else self.ref

    def add(self, r):
        if self.frozen:
            return self.ref
        cap = min(self.ref * 2.5 + 0.004, NOISE_CAP)     # batas mutlak: suara robot sendiri yang bocor tidak boleh menaikkan acuan terus-menerus
        self.hist.append(min(r, cap))
        self.n += 1
        if len(self.hist) >= 50 and self.n % 5 == 0:
            self.ref = float(np.percentile(self.hist, self.pct))
        return self.ref


class Endpointer:
    """Mesin keadaan: tunggu ucapan -> rekam -> selesai. Murni (tanpa I/O) agar bisa disetel offline dengan rekaman nyata."""

    def __init__(self, start_x=2.5, min_start=0.02, end_x=2.0, min_end=0.012, hang_s=0.8, min_speech_s=0.3,
                 win=10, need=6, no_speech_s=7.0, max_s=8.0, preroll_s=0.4):
        self.start_x, self.min_start, self.end_x, self.min_end = start_x, min_start, end_x, min_end
        self.hang, self.min_speech, self.no_speech, self.max_s = int(hang_s / FRAME_S), int(min_speech_s / FRAME_S), no_speech_s, max_s
        self.win, self.need = win, need
        self.window = collections.deque(maxlen=win)
        self.pre = collections.deque(maxlen=max(1, int(preroll_s / FRAME_S)))
        self.frames = []
        self.started = False
        self.quiet = 0
        self.voiced = 0
        self.total = 0
        self.capped = False
        self.lvl = 0.0           # puncak bicara berjalan: naik cepat, turun pelan (tidak ikut turun ke tingkat keramaian)
        self.vals = []           # r bingkai bersuara (untuk median = tingkat bicara yang dibandingkan dengan keramaian)
        self.peak = 0.0          # r tertinggi yang terlihat (untuk log penyetelan)
        self.last_hi = 0.0

    def push(self, frame, r, ref):
        """-> 'wait' | 'speech' | 'done' | 'nospeech'"""
        self.total += 1
        hi = max(ref * self.start_x, self.min_start)
        self.last_hi = hi
        if not self.started:
            self.peak = max(self.peak, r)
        en = max(ref * self.end_x, self.min_end)
        if not self.started:
            self.pre.append(frame)
            self.window.append(r > hi)
            if len(self.window) == self.win and sum(self.window) >= self.need:
                self.started, self.frames, self.quiet, self.voiced, self.lvl = True, list(self.pre), 0, 0, hi
                return 'speech'
            return 'nospeech' if self.total * FRAME_S >= self.no_speech else 'wait'
        self.frames.append(frame)
        if r > en:
            self.voiced += 1
            self.vals.append(r)
        self.lvl = self.lvl + (r - self.lvl) * 0.3 if r > self.lvl else self.lvl * 0.995
        # diam = jauh di bawah tingkat bicara penutur (bukan hanya di bawah keramaian): di ruang ramai ucapan tetap bisa berakhir
        if r > max(en, 0.35 * self.lvl):
            self.quiet = 0
        else:
            self.quiet += 1
        if self.quiet >= self.hang:
            if self.voiced >= self.min_speech:
                return 'done'
            self.started, self.frames, self.voiced, self.quiet, self.vals, self.lvl = False, [], 0, 0, [], 0.0   # hanya ketukan/klik singkat: abaikan (termasuk nilai tercatatnya)
            self.window.clear()
            return 'nospeech' if self.total * FRAME_S >= self.no_speech else 'wait'
        if len(self.frames) * FRAME_S >= self.max_s:
            self.capped = True
            return 'done'
        return 'speech'

    def median(self):
        return float(np.median(self.vals)) if self.vals else 0.0

    def audio(self):
        frames = self.frames
        if self.started and self.quiet >= self.hang and not self.capped:   # buang ekor hening (sisakan 0,2 dtk): Whisper lebih cepat
            keep = max(0, len(frames) - max(0, self.quiet - int(0.2 / FRAME_S)))
            frames = frames[:keep] or frames
        return np.concatenate(frames).astype(np.float32)


SADAP = os.environ.get('MIC_REKAM_BENDERA', '/tmp/tela_rekam')   # alat uji: berisi nama berkas .pcm tujuan; tidak ada = tidak merekam


def _sadap(frame):
    """Salin bingkai mikrofon ke berkas HANYA selama berkas bendera ada (perekam data uji). Galat apa pun diabaikan."""
    try:
        if os.path.exists(SADAP):
            with open(SADAP) as f:
                tujuan = f.read().strip()
            if tujuan:
                with open(tujuan, 'ab') as out:
                    out.write((np.clip(frame, -1, 1) * 32767).astype('<i2').tobytes())
    except Exception:
        pass


class Listener:
    """Mikrofon persisten + perekam satu ucapan. `opener(callback, source)` -> objek dengan .alive/.close() (bisa diganti saat uji)."""

    def __init__(self, opener=None, prepare=None, env=None):
        self.env = os.environ if env is None else env
        self.prepare = prepare or (lambda: prepare_source(self.env))
        self.opener = opener or (lambda cb, source: ParecStream(source, cb))
        self.lock = threading.RLock()
        self.q = collections.deque(maxlen=int(30 / FRAME_S))   # maks ~30 dtk tertunda; yang lama dibuang
        self.cv = threading.Condition()
        self.stream = None
        self.noise = NoiseRef()
        self.last_used = 0.0
        self.info = ''
        self.closer = None
        self.hushed = False
        self.hush_until = 0.0
        e = self.env
        self.cfg = dict(start_x=float(e.get('MIC_START_X', '2.5')),       # ucapan dimulai bila > start_x * acuan derau (penutur dekat jauh lebih keras dari keramaian)
                        min_start=float(e.get('MIC_MIN_START', '0.03')),
                        end_x=float(e.get('MIC_END_X', '1.6')),
                        min_end=float(e.get('MIC_MIN_END', '0.012')))
        self.min_level = float(e.get('MIC_MIN_LEVEL', '0.045'))   # penutur depan layar (30-50 cm) >= ini; suara orang jauh di log lab: 0,024-0,038, ucapan nyata: 0,056-0,20
        self.dominance = float(e.get('MIC_DOMINANCE', '2.0'))   # tingkat bicara harus >= ini x keramaian, kalau tidak dianggap suara orang lain

    # -- siklus hidup
    def _on_frame(self, frame):
        _sadap(frame)
        r = rms(frame)
        if not self.hushed and time.monotonic() >= self.hush_until:   # suara robot sendiri tidak ikut menentukan tingkat keramaian
            self.noise.add(r)
        with self.cv:
            self.q.append((frame, r))
            self.cv.notify()

    def hush(self, on, tail=None):
        """Dipanggil saat robot mulai/selesai berbicara (gema ruangan: `tail` dtk sesudahnya juga diabaikan)."""
        self.hushed = bool(on)
        if tail is None:
            tail = float(self.env.get('MIC_HUSH_TAIL', '1.0'))     # gema ruangan + keterlambatan buffer mikrofon
        if not on:
            self.hush_until = time.monotonic() + tail

    def ensure_open(self):
        with self.lock:
            if self.stream is not None and self.stream.alive:
                return
            self._close_locked()
            last = None
            for attempt in range(2):
                source, self.info = self.prepare()
                try:
                    self.stream = self.opener(self._on_frame, source)
                    time.sleep(0.15)
                    if self.stream.alive:
                        self.last_used = time.monotonic()   # penutup otomatis menghitung dari sini
                        print(f'[MIC] dibuka: {self.info}', flush=True)
                        self._start_idle_closer()
                        return
                    last = 'proses perekam langsung berhenti'
                except Exception as exc:
                    last = str(exc)
                self._close_locked()
                if attempt == 0:
                    _unload_denoise()      # mungkin sisa perangkat lama; muat ulang bersih
                    time.sleep(0.5)
            raise MicError(f'mikrofon tidak bisa dibuka: {last}')

    def _close_locked(self):
        if self.stream is not None:
            try:
                self.stream.close()
            except Exception:
                pass
            self.stream = None
        with self.cv:
            self.q.clear()

    def close(self):
        with self.lock:
            self._close_locked()

    def _start_idle_closer(self):
        idle = float(self.env.get('MIC_IDLE_CLOSE', '120'))
        if idle <= 0 or (self.closer and self.closer.is_alive()):
            return

        def loop():
            while True:
                time.sleep(5)
                with self.lock:
                    if self.stream is None:
                        return
                    if time.monotonic() - self.last_used > idle:
                        print('[MIC] ditutup (tidak dipakai).', flush=True)
                        self._close_locked()
                        return
        self.closer = threading.Thread(target=loop, daemon=True)
        self.closer.start()

    # -- perekaman
    def _next(self, timeout=1.5):
        end = time.monotonic() + timeout
        with self.cv:
            while not self.q:
                left = end - time.monotonic()
                if left <= 0 or (self.stream is not None and not self.stream.alive):
                    raise MicError('mikrofon berhenti mengirim suara')
                self.cv.wait(min(left, 0.2))
            return self.q.popleft()

    def record(self, stop, cancel, max_s=8.0, no_speech_s=7.0, hang_s=0.8, min_speech_s=0.3, preroll_s=0.4):
        """Satu ucapan -> float32 mono 16 kHz; None bila dibatalkan; NoSpeech bila tidak ada suara; MicError bila mikrofon bermasalah."""
        self.ensure_open()
        self.last_used = time.monotonic()
        with self.cv:
            self.q.clear()          # buang suara lama (mis. ucapan robot sendiri)
        consumed = 0                                  # bingkai yang sudah dibaca (termasuk rekaman yang dibuang)
        while True:
            left = no_speech_s - consumed * FRAME_S
            if left <= 0:
                raise NoSpeech()
            ep = Endpointer(hang_s=hang_s, min_speech_s=min_speech_s, no_speech_s=left, max_s=max_s, preroll_s=preroll_s, **self.cfg)
            try:
                done = self._record_loop(ep, stop, cancel)
            finally:
                self.noise.frozen = False
            consumed += ep.total
            if done is None:
                return None
            ref0 = self.noise.high()     # penutur depan layar harus jauh lebih keras dari LONJAKAN latar (riwayat dibekukan selama ucapan)
            limit = max(self.min_level, self.dominance * ref0 * (1.5 if ep.capped else 1.0))
            if ep.median() < limit:
                # suara orang lain di sekitar (bukan penutur di depan layar): buang, tetap mendengarkan (pengguna bisa langsung bicara)
                print(f'[MIC] diabaikan: tingkat bicara {ep.median():.3f} < batas {limit:.3f} (minimum {self.min_level:g}; {self.dominance:g} x lonjakan latar {ref0:.3f}){" tanpa jeda" if ep.capped else ""}', flush=True)
                continue
            self.last_capped = ep.capped
            self.last_info = {'median': ep.median(), 'limit': limit, 'margin': ep.median() / limit if limit else 99.0}   # dipakai penyaring transkrip: ucapan yang tingkatnya hanya tipis di atas batas lebih dicurigai
            a = ep.audio()
            print(f'[MIC] ucapan {len(a) / RATE:.1f} dtk, tingkat {ep.median():.3f}, batas {limit:.3f} (acuan keramaian {self.noise.ref:.3f})', flush=True)
            return a

    def _record_loop(self, ep, stop, cancel):
        while True:
            if cancel.is_set():
                return None
            frame, r = self._next()
            self.last_used = time.monotonic()
            state = ep.push(frame, r, self.noise.ref)
            self.noise.frozen = ep.started and r > ep.last_hi * 0.8     # congelkan hanya frame bersuara keras; derau latar tetap menyesuaikan acuan
            if state == 'nospeech':
                print(f'[MIC] tak ada ucapan: puncak {ep.peak:.3f} < ambang {ep.last_hi:.3f} (acuan keramaian {self.noise.ref:.3f})', flush=True)
                raise NoSpeech()
            if stop.is_set():                       # tombol berhenti ditekan
                if ep.started:
                    break
                raise NoSpeech()
            if state == 'done':
                break
        return True


_LISTENER = None
_LISTENER_LOCK = threading.Lock()


def listener():
    global _LISTENER
    with _LISTENER_LOCK:
        if _LISTENER is None:
            _LISTENER = Listener()
            import atexit
            atexit.register(_LISTENER.close)    # parec tidak boleh tertinggal saat aplikasi berhenti
        return _LISTENER


def warm():
    """Muat peredam derau lebih dulu (tanpa membuka mikrofon) agar ucapan pertama tidak menunggu."""
    try:
        source, info = prepare_source()
        print(f'[MIC] siap: {info}', flush=True)
    except Exception as exc:
        print(f'[MIC] persiapan gagal: {exc}', flush=True)
