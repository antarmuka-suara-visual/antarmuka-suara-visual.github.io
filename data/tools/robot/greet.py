#!/usr/bin/env python3
"""Uji sapaan kamera (dijalankan DI Jetson 1). Aba-aba bunyi dari speaker robot:
  1 bip  = masuk ke titik jarak, lalu menatap / tidak menatap sesuai daftar
  2 bip  = keluar dari pandangan kamera
Pakai: python3 greet.py --jarak 0.5 [--coba --maks 1]. Hasil: hasil/hasil_sapaan.csv"""
import argparse, csv, math, os, struct, subprocess, sys, time, wave
from pathlib import Path
import record as r

D = Path(__file__).resolve().parent
JENDELA, JEDA, SIAP = 10.0, 20.0, 15.0          # lama diamati, jeda antar percobaan, waktu bersiap sebelum percobaan pertama
os.environ.setdefault('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')
os.environ.setdefault('PULSE_SINK', 'alsa_output.platform-3510000.hda.hdmi-stereo')   # speaker monitor (sama dengan suara robot); sink bawaan senyap


def bunyi(kali):
    f = Path(f'/tmp/bip{kali}.wav')
    with wave.open(str(f), 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050)
        nada = [int(14000 * math.sin(2 * math.pi * 1200 * i / 22050)) for i in range(int(22050 * 0.25))]
        x = []
        for _ in range(kali):
            x += nada + [0] * int(22050 * 0.18)
        w.writeframes(struct.pack(f'<{len(x)}h', *x))
    subprocess.run(['paplay', str(f)], timeout=10, check=False)


def baca(awal):
    with open(r.log_path(), 'rb') as f:
        f.seek(awal)
        return f.read().decode(errors='replace')


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--jarak', type=float, required=True); ap.add_argument('--maks', type=int, default=99); ap.add_argument('--coba', action='store_true')
    a = ap.parse_args()
    h = r.api('/api/health')
    if h['navigation'].get('mode') != 'sim':
        sys.exit('BERHENTI: aplikasi bukan mode simulasi.')
    p = h.get('presence') or {}
    if not (p.get('available') and p.get('camera_ok')):
        sys.exit(f'BERHENTI: kamera tidak tersedia ({p}).')
    hasil = D / ('coba' if a.coba else 'hasil') / 'hasil_sapaan.csv'
    hasil.parent.mkdir(exist_ok=True)
    form = [x for x in csv.DictReader(open(D / '3_sapaan_kamera.csv')) if float(x['jarak_m']) == a.jarak]
    sudah = {x['no'] for x in csv.DictReader(open(hasil))} if hasil.exists() else set()
    sisa = [x for x in form if x['no'] not in sudah][:a.maks]
    kolom = ['no', 'jarak_m', 'arah_pandang', 'disapa_1_ya_0_tidak', 'jeda_sampai_sapa_s', 'orang_terdeteksi', 'waktu', 'catatan']
    print(f'Sapaan jarak {a.jarak} m: {len(sisa)} percobaan. Mulai dalam {SIAP:.0f} detik.', flush=True)
    time.sleep(SIAP)
    for i, b in enumerate(sisa, 1):
        awal = r.log_path().stat().st_size
        print(f"[{i}/{len(sisa)}] no {b['no']}: {b['arah_pandang'].upper()}", flush=True)
        bunyi(1)
        t0, sapa, ada = time.monotonic(), None, False
        while time.monotonic() - t0 < JENDELA:
            t = baca(awal)
            if sapa is None and 'menatap robot: menyapa' in t:
                sapa = time.monotonic() - t0
            s = (r.api('/api/health').get('presence') or {}).get('state')
            ada = ada or s not in (None, 'IDLE') or sapa is not None
            time.sleep(0.2)
        bunyi(2)
        baris = {**{k: b[k] for k in ('no', 'jarak_m', 'arah_pandang')}, 'disapa_1_ya_0_tidak': int(sapa is not None), 'jeda_sampai_sapa_s': '' if sapa is None else round(sapa, 1),
                 'orang_terdeteksi': int(ada), 'waktu': time.strftime('%F %T'), 'catatan': ''}
        baru = not hasil.exists()
        with open(hasil, 'a', newline='') as f:
            w = csv.DictWriter(f, kolom); baru and w.writeheader(); w.writerow(baris)
        print(f"   HASIL no {b['no']} ({b['arah_pandang']}): {'DISAPA, ' + str(baris['jeda_sampai_sapa_s']) + ' dtk setelah bip' if sapa is not None else 'tidak disapa'} | orang terdeteksi: {'ya' if ada else 'tidak'}", flush=True)
        if i < len(sisa):
            time.sleep(JEDA)
    print('BLOK SELESAI', flush=True)


if __name__ == '__main__':
    main()
