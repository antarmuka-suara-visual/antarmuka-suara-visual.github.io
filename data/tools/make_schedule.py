#!/usr/bin/env python3
"""Formulir uji (1 penutur: Rio), seimbang. Pakai: python3 tools/make_schedule.py -> formulir/*.csv (seed tetap)."""
import csv, random
from collections import Counter
from pathlib import Path
F = Path(__file__).resolve().parent.parent / 'formulir'
JARAK = [0.5, 1.0, 1.5]
DERAU = ['tenang', '55 dBA', '65 dBA']
KALIMAT = ['Antarkan saya ke Pak Rian', 'Di mana ruangan Pak Yani?', 'Tolong antar saya ke Bu Fanda', 'Antar saya ke Lobi', 'Ruangan apa saja yang bisa dituju?']
URUT = {'tenang': [0.5, 1.0, 1.5], '55 dBA': [1.5, 0.5, 1.0], '65 dBA': [1.0, 1.5, 0.5]}
rnd = random.Random(20261127)
def tulis(nama, kepala, baris):
    with open(F / nama, 'w', newline='') as f:
        w = csv.writer(f); w.writerow(kepala); w.writerows(baris)
suara = []
for d in DERAU:
    for j in URUT[d]:
        for k in rnd.sample(range(5), 5):
            suara.append([len(suara) + 1, d, j, k + 1, KALIMAT[k], '', '', ''])
tulis('1_suara.csv', ['no', 'derau', 'jarak_m', 'id_kalimat', 'kalimat', 'dba_terukur', 'tertangkap_1_ya_0_tidak', 'catatan'], suara)
dengar = [[i + 1, d, j, '', '', ''] for i, (d, j) in enumerate((d, j) for d in DERAU for j in URUT[d])]
tulis('2_dengar_suara_robot.csv', ['no', 'derau', 'jarak_m', 'kata_benar', 'kata_total', 'nilai_kejelasan_1_5'], dengar)
sapa = [(j, g, u) for j in JARAK for g in ('menatap', 'tidak menatap') for u in (1, 2, 3)]; rnd.shuffle(sapa)
None and tulis('3_sapaan_kamera.csv', ['no', 'jarak_m', 'arah_pandang', 'ulangan', 'disapa_1_ya_0_tidak', 'jeda_sampai_sapa_s', 'catatan'], [[i + 1, *s, '', '', ''] for i, s in enumerate(sapa)])
ikut = [(s, u) for u in (1, 2, 3) for s in rnd.sample(['mengikuti terus', 'pergi lalu kembali', 'pergi tidak kembali'], 3)]
None and tulis('4_pengguna_hilang.csv', ['no', 'skenario', 'ulangan', 'robot_berhenti_1_ya_0_tidak', 'jeda_berhenti_s', 'keputusan_sesuai_1_ya_0_tidak', 'catatan'], [[i + 1, *s, '', '', '', ''] for i, s in enumerate(ikut)])
c = Counter((r[1], r[2]) for r in suara)
print('suara', len(suara), '| per kombinasi', set(c.values()), f'({len(c)})', '| per kalimat', set(Counter(r[3] for r in suara).values()), '| kata', sum(len(r[4].split()) for r in suara))
print('dengar', len(dengar), '| sapaan', len(sapa), '| pengguna hilang', len(ikut))
