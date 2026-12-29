#!/usr/bin/python3
"""Kelola peta Nav2 dan titik dosen robot pemandu (dijalankan di Jetson lewat perintah `robot` di laptop).

  peta_ctl.py daftar-peta                         peta yang tersedia + peta aktif
  peta_ctl.py titik-lihat                         titik aktif + validasi terhadap peta
  peta_ctl.py titik-impor FILE.yaml               impor peta_titik_dosen*.yaml dari LTC Mapping GUI (nama dicocokkan ke 10 dosen)
  peta_ctl.py titik-set "Pak Sus" X Y [YAW]       isi/ubah satu titik dosen   | titik-set Lobi X Y [YAW] | titik-set wp_komputer X Y
  peta_ctl.py titik-hapus "Pak Sus"
  peta_ctl.py impor-peta SUMBER [NAMA_BARU]       salin peta hasil pemetaan (~/DBL-GNG/pemetaan_dbl_gng/SUMBER.yaml atau path .yaml) ke Nav2 (+ objek semantik)
  peta_ctl.py aktifkan-peta NAMA                  siapkan titik untuk peta NAMA (simpan titik peta lama, muat milik NAMA)
Setiap peta punya berkas titik sendiri: config/titik/<peta>.json. config/waypoints_real.json = titik peta AKTIF.
Tidak menggerakkan robot.
"""
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / 'src'))
from dosen_registry import DOSEN, normalize  # noqa: E402

MAPS = Path.home() / 'explore_ws/src/guide_robot_nav/maps'
ACTIVE = BASE / 'config' / 'waypoints_real.json'
STORE = BASE / 'config' / 'titik'
NICKS = {row[2]: row for row in DOSEN}
ROOMS = ('wp_lobi', 'wp_komputer', 'wp_elektro')
ROOM_NAMES = {'lobby': 'wp_lobi', 'lobi': 'wp_lobi', 'teknik komputer': 'wp_komputer', 'teknik elektro': 'wp_elektro'}
DBL_DIR = Path.home() / 'DBL-GNG' / 'pemetaan_dbl_gng'   # hasil pemetaan LTC/DBL-GNG GUI di robot


def active_map():
    conf = Path.home() / 'robot.conf'
    for tok in conf.read_text().split() if conf.exists() else []:
        if tok.startswith('ROBOT_MAP='):
            return tok.split('=', 1)[1]
    return ''


def read_map(name):
    yaml = MAPS / f'{name}.yaml'
    txt = yaml.read_text()
    res = float(re.search(r'^resolution:\s*([-\d.eE]+)', txt, re.M).group(1))
    ox, oy = (float(v) for v in re.search(r'^origin:\s*\[\s*([-\d.eE]+)\s*,\s*([-\d.eE]+)', txt, re.M).groups())
    img = MAPS / re.search(r'^image:\s*(\S+)', txt, re.M).group(1)
    with open(img, 'rb') as f:
        f.readline()
        line = f.readline()
        while line.startswith(b'#'):
            line = f.readline()
        w, h = map(int, line.split())
        f.readline()
        data = f.read()
    return res, ox, oy, w, h, data


def check_point(name, x, y, mapname):
    """(level, pesan): OK / WARN / FAIL untuk titik terhadap peta."""
    try:
        res, ox, oy, w, h, data = read_map(mapname)
    except Exception as exc:
        return 'WARN', f'peta {mapname} tidak terbaca ({exc})'
    c, r = int((x - ox) / res), h - 1 - int((y - oy) / res)
    if not (0 <= c < w and 0 <= r < h):
        return 'FAIL', f'di luar peta ({ox:.1f}..{ox + w * res:.1f}, {oy:.1f}..{oy + h * res:.1f})'
    v = data[r * w + c]
    if v < 100:
        return 'FAIL', 'tepat di rintangan peta'
    if v <= 250:
        return 'WARN', 'di area tak diketahui peta'
    near = min((math.hypot(c - a, r - b) for b in range(max(r - 12, 0), min(r + 13, h)) for a in range(max(c - 12, 0), min(c + 13, w))
                if data[b * w + a] < 100), default=99) * res
    if near < 0.25:
        return 'WARN', f'terlalu dekat rintangan ({near:.2f} m); robot akan berhenti di titik lapang terdekat'
    return 'OK', f'bebas, {near:.2f} m dari rintangan' if near < 3 else 'bebas'


