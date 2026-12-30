"""Pengirim keadaan/event ke backend robot lewat HTTP POST bertanda tangan HMAC.

Berjalan di thread sendiri: persepsi tidak pernah menunggu jaringan. Keadaan terbaru dikirim berkala (heartbeat);
event dikirim segera dan diulang bila gagal (dibatasi). Backend bereaksi pada KEADAAN (bukan event satu kali),
jadi paket yang hilang tidak membuat sapaan terlewat."""
import http.client
import json
import threading
import time
import uuid
from collections import deque
from urllib.parse import urlsplit

from .secret import load_secret, sign


class Publisher:
    def __init__(self, url, secret_file=None, hz=5.0, timeout=1.5, source="laptop", on_log=print):
        self.url = urlsplit(url)
        self.secret = load_secret(secret_file)
        self.interval = 1.0 / max(hz, 0.5)
        self.timeout = timeout
        self.source = source
        self.log = on_log
        self.session = uuid.uuid4().hex
        self.seq = 0
        self.events = deque(maxlen=100)
        self.state = {}
        self.cv = threading.Condition()
        self.running = True
        self.sent_ok, self.sent_fail, self.fail_streak = 0, 0, 0
        self._busy, self._busy_ts = None, 0.0     # balasan robot: sedang dipakai pengunjung?
        self.last_ok = 0.0
        self.th = threading.Thread(target=self._loop, daemon=True)
        self.th.start()

    @property
    def connected(self):
        return time.time() - self.last_ok < 3.0

    def busy_now(self):
        """True/False = robot (baru saja) melaporkan dipakai/tidak. None = tidak diketahui (basi, putus, atau robot lama)."""
        return self._busy if time.time() - self._busy_ts < 3.0 else None

    def set_state(self, state: dict):
        with self.cv:
            self.state = state

    def push_event(self, e: dict):
        with self.cv:
            self.events.append(e)
            self.cv.notify_all()                    # kirim segera

    def _post(self, conn, body: bytes):
        conn.request("POST", self.url.path or "/presence", body=body, headers={
            "Content-Type": "application/json", "X-Presence-Sig": sign(self.secret, body)})
        r = conn.getresponse()
        data = r.read()
        if r.status != 200:
            raise RuntimeError(f"HTTP {r.status}")
        try:
            d = json.loads(data)
            if isinstance(d, dict) and isinstance(d.get("busy"), bool):
                self._busy, self._busy_ts = d["busy"], time.time()
        except ValueError:
            pass

    def _loop(self):
        conn = None
        last_warn = 0.0
        while self.running:
            with self.cv:
                self.cv.wait(self.interval)
                if not self.running:
                    break
                if not self.state:
                    continue                        # belum ada keadaan pertama: jangan kirim paket kosong
                evs = list(self.events)
                self.seq += 1
                payload = {"v": 1, "session": self.session, "seq": self.seq, "source": self.source,
                           "ts": time.time(), "state": self.state, "events": evs}
            body = json.dumps(payload, default=str, separators=(",", ":")).encode()
            try:
                if conn is None:
                    conn = http.client.HTTPConnection(self.url.hostname, self.url.port or 80, timeout=self.timeout)
                self._post(conn, body)
                with self.cv:
                    for _ in evs:
                        if self.events:
                            self.events.popleft()    # hanya yang terkirim; event baru yang masuk saat kirim tetap
                self.sent_ok += 1
                self.fail_streak = 0
                self.last_ok = time.time()
            except Exception as exc:
                self.sent_fail += 1
                self.fail_streak += 1
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass
                    conn = None
                if time.time() - last_warn > 15:     # jangan membanjiri log bila robot mati
                    self.log(f"[publisher] gagal mengirim ke robot ({exc}); sudah {self.fail_streak}x berturut-turut")
                    last_warn = time.time()
                time.sleep(min(0.2 * self.fail_streak, 2.0))

    def close(self):
        self.running = False
        with self.cv:
            self.cv.notify_all()
        self.th.join(timeout=2.0)
