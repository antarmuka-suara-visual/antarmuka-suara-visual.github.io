"""Buat rahasia bersama bila belum ada: python tools/secret.py  (lalu salin berkas yang sama ke mesin lain, izin 600)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from guide.secret import create_secret, secret_path  # noqa: E402

p = secret_path()
if os.path.exists(p):
    print("sudah ada:", p)
else:
    create_secret()
    print("dibuat:", p)
