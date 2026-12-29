"""Tanda tangan HMAC untuk permintaan Jetson -> layanan suara di laptop (rahasia bersama ~/.robot_presence_secret, sama dengan kamera).
Pesan yang ditandatangani: "<ts>\n<path?query>\n" + badan. Permintaan lebih tua/lebih baru dari MAX_SKEW detik ditolak (anti-ulang)."""
import hashlib
import hmac
import os
import time
from pathlib import Path

MAX_SKEW = 60


def load_secret():
    p = Path(os.path.expanduser(os.environ.get('ROBOT_PRESENCE_SECRET_FILE') or '~/.robot_presence_secret'))
    try:
        return p.read_text().strip()
    except OSError:
        return ''


def _msg(ts, target, body):
    return f'{ts}\n{target}\n'.encode() + (body or b'')


def sign(secret, target, body=b'', ts=None):
    ts = str(int(ts if ts is not None else time.time()))
    return ts, hmac.new(secret.encode(), _msg(ts, target, body), hashlib.sha256).hexdigest()


def verify(secret, target, body, ts, sig, now=None):
    if not secret or not ts or not sig:
        return False
    try:
        skew = abs((now if now is not None else time.time()) - int(ts))
    except ValueError:
        return False
    if skew > MAX_SKEW:
        return False
    good = hmac.new(secret.encode(), _msg(ts, target, body), hashlib.sha256).hexdigest()
    return hmac.compare_digest(good, sig)
