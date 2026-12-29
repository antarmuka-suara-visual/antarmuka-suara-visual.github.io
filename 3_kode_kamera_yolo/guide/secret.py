"""Rahasia bersama (HMAC/token) antara layanan kamera di laptop dan robot. Disimpan di berkas ber-izin 0600."""
import hashlib
import hmac
import os
import secrets


def secret_path(p=None):
    return os.path.expanduser(p or os.environ.get("ROBOT_PRESENCE_SECRET_FILE") or "~/.robot_presence_secret")


def load_secret(path=None, required=True):
    """Kembalikan rahasia (string hex). required=False: kembalikan '' bila belum ada."""
    p = secret_path(path)
    try:
        s = open(p).read().strip()
    except OSError:
        s = ""
    if not s and required:
        raise RuntimeError(f"Rahasia bersama tidak ditemukan di {p} (buat dengan: python tools/secret.py)")
    return s


def create_secret(path=None):
    p = secret_path(path)
    s = secrets.token_hex(32)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(s + "\n")
    return s


def sign(secret, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify(secret, body: bytes, sig: str) -> bool:
    return bool(secret) and hmac.compare_digest(sign(secret, body), sig or "")


def token_ok(secret, given) -> bool:
    return bool(secret) and hmac.compare_digest(secret, given or "")
