"""Tes Publisher dengan server tiruan: python tests_publisher.py"""
import hashlib, hmac, json, os, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer

from guide.publisher import Publisher

SECRET = "uji-rahasia"
f = tempfile.NamedTemporaryFile("w", delete=False); f.write(SECRET); f.close()
got = []
reply = {"body": b"{}"}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        ok = hmac.compare_digest(hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest(), self.headers.get("X-Presence-Sig", ""))
        got.append((ok, json.loads(body)))
        b = reply["body"]; self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)


srv = HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()


def check(name, cond):
    print(("OK   " if cond else "GAGAL"), name)
    if not cond:
        raise SystemExit(1)


pub = Publisher(f"http://127.0.0.1:{srv.server_address[1]}/presence", f.name, hz=20, source="uji")
time.sleep(0.6)
check("tidak mengirim paket kosong sebelum ada keadaan", len(got) == 0)
pub.set_state({"state": "IDLE", "healthy": True})
time.sleep(0.5)
check("mengirim berkala setelah ada keadaan", len(got) >= 5)
check("semua paket bertanda tangan benar", all(ok for ok, _ in got))
seqs = [b["seq"] for _, b in got]
check("seq naik monoton", seqs == sorted(set(seqs)))
check("sesi konstan", len({b["session"] for _, b in got}) == 1)
pub.push_event({"event": "person_engaged"})
time.sleep(0.4)
check("event terkirim", any(b["events"] for _, b in got))
check("robot lama (balasan tanpa busy): status dipakai = None", pub.busy_now() is None)
reply["body"] = b'{"ok":true,"busy":true}'
time.sleep(0.4)
check("robot melaporkan dipakai: busy_now = True", pub.busy_now() is True)
reply["body"] = b'{"ok":true,"busy":false}'
time.sleep(0.4)
check("robot melaporkan tidak dipakai: busy_now = False", pub.busy_now() is False)
reply["body"] = b"bukan json"
time.sleep(0.4)
check("balasan rusak tidak membuat crash; nilai lama bertahan sebentar", pub.th.is_alive())
n = len(got)
srv.shutdown(); srv.server_close()
time.sleep(1.5)
check("server mati: pengirim tidak crash & mencatat gagal", pub.sent_fail >= 1 and pub.th.is_alive())
time.sleep(3.2)
check("robot tak terjangkau >3 dtk: status dipakai basi = None (kunci tidak dilepas)", pub.busy_now() is None)
pub.close()
check("close menghentikan thread", not pub.th.is_alive())
print("semua tes publisher lolos")
