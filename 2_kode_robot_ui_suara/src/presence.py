"""Kehadiran pengguna dari layanan kamera (laptop atau lokal): penerima HTTP + logika keputusan.

Alur: layanan kamera mengirim KEADAAN berkala (POST /presence, HMAC) -> Presence menyimpan keadaan terbaru ->
Behavior memutuskan (menyapa, mengingatkan mengikuti, kembali ke layar idle). Backend bereaksi pada keadaan,
bukan event satu kali, jadi paket hilang tidak membuat sapaan terlewat. Bila layanan kamera mati/tidak terhubung,
keadaan menjadi basi (stale) dan robot berperilaku persis seperti tanpa kamera.

Penerima TIDAK mengendalikan robot: hanya mengisi keadaan kehadiran. Dengan PRESENCE_BIND=0.0.0.0 (mode laptop)
semua permintaan wajib bertanda tangan HMAC dengan rahasia bersama.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STATES = ('IDLE', 'DETECTED', 'APPROACHING', 'LOCKED', 'LOST_SHORT', 'SEARCHING')
MAX_BODY = 32768


def _env_f(name, default):
    try:
        v = float(os.environ.get(name, default))
        return v if math.isfinite(v) else float(default)
    except (TypeError, ValueError):
        return float(default)


def secret_file():
    return Path(os.path.expanduser(os.environ.get('ROBOT_PRESENCE_SECRET_FILE') or '~/.robot_presence_secret'))


def load_secret():
    try:
        return secret_file().read_text().strip()
    except OSError:
        return ''


def clean_state(raw):
    """Saring keadaan dari jaringan: hanya kunci dikenal, tipe & rentang dicek. None bila tidak valid."""
    if not isinstance(raw, dict) or raw.get('state') not in STATES:
        return None

    def num(key, lo, hi, default=None):
        v = raw.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            return default
        return min(max(float(v), lo), hi)

    def integer(key, hi):
        v = raw.get(key)
        return int(min(max(v, 0), hi)) if isinstance(v, int) and not isinstance(v, bool) else 0

    return {
        'state': raw['state'],
        'target': integer('target', 10 ** 9) or None,
        'verified': raw.get('verified') is True,
        'lock_id': integer('lock_id', 10 ** 9),
        'face_score': num('face_score', -1.0, 1.0),
        'other_face_max': num('other_face_max', -1.0, 1.0),
        'engaged': raw.get('engaged') is True,
        'visit_id': integer('visit_id', 10 ** 9),
        'engaged_distance': num('engaged_distance', 0.0, 50.0),
        'target_distance': num('target_distance', 0.0, 50.0),
        'target_looking': raw.get('target_looking') is True,
        'people': integer('people', 50),
        'nearest_m': num('nearest_m', 0.0, 50.0),
        'camera_ok': raw.get('camera_ok') is True,
        'healthy': raw.get('healthy') is True,
        'fps': num('fps', 0.0, 1000.0, 0.0),
        'rss_mb': num('rss_mb', 0.0, 1e6, 0.0),
    }


class Presence:
    """Keadaan kehadiran terbaru (thread-safe)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state = None
        self.rx = 0.0                    # waktu monotonik penerimaan terakhir
        self.session, self.seq = None, -1
        self.count, self.rejected = 0, 0
        self.source = ''
        self.events = []

    def update(self, payload, now=None):
        """Return (ok, pesan). Menolak paket lama/ulang dalam sesi yang sama."""
        now = time.monotonic() if now is None else now
        if not isinstance(payload, dict) or payload.get('v') != 1:
            return False, 'versi/format tidak dikenal'
        session, seq = payload.get('session'), payload.get('seq')
        if not isinstance(session, str) or not 0 < len(session) <= 64 or isinstance(seq, bool) or not isinstance(seq, int):
            return False, 'sesi/seq tidak valid'
        state = clean_state(payload.get('state'))
        if state is None:
            return False, 'keadaan tidak valid'
        with self.lock:
            if session == self.session and seq <= self.seq:
                self.rejected += 1
                return False, 'paket lama/duplikat'
            self.session, self.seq = session, seq
            self.state, self.rx = state, now
            self.count += 1
            self.source = str(payload.get('source', ''))[:64]
            evs = payload.get('events')
            self.events = [str(e.get('event', ''))[:40] for e in evs[-10:] if isinstance(e, dict)] if isinstance(evs, list) else []
        return True, 'ok'

    def view(self, now=None, stale_s=None):
        """Keadaan untuk keputusan. Basi -> 'available': False dan keadaan IDLE (seolah tidak ada orang)."""
        now = time.monotonic() if now is None else now
        stale = _env_f('PRESENCE_STALE_S', 2.5) if stale_s is None else stale_s
        with self.lock:
            st, rx = self.state, self.rx
            out = {'received': self.count, 'rejected': self.rejected, 'source': self.source, 'events': list(self.events),
               'session': self.session}
        fresh = st is not None and now - rx <= stale
        out['age'] = None if st is None else round(now - rx, 2)
        out['available'] = bool(fresh and st['healthy'])
        out['fresh'] = bool(fresh)
        if fresh:
            out.update(st)
        else:
            out.update({'state': 'IDLE', 'target': None, 'verified': False, 'lock_id': (st or {}).get('lock_id', 0),
                        'engaged': False, 'visit_id': (st or {}).get('visit_id', 0), 'engaged_distance': None,
                        'face_score': None, 'other_face_max': None,
                        'target_distance': None, 'target_looking': False, 'people': 0, 'nearest_m': None,
                        'camera_ok': False, 'healthy': False, 'fps': 0.0, 'rss_mb': 0.0})
        return out


