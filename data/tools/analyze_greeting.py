#!/usr/bin/env python3
"""Olah uji sapaan -> data/hasil/tabel_sapaan.csv. Pakai: python3 tools/analyze_greeting.py"""
import csv, statistics as st
from pathlib import Path
D = Path(__file__).resolve().parent.parent
r = list(csv.DictReader(open(D / 'data/mentah/sapaan/hasil_sapaan.csv')))
assert len(r) == 18 and len({x['no'] for x in r}) == 18
out = []
for j in ('0.5', '1.0', '1.5', 'semua'):
    s = [x for x in r if j == 'semua' or x['jarak_m'] == j]
    m = [x for x in s if x['arah_pandang'] == 'menatap']; t = [x for x in s if x['arah_pandang'] != 'menatap']
    lat = [float(x['jeda_sampai_sapa_s']) for x in m if x['jeda_sampai_sapa_s']]
    out.append(dict(jarak_m=j, menatap_disapa=f"{sum(x['disapa_1_ya_0_tidak'] == '1' for x in m)}/{len(m)}", tidak_menatap_salah_disapa=f"{sum(x['disapa_1_ya_0_tidak'] == '1' for x in t)}/{len(t)}",
                    sesuai_harapan=f"{sum((x['disapa_1_ya_0_tidak'] == '1') == (x['arah_pandang'] == 'menatap') for x in s)}/{len(s)}", orang_terdeteksi=f"{sum(x['orang_terdeteksi'] == '1' for x in s)}/{len(s)}",
                    jeda_median_s=round(st.median(lat), 1) if lat else '', jeda_min_s=min(lat) if lat else '', jeda_maks_s=max(lat) if lat else ''))
with open(D / 'data/hasil/tabel_sapaan.csv', 'w', newline='') as f:
    w = csv.DictWriter(f, list(out[0])); w.writeheader(); w.writerows(out)
print(open(D / 'data/hasil/tabel_sapaan.csv').read())