def load_active():
    if ACTIVE.exists():
        return json.loads(ACTIVE.read_text())
    return {'frame': 'map', 'peta': active_map(), 'waypoints': {}, 'dosen': {}}


def save_active(d):
    STORE.mkdir(parents=True, exist_ok=True)
    if ACTIVE.exists():
        shutil.copy(ACTIVE, ACTIVE.with_name(ACTIVE.name + time.strftime('.bak_%Y%m%d_%H%M%S')))
    tmp = ACTIVE.with_suffix('.tmp')
    tmp.write_text(json.dumps(d, indent=2, ensure_ascii=False) + '\n')
    tmp.replace(ACTIVE)
    if d.get('peta'):
        (STORE / f"{d['peta']}.json").write_text(json.dumps(d, indent=2, ensure_ascii=False) + '\n')


def template(peta):
    return {'_catatan': f"Titik untuk peta {peta}. Isi dengan `robot titik-impor` atau `robot titik-set`. Kosong (null) = belum siap; robot tidak bergerak ke sana.",
            'frame': 'map', 'peta': peta,
            'waypoints': {'wp_lobi': {'x': 0.0, 'y': 0.0, 'yaw': 0.0, 'ruang': 'Lobi (titik awal)'},
                          'wp_komputer': {'x': None, 'y': None, 'yaw': None, 'ruang': 'Ruang Teknik Komputer'},
                          'wp_elektro': {'x': None, 'y': None, 'yaw': None, 'ruang': 'Ruang Teknik Elektro'}},
            'dosen': {}}


def match_dosen(label):
    """Nama dari GUI (mis. 'pang pangestu', 'pak yani') -> panggilan resmi ('Pak Pang') atau None bila tidak pasti."""
    t = ' ' + normalize(label.replace('_', ' ')) + ' '
    hits = []
    for key, name, nick, aliases in DOSEN:
        for cand in [nick, name, *aliases]:
            n = normalize(cand)
            if n and (' ' + n + ' ') in t:
                hits.append(nick)
                break
    hits = sorted(set(hits))
    return hits[0] if len(hits) == 1 else None


def cmd_daftar():
    act = active_map()
    for y in sorted(MAPS.glob('*.yaml')):
        n = y.stem
        titik = STORE / f'{n}.json'
        info = ''
        if titik.exists():
            d = json.loads(titik.read_text())
            info = f"titik: {', '.join(d.get('dosen', {})) or 'belum ada dosen'}"
        print(f"{'*' if n == act else ' '} {n:28s} {info}")
    print('(* = peta Nav2 aktif)')


def cmd_lihat():
    d = load_active()
    peta = d.get('peta')
    act = active_map()
    print(f"peta titik: {peta} | peta Nav2 aktif: {act}" + ('' if peta == act else '   <-- TIDAK SAMA: robot akan menolak berangkat'))
    rows = [(n, d['waypoints'].get(n, {})) for n in ROOMS] + [(n, d.get('dosen', {}).get(n, {})) for n in NICKS]
    for n, w in rows:
        ok = all(isinstance(w.get(k), (int, float)) for k in ('x', 'y', 'yaw'))
        if not ok:
            print(f'  {n:12s} BELUM DIISI')
            continue
        lvl, msg = check_point(n, w['x'], w['y'], peta)
        print(f"  {n:12s} x={w['x']:7.2f} y={w['y']:7.2f} yaw={w['yaw']:5.2f}  [{lvl}] {msg}")