_ALAMAT_SUARA = {'t': {}, 'lock': threading.Lock()}     # ip -> waktu pemeriksaan terakhir (batasi: sekali per 30 dtk per alamat)


def perbarui_alamat_suara(ip, log=print, port=None, url_file=None, now=time.monotonic):
    """Laptop pengirim kehadiran (paket bertanda tangan HMAC) = laptop layanan suara. Bila alamatnya berbeda dari yang tertulis di ~/.cache/robot_voice_url
    (Jetson/laptop pindah jaringan), tulis alamat baru SETELAH layanan suara di sana menjawab /health. Tidak menyentuh bila VOICE_REMOTE_URL diisi eksplisit,
    VOICE_REMOTE=0, atau alamat itu loopback. Dijalankan di thread terpisah agar penerima tidak tertahan; gagal = diam."""
    if not ip or ip.startswith('127.') or ip == '::1' or os.environ.get('VOICE_REMOTE_URL', '').strip() or os.environ.get('VOICE_REMOTE', '1') == '0':
        return False
    port = port or int(os.environ.get('VOICE_REMOTE_PORT', '8768'))
    with _ALAMAT_SUARA['lock']:
        if now() - _ALAMAT_SUARA['t'].get(ip, -1e9) < 30.0:
            return False
        _ALAMAT_SUARA['t'][ip] = now()
    from pathlib import Path
    import urllib.request
    f = Path(url_file or os.path.expanduser(os.environ.get('VOICE_URL_FILE', '~/.cache/robot_voice_url')))
    baru = f'http://{ip}:{port}'
    try:
        if f.read_text().strip().rstrip('/') == baru:
            return False
    except OSError:
        pass
    def kerja():
        try:
            with urllib.request.urlopen(baru + '/health', timeout=2.5) as r:
                if not json.load(r).get('ok'):
                    return
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix('.tmp')
            tmp.write_text(baru + '\n')
            os.replace(tmp, f)
            log(f'[PRESENCE] alamat layanan suara laptop diperbarui otomatis: {baru}')
        except Exception:
            pass
    threading.Thread(target=kerja, daemon=True).start()
    return True


