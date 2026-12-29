"""Cari alamat robot (Jetson) di jaringan: IP/nama eksplisit, env ROBOT_IP, cache `robot` (~/.cache/robot_ctl_ip),
ubuntu.local, lalu tetangga ARP. Sebuah kandidat diterima bila pengalir video (/health) atau penerima presence menjawab."""
import json
import os
import socket
import subprocess
import time
import urllib.request


def _alive(host, stream_port, presence_port, timeout=1.5):
    try:
        with urllib.request.urlopen(f"http://{host}:{stream_port}/health", timeout=timeout) as r:
            json.load(r)
            return True
    except Exception:
        pass
    try:
        with urllib.request.urlopen(f"http://{host}:{presence_port}/presence/health", timeout=timeout) as r:
            json.load(r)
            return True
    except Exception:
        return False


def candidates():
    out = []
    if os.environ.get("ROBOT_IP"):
        out.append(os.environ["ROBOT_IP"])
    try:
        out.append(open(os.path.expanduser("~/.cache/robot_ctl_ip")).read().strip())
    except OSError:
        pass
    out.append("ubuntu.local")
    try:
        neigh = subprocess.run(["ip", "neigh"], capture_output=True, text=True, timeout=3).stdout
        for line in neigh.splitlines():
            p = line.split()
            if p and p[0].count(".") == 3 and any(s in line for s in ("REACHABLE", "STALE", "DELAY")):
                out.append(p[0])
    except Exception:
        pass
    seen, uniq = set(), []
    for c in out:
        if c and c not in seen:
            seen.add(c)
            uniq.append(c)
    return uniq


def resolve(host="auto", stream_port=8767, presence_port=8766, log=print, retry_s=5.0, forever=True):
    """Return host yang menjawab. host eksplisit dikembalikan apa adanya. Bila tidak ketemu: ulangi tiap retry_s."""
    if host and host != "auto":
        return host
    first = True
    while True:
        for c in candidates():
            try:
                socket.getaddrinfo(c, None)
            except OSError:
                continue
            if _alive(c, stream_port, presence_port):
                try:
                    ip = socket.gethostbyname(c)          # simpan ALAMAT IP, bukan nama: nama mDNS (ubuntu.local) bisa tak terjawab lagi di tengah jalan -> pengiriman sapaan gagal terus
                    if ip.count(".") == 3 and not ip.startswith("127."):
                        c = ip
                except OSError:
                    pass
                try:
                    os.makedirs(os.path.expanduser("~/.cache"), exist_ok=True)
                    if c.count(".") == 3 and c.replace(".", "").isdigit():
                        open(os.path.expanduser("~/.cache/robot_ctl_ip"), "w").write(c)
                except OSError:
                    pass
                return c
        if not forever:
            return None
        if first:
            log("robot belum ditemukan di jaringan; terus mencari...")
            first = False
        time.sleep(retry_s)
