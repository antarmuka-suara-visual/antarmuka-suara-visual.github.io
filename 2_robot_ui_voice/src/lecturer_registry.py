"""Daftar resmi dari pengguna; ruang tujuan mengikuti UI v8, bukan lokasi real-time."""
import re
import sqlite3
from contextlib import closing
from pathlib import Path

DOSEN = [
    ('computer', 'Dr. Susijanto Tri Rasmana, S.Kom., MT.', 'Pak Sus', ['sus', 'susijanto', 'susijanto tri rasmana']),
    ('computer', 'Dr. Ubaidillah Umar, S.ST., M.T.', 'Pak Ubai', ['ubai', 'ubaidillah', 'ubaidilah', 'ubaidillah umar']),
    ('computer', 'Mohamad Yani, S.ST., M.Phil., Ph.D.', 'Pak Yani', ['yani', 'mohamad yani']),
    ('computer', 'Pangestu Widodo, S.T., M.Kom', 'Pak Pang', ['pang', 'pangestu', 'pangestu widodo']),
    ('computer', 'Eka Sari Oktarina, S.Kom., M.Eng.', 'Bu Orin', ['orin', 'eka sari oktarina']),
    ('computer', 'Fanda Lyta Suzayanti, S.T., M.T', 'Bu Fanda', ['fanda', 'fanda lyta suzayanti']),
    ('electrical', 'Dr. Moch. Iskandar Riansyah, S.ST., M.T.', 'Pak Rian', ['rian', 'iskandar riansyah', 'moch iskandar riansyah']),
    ('electrical', 'Dr. Chaironi Latif, S.Si', 'Pak Roni', ['roni', 'chaironi', 'chaironi latif']),
    ('electrical', 'Dr. Isa Hafidz, ST., MT.', 'Pak Isa', ['isa', 'isa hafidz']),
]
DEPARTMENTS = {'computer': ('Teknik Komputer', 'wp_komputer'), 'electrical': ('Teknik Elektro', 'wp_elektro')}

def normalize(text):
    return re.sub(r'\s+', ' ', re.sub(r'[^\w\s]', ' ', text.casefold())).strip()

def contains(text, alias):
    return (' ' + normalize(alias) + ' ') in (' ' + normalize(text) + ' ')

def ensure_registry(db_path):
    """Migrasi idempoten, mempertahankan id dan data lain; backup sebelum perubahan."""
    db_path = Path(db_path)
    if not db_path.exists():
        raise FileNotFoundError(f'Database tidak ditemukan: {db_path}')
    with closing(sqlite3.connect(db_path)) as c, c:
        before = c.execute("SELECT 1 FROM sqlite_master WHERE name='dosen_alias'").fetchone()
        if not before:
            backup = db_path.with_name('robot_before_v8.db')
            if not backup.exists():
                with closing(sqlite3.connect(backup)) as target, target:
                    c.backup(target)
        c.execute('PRAGMA foreign_keys=ON')
        c.execute('''CREATE TABLE IF NOT EXISTS dosen_alias (
            alias TEXT PRIMARY KEY COLLATE NOCASE, dosen_id INTEGER NOT NULL,
            FOREIGN KEY(dosen_id) REFERENCES dosen(id))''')
        for key, full, nickname, extras in DOSEN:
            department, waypoint = DEPARTMENTS[key]
            room = c.execute('SELECT id FROM ruangan WHERE waypoint=?', (waypoint,)).fetchone()
            if not room:
                raise ValueError(f'Waypoint wajib belum tersedia: {waypoint}')
            # Upgrade nama lama tanpa menghapus row yang dirujuk modul lain.
            old = c.execute('SELECT id FROM dosen WHERE nama_dosen=?', (nickname,)).fetchone()
            new = c.execute('SELECT id FROM dosen WHERE nama_dosen=?', (full,)).fetchone()
            if old and not new:
                c.execute('UPDATE dosen SET nama_dosen=?,jurusan=?,ruangan_id=?,aktif=1 WHERE id=?',
                          (full, department, room[0], old[0]))
            c.execute('''INSERT INTO dosen(nama_dosen,jurusan,ruangan_id,aktif) VALUES(?,?,?,1)
                ON CONFLICT(nama_dosen) DO UPDATE SET jurusan=excluded.jurusan,
                ruangan_id=excluded.ruangan_id,aktif=1''', (full,department,room[0]))
            lecturer_id = c.execute('SELECT id FROM dosen WHERE nama_dosen=?',(full,)).fetchone()[0]
            honorific = 'bapak' if nickname.startswith('Pak ') else 'ibu'
            for alias in [full, nickname, honorific+' '+nickname.split(' ',1)[1], *extras]:
                c.execute('INSERT OR REPLACE INTO dosen_alias(alias,dosen_id) VALUES(?,?)', (alias,lecturer_id))
                c.execute('INSERT OR REPLACE INTO alias_tujuan(alias,ruangan_id) VALUES(?,?)', (alias,room[0]))
        # Dosen yang sudah dihapus dari DOSEN (mis. tidak ada di ruang itu): nonaktifkan beserta panggilannya, tanpa menghapus baris (id dirujuk modul lain).
        valid = {full for _, full, _, _ in DOSEN}
        for did, name in c.execute('SELECT id,nama_dosen FROM dosen WHERE aktif=1').fetchall():
            if name in valid:
                continue
            aliases = [r[0] for r in c.execute('SELECT alias FROM dosen_alias WHERE dosen_id=?', (did,)).fetchall()]
            c.execute('UPDATE dosen SET aktif=0 WHERE id=?', (did,))
            c.execute('DELETE FROM dosen_alias WHERE dosen_id=?', (did,))
            for a in aliases:
                c.execute('DELETE FROM alias_tujuan WHERE alias=? COLLATE NOCASE', (a,))

