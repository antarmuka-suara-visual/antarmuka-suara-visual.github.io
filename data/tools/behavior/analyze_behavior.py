#!/usr/bin/env python3
"""Olah satu rekaman: video beranotasi, grafik, cuplikan momen, tabel peristiwa.
  ~/kamera_pemandu/.venv/bin/python analyze_behavior.py <folder rekaman>"""
import csv, json, re, subprocess, sys, time
from pathlib import Path
import cv2
D = Path(sys.argv[1]).resolve(); H = D / 'hasil'; (H / 'gambar').mkdir(parents=True, exist_ok=True)
meta = json.loads((D / 'meta.json').read_text()); off = meta['jam_robot_dikurangi_laptop_s']
baca = lambda f: list(csv.DictReader(open(D / f)))
rob, fr, per = baca('robot.csv'), baca('bingkai.csv'), baca('peristiwa.csv')
for x in rob + per:
    x['t'] = float(x['t']) - off                                   # semua ke jam laptop
for x in fr:
    x['t'] = float(x['t'])
t0 = fr[0]['t']
# (pola log, nama singkat Indonesia, penanda grafik)
JENIS = [(r'NAVIGASI (NYATA|SIMULASI): berangkat', 'robot berangkat'), (r'PRESENCE\] LOCKED', 'pengguna dikunci'), (r'PRESENCE\] LOST_SHORT', 'pengguna tidak terlihat'),
         (r'pengguna tertinggal: robot BERHENTI', 'robot berhenti menunggu'), (r'mengingatkan', 'robot mengingatkan'), (r'pengguna kembali: perjalanan dilanjutkan', 'pengguna kembali, lanjut'),
         (r'pengguna tidak kembali', 'menyerah'), (r'TERHALANG ORANG', 'ucapan "permisi"'), (r'UCAPAN TOMBOL \[thanks\]', 'ucapan "terima kasih"'), (r'TERTAHAN', 'recovery (macet)'),
         (r'PULANG KE LOBI|berangkat ke Lobi', 'pulang ke lobi'), (r'result succeeded|UCAPAN TOMBOL \[arrival\]', 'tiba'), (r'menyapa', 'menyapa')]
ev = []
for x in per:
    for pola, nama in JENIS:
        if re.search(pola, x['teks']):
            if not (ev and ev[-1]['nama'] == nama and x['t'] - ev[-1]['t'] < 3):
                ev.append(dict(t=x['t'], nama=nama, teks=x['teks']))
            break
def dekat(seq, t):
    return min(seq, key=lambda x: abs(x['t'] - t)) if seq else None
with open(H / 'tabel_peristiwa.csv', 'w', newline='') as f:
    w = csv.writer(f); w.writerow(['no', 'detik', 'jam', 'peristiwa', 'kecepatan_robot_mps', 'orang_depan_lidar_m', 'jarak_kamera_m', 'log_asli'])
    for i, e in enumerate(ev, 1):
        a, b = dekat(rob, e['t']), dekat(fr, e['t'])
        w.writerow([i, round(e['t'] - t0, 1), time.strftime('%H:%M:%S', time.localtime(e['t'])), e['nama'], a and a['v'], a and a['orang_depan_m'], b and b['jarak_terdekat_m'], e['teks'][:160]])
