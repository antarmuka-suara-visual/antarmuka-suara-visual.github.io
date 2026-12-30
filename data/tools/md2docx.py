#!/usr/bin/env python3
"""Markdown sederhana -> Word. Pakai: PYTHONPATH=~/pylibs_docx python3 tools/md2docx.py berkas.md"""
import os, re, sys
from docx import Document
from docx.shared import Cm, Pt
os.chdir(os.path.dirname(os.path.abspath(sys.argv[1]))); sys.argv[1] = os.path.basename(sys.argv[1])
d = Document(); d.styles['Normal'].font.size = Pt(10.5)
for s in d.sections: s.left_margin = s.right_margin = Cm(2)
L = open(sys.argv[1], encoding='utf-8').read().split('\n'); i = 0; buf = []
teks = lambda p, t: [setattr(p.add_run(b.strip('*') if b.startswith('**') else b), 'bold', b.startswith('**')) for b in re.split(r'(\*\*.+?\*\*)', t.replace('`', ''))]
def tuang():
    if buf: teks(d.add_paragraph(), ' '.join(buf)); buf.clear()
if L[0] == '---':
    j = L.index('---', 1)
    for l in L[1:j]:
        k, v = l.split(':', 1); v = v.strip().strip('"'); d.add_heading(v, 0) if k == 'title' else d.add_paragraph(v)
    i = j + 1
while i < len(L):
    l = L[i]
    if l.startswith('# '): tuang(); d.add_heading(l[2:], 1)
    elif l.startswith('|'):
        tuang(); rows = []
        while i < len(L) and L[i].startswith('|'):
            c = [x.strip() for x in L[i].strip('|').split('|')]
            if not set(''.join(c)) <= set('-: '): rows.append(c)
            i += 1
        t = d.add_table(len(rows), len(rows[0])); t.style = 'Light Grid Accent 1'
        for r, row in enumerate(rows):
            for k, v in enumerate(row): teks(t.cell(r, k).paragraphs[0], v)
        continue
    elif l.startswith('- '): tuang(); teks(d.add_paragraph(style='List Bullet'), l[2:])
    elif re.match(r'\d+\. ', l): tuang(); teks(d.add_paragraph(style='List Number'), l.split(' ', 1)[1])
    elif not l.strip(): tuang()
    else: buf.append(l)
    i += 1
tuang(); out = os.path.splitext(sys.argv[1])[0] + '.docx'; d.save(out); print(out)
