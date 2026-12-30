#!/usr/bin/env python3
"""Olah hasil uji suara -> data/hasil/*.csv. Pakai: python3 tools/analyze.py"""
import csv, math, statistics as st
from pathlib import Path
D = Path(__file__).resolve().parent.parent; M = D / 'data/mentah/suara'; O = D / 'data/hasil'; O.mkdir(parents=True, exist_ok=True)
HARAP = {'1': ('navigate', 'wp_elektro'), '2': ('ask_location', None), '3': ('navigate', 'wp_komputer'), '4': ('navigate', 'wp_lobi'), '5': ('list_destinations', None)}
rows = sorted(csv.DictReader(open(M / 'hasil_suara.csv')), key=lambda r: int(r['no']))
assert len(rows) == 45 and len({r['no'] for r in rows}) == 45, len(rows)
for r in rows:
    i, w = HARAP[r['id_kalimat']]
    r['benar'] = int(r['maksud'] == i and (w is None or f'({w})' in r['tujuan']))
    r['salah_gerak'] = int(r['maksud'] == 'navigate' and (i != 'navigate' or f'({w})' not in r['tujuan']))
def wilson(k, n, z=1.96):
    p = k / n; d = 1 + z * z / n; c = (p + z * z / (2 * n)) / d; h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return f'{100 * max(0, c - h):.0f}-{100 * min(1, c + h):.0f}'
def ringkas(s):
    n = len(s); t = [r for r in s if r['tertangkap'] == '1']; lat = [float(r['sampai_suara_pertama_s']) for r in s if r['sampai_suara_pertama_s']]
    wer = lambda x: round(100 * sum(int(r['salah_kata']) for r in x) / sum(int(r['jumlah_kata']) for r in x), 1)
    b = sum(r['benar'] for r in s)
    return dict(n=n, tertangkap=len(t), perintah_benar=b, perintah_benar_persen=round(100 * b / n, 1), ik95_persen=wilson(b, n), salah_gerak=sum(r['salah_gerak'] for r in s),
                wer_semua=wer(s), wer_tertangkap=wer(t), respons_median_s=st.median(lat), respons_min_s=min(lat), respons_maks_s=max(lat))
DER = ['tenang', '55 dBA', '65 dBA']; JAR = ['0.5', '1.0', '1.5']; NYATA = {'tenang': '48', '55 dBA': '56', '65 dBA': '67'}
def tulis(nama, baris):
    with open(O / nama, 'w', newline='') as f:
        w = csv.DictWriter(f, list(baris[0])); w.writeheader(); w.writerows(baris)
    print(f'== {nama}'); print(*[','.join(map(str, b.values())) for b in [dict(zip(baris[0], baris[0]))] + baris], sep='\n')
tulis('tabel_derau_x_jarak.csv', [dict(derau_dBA=NYATA[d], jarak_m=j, **ringkas([r for r in rows if r['derau'] == d and r['jarak_m'] == j])) for d in DER for j in JAR])
tulis('tabel_per_derau.csv', [dict(derau_dBA=NYATA[d], **ringkas([r for r in rows if r['derau'] == d])) for d in DER] + [dict(derau_dBA='semua', **ringkas(rows))])
tulis('tabel_per_jarak.csv', [dict(jarak_m=j, **ringkas([r for r in rows if r['jarak_m'] == j])) for j in JAR])
tulis('tabel_per_kalimat.csv', [dict(id=k, kalimat=next(r['kalimat'] for r in rows if r['id_kalimat'] == k), **ringkas([r for r in rows if r['id_kalimat'] == k])) for k in '12345'])
tulis('rincian_45_ucapan.csv', [{k: r[k] for k in ('no', 'derau', 'dba_terukur', 'jarak_m', 'kalimat', 'transkrip', 'tertangkap', 'maksud', 'benar', 'salah_gerak', 'wer_persen', 'sampai_suara_pertama_s', 'tingkat_suara', 'batas_suara', 'audio', 'ulangan_karena')} for r in rows])
print('audio ada:', sum(bool(r['audio']) and (M / 'audio' / r['audio']).exists() for r in rows), 'dari 45')