# video: tempel status asli robot + peristiwa terakhir + jam
cap = cv2.VideoCapture(str(D / 'kamera_mentah.mp4')); wd, hh = int(cap.get(3)), int(cap.get(4))
tmp = H / 'tmp.mp4'; vw = cv2.VideoWriter(str(tmp), cv2.VideoWriter_fourcc(*'mp4v'), 10, (wd, hh + 96)); i = 0; jr = je = 0; terakhir = None; simpan = {e['t']: n for n, e in enumerate(ev, 1)}
while True:
    ok, img = cap.read()
    if not ok:
        break
    t = t0 + i / 10; i += 1
    while jr + 1 < len(rob) and rob[jr + 1]['t'] <= t:
        jr += 1
    while je < len(ev) and ev[je]['t'] <= t:
        terakhir = ev[je]; je += 1
    r = rob[jr] if rob else {}
    sim = any('NAVIGASI SIMULASI' in x['teks'] for x in per)
    jalan = r.get('status_nav') == 'navigating' if sim else abs(float(r.get('v') or 0)) > 0.03
    gerak = 'BERHENTI MENUNGGU' if r.get('ditahan') == '1' else (('JALAN (simulasi)' if sim else 'JALAN') if jalan else 'DIAM')
    img = cv2.copyMakeBorder(img, 0, 96, 0, 0, cv2.BORDER_CONSTANT, value=(0, 0, 0))
    cv2.putText(img, f"ROBOT: {gerak}{' (pulang)' if r.get('pulang') == '1' else ''} | nav: {r.get('status_nav') or '-'} | kamera robot: {r.get('status_kamera') or '-'}", (12, hh + 36), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
    if terakhir and t - terakhir['t'] < 8:
        cv2.putText(img, '> ' + terakhir['nama'].upper(), (12, hh + 78), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 255, 255), 2)
    cv2.putText(img, time.strftime('%H:%M:%S', time.localtime(t)), (wd - 150, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
    vw.write(img)
    for te, n in list(simpan.items()):
        if t >= te + 0.6:
            cv2.imwrite(str(H / 'gambar' / f"{n:02d}_{re.sub(r'[^a-z]+', '_', ev[n - 1]['nama'].lower()).strip('_')}.png"), img); del simpan[te]
vw.release(); cap.release()
subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', str(tmp), '-c:v', 'libx264', '-crf', '22', '-pix_fmt', 'yuv420p', str(H / 'video_kamera_status.mp4')], check=True); tmp.unlink()
# grafik: hanya momen penting, label jelas
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
SIM = any('NAVIGASI SIMULASI' in x['teks'] for x in per)
PENTING = {'pengguna dikunci': 'dikunci', 'robot berhenti menunggu': 'berhenti', 'robot mengingatkan': 'mengingatkan', 'pengguna kembali, lanjut': 'lanjut', 'menyerah': 'menyerah', 'ucapan "permisi"': 'permisi', 'ucapan "terima kasih"': 'terima kasih'}
kunci = [(e['t'] - t0, PENTING[e['nama']]) for e in ev if e['nama'] in PENTING]
tt = [x['t'] - t0 for x in rob]; tf = [x['t'] - t0 for x in fr]; num = lambda s, k: [float(x[k]) if x[k] not in ('', None) else float('nan') for x in s]
panel = ['status', 'orang', 'jarak'] + ([] if SIM else ['laju'])
fig, ax = plt.subplots(len(panel), 1, figsize=(10, 1.9 * len(panel) + 0.9), sharex=True, dpi=200, squeeze=False); ax = dict(zip(panel, ax[:, 0]))
st = ['berhenti' if x['ditahan'] == '1' else ('jalan' if x['status_nav'] == 'navigating' else 'diam') for x in rob]
for nama, warna, label in (('jalan', '#4caf72', 'mengantar'), ('berhenti', '#f2b134', 'berhenti menunggu'), ('diam', '#d9d9d9', 'tidak mengantar')):
    ax['status'].fill_between(tt, 0, [int(v == nama) for v in st], step='post', color=warna, label=label, lw=0)
ax['status'].set_yticks([]); ax['status'].set_ylabel('Status robot'); ax['status'].legend(ncol=3, fontsize=8, loc='upper center', bbox_to_anchor=(0.5, 1.55), frameon=False)
ax['orang'].step(tf, num(fr, 'orang'), color='#444', lw=0.9, where='post'); ax['orang'].set_ylabel('Orang di kamera'); ax['orang'].set_yticks(range(0, 5))
ax['orang'].set_ylim(-0.2, max(3.2, max(num(fr, 'orang')) + 0.2))
ax['jarak'].plot(tf, num(fr, 'jarak_terdekat_m'), '.', ms=2, color='#1f66c1', label='kamera (orang terdekat)'); ax['jarak'].set_ylabel('Jarak (m)'); ax['jarak'].set_ylim(0, 4)
if not SIM:
    ax['jarak'].plot(tt, num(rob, 'orang_depan_m'), '.', ms=2, color='#d35400', label='LiDAR (orang di depan)'); ax['laju'].plot(tt, num(rob, 'v'), color='#1f66c1'); ax['laju'].set_ylabel('Laju robot (m/s)')
ax['jarak'].legend(fontsize=7, loc='upper right')
for n, (t, nama) in enumerate(kunci, 1):
    for a in ax.values():
        a.axvline(t, color='#b00', lw=0.6, ls='--', alpha=0.6)
    ax['status'].text(t, 0.5, str(n), ha='center', va='center', fontsize=8, fontweight='bold', bbox=dict(boxstyle='circle,pad=0.2', fc='white', ec='#b00', lw=0.8))
list(ax.values())[-1].set_xlabel('Waktu (detik)'); list(ax.values())[-1].set_xlim(0, max(1, tf[-1]))
ket = [f'{n}. {nama} ({t:.0f} s)' for n, (t, nama) in enumerate(kunci, 1)]
fig.text(0.5, 0.005, '\n'.join('     '.join(ket[i:i + 5]) for i in range(0, len(ket), 5)) + ('\nMode simulasi: robot fisik tidak bergerak.' if SIM else ''), ha='center', fontsize=8)
fig.tight_layout(rect=(0, 0.1, 1, 0.97)); fig.savefig(H / 'grafik.png'); fig.savefig(H / 'grafik.pdf')
print(f'peristiwa {len(ev)} | bingkai video {i} | baris robot {len(rob)} | gambar {len(list((H / "gambar").glob("*.png")))}')