class Receiver:
    """Server HTTP kecil khusus kehadiran (port terpisah dari API UI)."""

    def __init__(self, presence: Presence, host=None, port=None, log=print, busy_fn=None):
        self.presence, self.log = presence, log
        self.busy_fn = busy_fn           # () -> bool: robot sedang dipakai? (dilaporkan ke layanan kamera di balasan)
        self.host = host or os.environ.get('PRESENCE_BIND', '127.0.0.1')
        self.port = int(os.environ.get('PRESENCE_PORT', '8766')) if port is None else port
        self.secret = load_secret()
        self.server = None
        self.thread = None

    def start(self):
        if not self.secret:
            self.log(f'[PRESENCE] rahasia bersama tidak ada di {secret_file()}: penerima TIDAK dijalankan')
            return False
        presence, secret, log, busy_fn = self.presence, self.secret, self.log, self.busy_fn

        class H(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'
            timeout = 5

            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                body = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path.split('?')[0] == '/presence/health':
                    v = presence.view()
                    self._send(200, {'available': v['available'], 'age': v['age'], 'received': v['received']})
                else:
                    self._send(404, {'error': 'tidak ada'})

            def do_POST(self):
                if self.path.split('?')[0] != '/presence':
                    self._send(404, {'error': 'tidak ada'})
                    return
                try:
                    size = int(self.headers.get('Content-Length', '0'))
                except ValueError:
                    size = -1
                if not 0 < size <= MAX_BODY:
                    self.close_connection = True
                    self._send(413 if size > MAX_BODY else 400, {'error': 'ukuran tidak valid'})
                    return
                body = self.rfile.read(size)
                sig = self.headers.get('X-Presence-Sig', '')
                good = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
                if not hmac.compare_digest(good, sig):
                    log(f'[PRESENCE] tanda tangan salah dari {self.client_address[0]}')
                    self._send(403, {'error': 'tanda tangan salah'})
                    return
                try:
                    payload = json.loads(body)
                except ValueError:
                    self._send(400, {'error': 'JSON tidak valid'})
                    return
                ok, msg = presence.update(payload)
                reply = {'ok': ok, 'msg': msg}
                if ok:
                    try:
                        perbarui_alamat_suara(self.client_address[0], log)
                    except Exception:
                        pass                      # pembaruan alamat suara tidak boleh mengganggu kehadiran
                if ok and busy_fn is not None:
                    try:
                        reply['busy'] = bool(busy_fn())
                    except Exception:
                        pass                      # tanpa 'busy' = tidak diketahui: layanan kamera tidak akan melepas kunci
                self._send(200 if ok else 409 if 'lama' in msg else 400, reply)

        class Quiet(ThreadingHTTPServer):
            allow_reuse_address = True
            daemon_threads = True

            def handle_error(self, request, client_address):
                import sys
                exc = sys.exc_info()[1]
                if not isinstance(exc, (OSError, TimeoutError)):      # putus/timeout klien itu wajar: jangan membanjiri log
                    log(f'[PRESENCE] galat permintaan dari {client_address[0]}: {exc!r}')

        try:
            self.server = Quiet((self.host, self.port), H)
        except OSError as exc:
            self.log(f'[PRESENCE] tidak bisa membuka {self.host}:{self.port}: {exc}')
            return False
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.log(f'[PRESENCE] penerima aktif di {self.host}:{self.port}')
        return True

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None


class Behavior:
    """Keputusan murni (tanpa efek samping): diberi tampilan kehadiran + konteks robot, mengembalikan aksi.

    ctx: nav_busy, nav_return, nav_navigating, nav_status, nav_hold, nav_id, speaking, job_active, touch_age, ui_screen, ui_age.
    Aksi: greet, follow (pengingat), hold (robot berhenti), remind (pengingat saat berhenti), resume, abandon, go_idle.
    """

    def __init__(self):
        self.greeted_lock = None
        self.session = None                  # sesi layanan kamera; lock_id mulai lagi dari 0 setelah layanan restart
        self.last_greet = -1e9
        self.wake_at = None                  # waktu sapaan terakhir (untuk 'pengunjung tidak jadi memakai')
        self.speech_end, self._prev_speaking = 0.0, False   # kapan ucapan robot terakhir selesai (timer idle dihitung sesudahnya)
        self.disengaged_since = None         # sejak kapan orang yang disapa tidak lagi di dekat robot
        self.pending_lock, self.pending_since = None, 0.0
        self.nav_id, self.trip_since = None, 0.0
        self.trip_lock, self.moving_since = None, None
        self.lost_since = None
        self.hints, self.last_hint = 0, -1e9
        self.hold_since, self.resume_since, self.reminded, self.last_hold_try, self.last_act = None, None, False, -1e9, -1e9
        self.absent_since = None

    @staticmethod
    def cfg():
        return {
            'greet_max_m': _env_f('PRESENCE_GREET_MAX_M', 1.2),
            'greet_using_s': _env_f('PRESENCE_GREET_USING_S', 30),   # layar disentuh sekian detik terakhir & bukan di awal = sedang DIPAKAI
            'greet_wait': _env_f('PRESENCE_GREET_WAIT_S', 120),      # robot sibuk / layar belum di awal: tunda sampai siap, jangan dibuang
            'greet_cooldown': _env_f('PRESENCE_GREET_COOLDOWN_S', 30),
            'greet_quiet': _env_f('PRESENCE_GREET_QUIET_S', 2),
            'greet_retry': _env_f('PRESENCE_GREET_RETRY_S', 8),
            'follow_grace': _env_f('PRESENCE_FOLLOW_GRACE_S', 10),
            'follow_lost': _env_f('PRESENCE_FOLLOW_LOST_S', 6),
            'follow_cooldown': _env_f('PRESENCE_FOLLOW_COOLDOWN_S', 25),
            'follow_max': _env_f('PRESENCE_FOLLOW_MAX', 3),
            'idle_after': _env_f('PRESENCE_IDLE_AFTER_S', 45),
            'idle_unused': _env_f('PRESENCE_IDLE_UNUSED_S', 3),     # disapa, tak disentuh, orang yang disapa PERGI -> kembali ke awal
            'greet_abort': _env_f('PRESENCE_GREET_ABORT_S', 1.0),   # orang yang disapa pergi sekian dtk -> hentikan ucapan sapaan
            'idle_notouch': _env_f('PRESENCE_IDLE_NOTOUCH_S', 10),  # disapa, orang masih berdiri tapi tak menyentuh layar
            'hold_grace': _env_f('PRESENCE_HOLD_GRACE_S', 4),       # sejak robot benar-benar berjalan: beri waktu mulai mengikuti
            'hold_after': _env_f('PRESENCE_HOLD_AFTER_S', 2),       # pengguna tak terlihat selama ini -> robot berhenti
            'hold_learn': _env_f('PRESENCE_HOLD_LEARN_S', 20),      # pengikut dikenali selama sekian detik pertama perjalanan
            'hold_remind': _env_f('PRESENCE_HOLD_REMIND_S', 15),
            'hold_max': _env_f('PRESENCE_HOLD_MAX_S', 45),          # menunggu paling lama, lalu menyerah & pulang
            'resume_stable': _env_f('PRESENCE_RESUME_STABLE_S', 1.5),
            'resume_max_m': _env_f('PRESENCE_RESUME_MAX_M', 3.5),
            'resume_face_min': _env_f('PRESENCE_RESUME_FACE_MIN', 0.48),   # wajah terlihat: skor kecocokan minimal untuk melanjutkan
        }

    def decide(self, v, ctx, now, flags):
        """flags: greet/follow/idle/hold (bool)."""
        c = self.cfg()
        out = {'greet': False, 'follow': False, 'go_idle': False, 'hold': False, 'remind': False,
               'resume': False, 'abandon': False, 'abort_greet': False}
        ok = v['available']

        # --- layanan kamera restart: nomor kunjungan mulai ulang, jadi ingatan 'sudah disapa' harus dilupakan ---
        if v.get('session') != self.session:
            self.session = v.get('session')
            self.greeted_lock, self.pending_lock = None, None

        # --- perjalanan baru: ingatan per-perjalanan dikosongkan ---
        if ctx['nav_id'] != self.nav_id:
            self.nav_id, self.trip_since = ctx['nav_id'], now
            self.trip_lock, self.moving_since, self.lost_since = None, None, None
            self.hints, self.hold_since, self.resume_since, self.reminded = 0, None, None, False
        if ctx['nav_navigating']:
            self.moving_since = self.moving_since if self.moving_since is not None else now
        else:
            self.moving_since = None
        # pengikut perjalanan = orang yang terkunci selagi robot bersiap/berangkat (menekan tujuan di layar), termasuk
        # 20 dtk pertama sesudah robot berjalan (kunci bisa sempat putus-pulih; tick bisa melewatkan fase 'preparing')
        learning = ctx['nav_status'] in ('preparing', 'starting') or (
            ctx['nav_navigating'] and self.moving_since is not None and now - self.moving_since < c['hold_learn'])
        if learning and ok and v['state'] == 'LOCKED' and v['lock_id'] > 0 and not ctx['nav_return']:
            self.trip_lock = v['lock_id']

        # --- sapaan: orang dekat + menatap + wajah terbaca (engaged), sekali per kunjungan. TIDAK bergantung pada kunci:
        # kunci baru dibuat saat robot dipakai, sedangkan sapaan harus terjadi saat orang mendekat ---
        if flags['greet'] and ok and v['engaged'] and v['visit_id'] > 0 and v['visit_id'] != self.greeted_lock:
            if self.pending_lock != v['visit_id']:
                self.pending_lock, self.pending_since = v['visit_id'], now
            near = v['engaged_distance'] is None or v['engaged_distance'] <= c['greet_max_m']
            ui_idle = ctx['ui_screen'] == 'idle' or ctx['ui_age'] > 5 or not ctx['ui_screen']
            # DIBUANG hanya bila pengunjung sedang MEMAKAI layar (layar bukan di awal DAN baru disentuh).
            using = (not ui_idle) and ctx['touch_age'] < c['greet_using_s']
            # DITUNDA (bukan dibuang) bila robot sedang sibuk (mengantar/pulang) atau layar belum kembali ke awal: orang yang masih
            # berdiri di situ akan disapa begitu robot siap. Membuangnya membuat robot diam saja setelah tiba di lobi.
            wait_long = ctx['nav_busy'] or not ui_idle
            blocked_soft = ctx['speaking'] or ctx['job_active'] or ctx['touch_age'] < c['greet_quiet'] \
                or now - self.last_greet < c['greet_cooldown']
            waited = now - self.pending_since
            if using or (wait_long and waited > c['greet_wait']) \
                    or (not wait_long and (blocked_soft or not near) and waited > c['greet_retry']):
                self.greeted_lock = v['visit_id']                 # lewati kunjungan ini; tidak dicoba lagi
            elif near and not wait_long and not blocked_soft:
                self.greeted_lock = v['visit_id']
                self.last_greet = now
                self.wake_at = now
                out['greet'] = True

        # --- pengguna tertinggal saat mengantar: robot BERHENTI menunggu, lanjut bila kembali, menyerah bila lama ---
        hold_mode = flags['hold'] and self.trip_lock is not None and not ctx['nav_return']
        if hold_mode and ctx['nav_hold']:
            self.hold_since = self.hold_since if self.hold_since is not None else now
            # melanjutkan perjalanan hanya oleh orang yang WAJAHNYA cocok dengan pengguna (bukan sekadar kemiripan tubuh)
            near_back = ok and v['state'] == 'LOCKED' and v['verified'] and (
                v['target_distance'] is None or v['target_distance'] <= c['resume_max_m']) and (
                v['face_score'] is None or v['face_score'] >= c['resume_face_min'])
            if near_back:
                self.resume_since = self.resume_since if self.resume_since is not None else now
            else:
                self.resume_since = None
            if now - self.last_act >= 2.0:                       # beri waktu aksi sebelumnya selesai (hindari beruntun)
                if near_back and now - self.resume_since >= c['resume_stable']:
                    out['resume'] = True
                    self.last_act = now
                elif now - self.hold_since >= c['hold_max']:
                    out['abandon'] = True
                    self.last_act = now
                elif not self.reminded and now - self.hold_since >= c['hold_remind'] and not ctx['speaking']:
                    self.reminded = True
                    out['remind'] = True
        elif hold_mode and ctx['nav_navigating'] and ok and v['camera_ok']:
            self.hold_since, self.resume_since, self.reminded = None, None, False
            # pengikut dianggap ADA hanya bila terkunci DAN identitasnya terverifikasi. LOCKED saja tidak cukup: orang lain
            # (mis. teman) bisa mewarisi track/kunci, dan robot tidak boleh terus berjalan untuk orang yang salah.
            if v['state'] == 'LOCKED' and v['verified']:
                self.lost_since = None
            else:
                self.lost_since = self.lost_since if self.lost_since is not None else now
                if now - self.lost_since >= c['hold_after'] and now - self.moving_since >= c['hold_grace'] \
                        and now - self.last_hold_try >= 3.0:
                    self.last_hold_try = now
                    out['hold'] = True
        elif not hold_mode:
            # tanpa mode berhenti: hanya pengingat lisan
            following = flags['follow'] and ctx['nav_navigating'] and not ctx['nav_return']
            if following and ok and v['camera_ok'] and now - self.trip_since >= c['follow_grace']:
                if v['state'] == 'LOCKED':
                    self.lost_since = None
                else:
                    self.lost_since = self.lost_since if self.lost_since is not None else now
                    if now - self.lost_since >= c['follow_lost'] and self.hints < c['follow_max'] \
                            and now - self.last_hint >= c['follow_cooldown'] and not ctx['speaking']:
                        self.hints += 1
                        self.last_hint = now
                        out['follow'] = True
            else:
                self.lost_since = None
        else:
            self.lost_since = None                                # kamera/presence tidak tersedia: jangan berhenti karena itu

        # --- kembali ke layar awal (idle) ---
        # Pengunjung disapa (layar bangun) tetapi TIDAK menyentuh layar sejak itu:
        #   (a) orang yang DISAPA sudah tidak di dekat robot selama idle_unused (3 dtk) -> kembali ke awal. Dihitung dari
        #       "orang yang disapa pergi" (flag engaged), BUKAN dari "bingkai kosong": orang lain yang lewat tidak menunda.
        #   (b) orang masih berdiri tetapi tidak menyentuh selama idle_notouch (10 dtk) -> kembali ke awal.
        # Bila orang yang disapa pergi saat robot masih menyapa, ucapan sapaan DIHENTIKAN (greet_abort) agar tidak bicara
        # ke orang yang sudah pergi dan layar bisa kembali segera. Pengunjung yang sudah memakai layar: 45 dtk (idle_after).
        if self._prev_speaking and not ctx['speaking']:
            self.speech_end = now
        self._prev_speaking = ctx['speaking']
        absent = ok and v['people'] == 0
        if flags['idle'] and absent:
            self.absent_since = self.absent_since if self.absent_since is not None else now
        else:
            self.absent_since = None
        unused = self.wake_at is not None and ctx['touch_age'] > now - self.wake_at      # tak disentuh sejak sapaan
        if ok and self.wake_at is not None:
            if v['engaged']:
                self.disengaged_since = None
            elif self.disengaged_since is None:
                self.disengaged_since = now
        else:
            self.disengaged_since = None
        if (flags['idle'] and ok and unused and ctx['speaking'] and ctx.get('speaking_kind') == 'welcome'
                and self.disengaged_since is not None and now - self.disengaged_since >= c['greet_abort']):
            out['abort_greet'] = True
        if flags['idle'] and ok and not ctx['nav_busy'] and not ctx['speaking'] and not ctx['job_active']:
            if unused:
                ref = max(self.wake_at, self.speech_end)                                      # hitung sesudah ucapan selesai
                left = (self.disengaged_since is not None
                        and now - max(self.disengaged_since, self.speech_end) >= c['idle_unused'])
                nobody = (self.absent_since is not None
                          and now - max(self.absent_since, self.speech_end) >= c['idle_unused'])
                out['go_idle'] = left or nobody or now - ref >= c['idle_notouch']
            elif self.absent_since is not None:
                out['go_idle'] = (now - self.absent_since >= c['idle_after'] and ctx['touch_age'] >= c['idle_after'])
        if out['go_idle']:
            self.wake_at = None
            self.disengaged_since = None
        return out