def lecturer_matches(text, db_path):
    with closing(sqlite3.connect(db_path)) as c, c:
        c.row_factory = sqlite3.Row
        rows = c.execute('''SELECT a.alias,d.nama_dosen,d.jurusan,r.nama_ruangan,r.waypoint
            FROM dosen_alias a JOIN dosen d ON a.dosen_id=d.id
            JOIN ruangan r ON d.ruangan_id=r.id WHERE d.aktif=1 AND r.aktif=1
            ORDER BY LENGTH(a.alias) DESC''').fetchall()
    found = {}
    for row in rows:
        if contains(text,row['alias']):
            found.setdefault(row['nama_dosen'], {'type':'lecturer', 'display_name':row['nama_dosen'],
                'nama_ruangan':row['nama_ruangan'], 'jurusan':row['jurusan'], 'waypoint':row['waypoint'],
                'matched_alias':row['alias']})
    return list(found.values())

# --- Koreksi salah dengar (Whisper kecil mendengar "Pak Yanya", "Klobi") ---------------------------------------------------------------------
_HONORIFIK = ('pak', 'bapak', 'bu', 'ibu')
# Tokoh kampus yang BUKAN dosen tujuan antar: namanya sah, jangan dikoreksi menjadi nama dosen yang mirip (mis. Yanuar -> Yani)
TOKOH_LAIN = {'yanuar'}
_LOBI_VARIAN = {'klobi', 'lobby', 'lobbi', 'lopi', 'lobe', 'lombi', 'globi', 'lobi'}
_BUKAN_NAMA = {'di', 'ke', 'yang', 'ada', 'mau', 'tolong', 'saya', 'aku', 'dan', 'atau', 'itu', 'ini', 'sudah', 'bisa', 'apa', 'siapa', 'mana', 'dong',
               'ya', 'kah', 'lah', 'dari', 'untuk', 'nya', 'sedang', 'lagi', 'tahu', 'tau', 'kamu', 'anda', 'bukan', 'tidak', 'masih', 'juga', 'lalu'}


def koreksi_nama(text):
    """Perbaiki nama dosen/Lobi yang salah dengar HANYA pada kata setelah Pak/Bu dan varian 'Lobi'. Kata lain tidak disentuh (mis. 'bisa' tetap 'bisa').
    Hanya mengganti bila ada satu kandidat yang jelas lebih mirip daripada yang kedua."""
    import difflib
    names = sorted({r[2].split(' ', 1)[1].casefold() for r in DOSEN if ' ' in r[2]})
    dikenal = set(names) | TOKOH_LAIN                                      # semua kata nama/alias yang sah tidak boleh diubah (mis. 'Pangestu', 'Susijanto')
    for r in DOSEN:
        for part in (r[1], r[2], *r[3]):
            dikenal.update(normalize(part).split())
    words = text.split()
    out = []
    prev = ''
    for w in words:
        core = re.sub(r'^\W+|\W+$', '', w)
        low = core.casefold()
        new = None
        if low in _LOBI_VARIAN and low != 'lobi':
            new = 'Lobi'
        elif prev in _HONORIFIK and len(low) >= 3 and low not in dikenal and low not in _BUKAN_NAMA and low.isalpha():
            scored = sorted(((difflib.SequenceMatcher(None, low, n).ratio(), n) for n in names), reverse=True)
            if scored and scored[0][0] >= 0.6 and (len(scored) < 2 or scored[0][0] - scored[1][0] >= 0.05):
                new = scored[0][1].capitalize()
        if new is None and low.isalpha() and len(low) >= 4 and low not in dikenal:
            for pre, tampil in (('bapak', 'Bapak'), ('pak', 'Pak'), ('pa', 'Pak'), ('ibu', 'Ibu'), ('bu', 'Bu')):   # 'Pasus' -> 'Pak Sus' (hanya bila sisanya PERSIS nama dosen)
                sisa = low[len(pre):]
                if low.startswith(pre) and sisa in names:
                    new = tampil + ' ' + sisa.capitalize()
                    break
        if new:
            i = w.find(core)
            w = w[:i] + new + w[i + len(core):]
        out.append(w)
        prev = low
    return ' '.join(out)