def cmd_impor(path):
    txt = Path(path).read_text()
    pts = re.findall(r'^\s{2}(\w+):\s*\n\s*nama:\s*"([^"]*)"\s*\n\s*meja:\s*\{x:\s*([-\d.]+),\s*y:\s*([-\d.]+),\s*yaw:\s*([-\d.]+)\}', txt, re.M)
    if not pts:
        sys.exit('GAGAL: tidak ada titik di berkas itu (format peta_titik_dosen.yaml dari LTC Mapping GUI).')
    d = load_active()
    peta = d.get('peta') or active_map()
    d['peta'] = peta
    d['dosen'] = {}
    skipped = []
    for key, nama, x, y, yaw in pts:
        room = ROOM_NAMES.get(normalize(nama.replace('_', ' '))) or ROOM_NAMES.get(normalize(key.replace('_', ' ')))
        if room:  # Lobi, Teknik Komputer, Teknik Elektro: titik ruang/jurusan (dipakai bila dosen belum punya titik sendiri)
            lvl, msg = check_point(room, float(x), float(y), peta)
            if lvl == 'FAIL':
                print(f'DILEWATI {room}: {msg}')
                skipped.append(nama)
                continue
            w = d.setdefault('waypoints', {}).setdefault(room, {})
            w.update({'x': float(x), 'y': float(y), 'yaw': float(yaw)})
            if room == 'wp_lobi':
                w['ruang'] = 'Lobi (titik pulang robot)'
            print(f'{room:10s} <- "{nama}"  ({float(x):.2f}, {float(y):.2f}, yaw {float(yaw):.2f})  [{lvl}] {msg}')
            continue
        nick = match_dosen(nama) or match_dosen(key)
        if not nick:
            skipped.append(nama)
            continue
        lvl, msg = check_point(nick, float(x), float(y), peta)
        if lvl == 'FAIL':
            print(f'DILEWATI {nick}: {msg}')
            skipped.append(nama)
            continue
        d['dosen'][nick] = {'x': float(x), 'y': float(y), 'yaw': float(yaw)}
        print(f'{nick:10s} <- "{nama}"  ({float(x):.2f}, {float(y):.2f})  [{lvl}] {msg}')
    save_active(d)
    if skipped:
        print('TIDAK DIIMPOR (nama tidak cocok dengan 10 dosen / titik tidak sah):', ', '.join(skipped))
    print(f'Tersimpan untuk peta {peta}. Aplikasi membaca ulang berkas saat ada tujuan baru; restart aplikasi bila suara "titik belum ada" masih lama.')


def cmd_set(name, x, y, yaw):
    d = load_active()
    peta = d.get('peta') or active_map()
    d['peta'] = peta
    lvl, msg = check_point(name, x, y, peta)
    if lvl == 'FAIL':
        sys.exit(f'DITOLAK: {msg}')
    entry = {'x': x, 'y': y, 'yaw': yaw}
    if name in NICKS:
        d.setdefault('dosen', {})[name] = entry
    elif name in ROOMS or name.lower() == 'lobi':
        key = 'wp_lobi' if name.lower() == 'lobi' else name
        d.setdefault('waypoints', {}).setdefault(key, {}).update(entry)
    else:
        sys.exit('Nama tidak dikenal. Dosen: ' + ', '.join(NICKS) + ' | ruang: Lobi, wp_komputer, wp_elektro')
    save_active(d)
    print(f'Tersimpan {name}: ({x:.2f}, {y:.2f}, {yaw:.2f}) untuk peta {peta}  [{lvl}] {msg}')


def cmd_hapus(name):
    d = load_active()
    if name in d.get('dosen', {}):
        del d['dosen'][name]
    else:
        sys.exit(f'{name} belum punya titik.')
    save_active(d)
    print(f'{name} dihapus dari titik peta {d.get("peta")}.')


def cmd_impor_peta(sumber, baru=None):
    """Salin peta hasil pemetaan (yaml+pgm, bisa berupa nama di ~/DBL-GNG/pemetaan_dbl_gng atau path .yaml) ke folder peta Nav2.
    Nama peta = nama gambar (aturan Nav2 di sini); bila nama sudah ada dengan isi BEDA, ditolak (tidak menimpa). <nama>_objek.json -> peta semantik layar."""
    src = Path(sumber).expanduser()
    if not src.suffix:
        src = DBL_DIR / f'{sumber}.yaml'
    if not src.exists():
        sys.exit(f'Peta sumber tidak ditemukan: {src}')
    txt = src.read_text()
    img = src.parent / re.search(r'^image:\s*(\S+)', txt, re.M).group(1)
    if not img.exists():
        sys.exit(f'Gambar peta tidak ada: {img}')
    nama = baru or src.stem
    if not re.fullmatch(r'[\w.-]+', nama):
        sys.exit(f'Nama peta tidak valid: {nama}')
    dy, dp = MAPS / f'{nama}.yaml', MAPS / f'{nama}.pgm'
    if dy.exists() or dp.exists():
        if dp.exists() and dp.read_bytes() == img.read_bytes():
            print(f'Peta {nama} sudah ada di Nav2 (isi sama), dipakai apa adanya.')
        else:
            sys.exit(f'DITOLAK: peta bernama {nama} sudah ada dengan isi BERBEDA. Pakai nama lain: robot peta {src.stem} --sebagai NAMA_BARU')
    else:
        dp.write_bytes(img.read_bytes())
        new = re.sub(r'^image:.*$', f'image: {nama}.pgm', txt, count=1, flags=re.M)
        if os.environ.get('PETA_ABU_TIDAK_DIKETAHUI') == '1' and img.read_bytes().count(b'\xcd') > 100:   # opt-in (bawaan mati)   # piksel 205 = belum dipetakan. free_thresh 0.25 (bawaan GUI) membacanya sebagai BEBAS -> Nav2 & graf DBL-GNG menyebar ke area kosong
            new = re.sub(r'^free_thresh:.*$', 'free_thresh: 0.196', new, count=1, flags=re.M)
            print('free_thresh diset 0.196 supaya area abu-abu (belum dipetakan) dibaca TIDAK DIKETAHUI, bukan bebas.')
        dy.write_text(new)
        print(f'Peta {nama} disalin ke {MAPS}')
    objek = src.parent / f'{src.stem}_objek.json'
    if objek.exists():
        r = subprocess.run([sys.executable, str(Path(__file__).with_name('buat_peta_semantik.py')), str(objek), nama], capture_output=True, text=True)
        print('Objek semantik: ' + (r.stdout.strip() or r.stderr.strip()[-200:]))
    else:
        print('Catatan: tidak ada objek semantik (' + objek.name + '); layar peta tampil tanpa objek.')


def cmd_aktifkan(nama):
    if not (MAPS / f'{nama}.yaml').exists():
        sys.exit(f'Peta {nama} tidak ada di {MAPS}')
    d = load_active()
    STORE.mkdir(parents=True, exist_ok=True)
    if d.get('peta') == nama:  # sudah aktif: jangan diganti, cukup pastikan tersimpan di penyimpanan per-peta
        (STORE / f'{nama}.json').write_text(json.dumps(d, indent=2, ensure_ascii=False) + '\n')
        print(f'Peta {nama} sudah aktif; titik: ' + (', '.join(d.get('dosen', {})) or 'belum ada dosen'))
        return
    if d.get('peta'):
        (STORE / f"{d['peta']}.json").write_text(json.dumps(d, indent=2, ensure_ascii=False) + '\n')  # titik peta lama disimpan
    target = STORE / f'{nama}.json'
    new = json.loads(target.read_text()) if target.exists() else template(nama)
    new['peta'] = nama
    if ACTIVE.exists():
        shutil.copy(ACTIVE, ACTIVE.with_name(ACTIVE.name + time.strftime('.bak_%Y%m%d_%H%M%S')))
    ACTIVE.write_text(json.dumps(new, indent=2, ensure_ascii=False) + '\n')
    print(f'Titik untuk peta {nama}: ' + (', '.join(new.get('dosen', {})) or 'BELUM ADA dosen (impor: robot titik-impor FILE)') + ' + Lobi (0,0)')


if __name__ == '__main__':
    a = sys.argv[1:]
    try:
        if not a or a[0] == 'daftar-peta':
            cmd_daftar()
        elif a[0] == 'titik-lihat':
            cmd_lihat()
        elif a[0] == 'titik-impor' and len(a) == 2:
            cmd_impor(a[1])
        elif a[0] == 'titik-set' and len(a) in (4, 5):
            cmd_set(a[1], float(a[2]), float(a[3]), float(a[4]) if len(a) == 5 else 0.0)
        elif a[0] == 'titik-hapus' and len(a) == 2:
            cmd_hapus(a[1])
        elif a[0] == 'impor-peta' and len(a) in (2, 3):
            cmd_impor_peta(a[1], a[2] if len(a) == 3 else None)
        elif a[0] == 'aktifkan-peta' and len(a) == 2:
            cmd_aktifkan(a[1])
        else:
            print(__doc__)
            sys.exit(2)
    except ValueError as exc:
        sys.exit(f'Nilai tidak valid: {exc}')
