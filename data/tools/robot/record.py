#!/usr/bin/env python3
"""Perekam uji suara (dijalankan DI Jetson 1; aplikasi harus mode simulasi).
Alur tiap baris formulir: Enter -> tekan "Berbicara" di layar -> ucapkan kalimat sekali. Audio, transkrip, maksud, dan waktu dicatat otomatis.
  python3 record.py              lanjut dari baris yang belum ada hasilnya
Tombol saat diminta: Enter = rekam, u = ulang baris terakhir (wajib tulis alasan), q = keluar."""
import argparse, csv, json, os, re, sys, threading, time, urllib.request, wave
from pathlib import Path

D = Path(__file__).resolve().parent
APP = Path(os.environ.get('APP_DIR', Path.home() / 'robot_pemandu_v10'))
URL = os.environ.get('APP_URL', 'http://127.0.0.1:8765')
FORM, HASIL, AUDIO = D / '1_suara.csv', D / 'hasil' / 'hasil_suara.csv', D / 'hasil' / 'audio'
BENDERA = Path(os.environ.get('MIC_REKAM_BENDERA', '/tmp/tela_rekam'))
KOLOM = ['no', 'derau', 'jarak_m', 'id_kalimat', 'kalimat', 'dba_terukur', 'waktu', 'tertangkap', 'ditolak_level', 'tingkat_suara', 'batas_suara',
         'transkrip', 'salah_kata', 'jumlah_kata', 'wer_persen', 'maksud', 'tujuan', 'jawaban', 'stt_s', 'jawab_s', 'sampai_suara_pertama_s', 'audio', 'ulangan_karena', 'log']
log_path = lambda: Path(os.environ.get('APP_LOG') or APP / 'logs' / time.strftime('app_%Y%m%d.log'))
MULAI = '[UI Click] /api/voice/start'   # satu baris per interaksi (baris 'POST /api/voice/start' tidak dihitung)
_token = None
akhir_terakhir = 0


def api(rute, data=None):
    global _token
    if _token is None:
        html = urllib.request.urlopen(URL + '/', timeout=15).read().decode()
        _token = json.loads(re.search(r"X-Robot-Token':(\"[^\"]+\")", html)[1])
    r = urllib.request.Request(URL + rute, data=None if data is None else json.dumps(data).encode(), headers={'X-Robot-Token': _token, 'Content-Type': 'application/json'})
    return json.load(urllib.request.urlopen(r, timeout=15))


def kata(t):
    return re.sub(r'[^\w\s]', ' ', t.casefold()).split()


def salah(acuan, hasil):
    """Jarak edit tingkat kata (ganti + hapus + sisip)."""
    a, b = kata(acuan), kata(hasil)
    d = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        p, d[0] = d[0], i
        for j, y in enumerate(b, 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (x != y))
    return d[-1], len(a)


def urai(teks):
    """Ambil hasil satu interaksi dari potongan log aplikasi."""
    r = dict(tertangkap=0, ditolak_level=0, tingkat_suara='', batas_suara='', transkrip='', maksud='', tujuan='', jawaban='', stt_s='', jawab_s='', sampai_suara_pertama_s='')
    r['ditolak_level'] = len(re.findall(r'\[MIC\] diabaikan', teks))
    m = re.search(r'\[MIC\] ucapan [\d.]+ dtk, tingkat ([\d.]+), batas ([\d.]+)', teks) or re.search(r'\[MIC\] diabaikan: tingkat bicara ([\d.]+) < batas ([\d.]+)', teks)
    if m:
        r.update(tingkat_suara=m[1], batas_suara=m[2])
    r['tertangkap'] = int(bool(re.search(r'\[MIC\] ucapan [\d.]+ dtk', teks)))
    m = re.search(r'^Anda: (.*)\nIntent: (\S+)\nRobot: (.*)$', teks, re.M)
    if m:
        r.update(transkrip=m[1], maksud=m[2], jawaban=m[3], tertangkap=1)
    m = re.search(r'NAVIGASI (?:SIMULASI|NYATA) disiapkan: (.*?) -> (\S+)', teks)
    if m:
        r['tujuan'] = f'{m[1]} ({m[2]})'
    m = re.search(r'\[WAKTU\] Whisper ([\d.]+)s \| jawaban ([\d.]+)s \|.*?suara pertama ([\d.]+)s', teks)
    if m:
        r.update(stt_s=m[1], jawab_s=m[2], sampai_suara_pertama_s=m[3])
    return r


def tunggu_interaksi(awal, batas=60, tombol=False, mulai_rekam=None, henti_rekam=None):
    """Tunggu tombol Berbicara ditekan, lalu sampai interaksi pertama selesai. -> potongan log miliknya."""
    p, t0, mulai = log_path(), time.time(), None
    while True:
        time.sleep(0.3)
        with open(p, 'rb') as f:
            f.seek(awal)
            teks = f.read().decode(errors='replace')
        if mulai is None:
            if tombol:                                      # hanya tekanan tombol "Berbicara" asli, bukan dengar-ulang otomatis layar
                t = teks.find("/api/announce -> {'kind': 'talk'}")
                i = teks.find(MULAI, t) if t >= 0 else -1
            else:
                i = teks.find(MULAI)
            if i >= 0:
                mulai, t_mulai = i, time.time()
                if mulai_rekam:
                    mulai_rekam()                           # rekam hanya jendela dengar: dari mikrofon dibuka sampai ucapan selesai
                print('   >>> BICARA SEKARANG <<<', flush=True)
            elif time.time() - t0 > batas:
                return None
            continue
        bagian = teks[mulai:]
        global akhir_terakhir
        akhir_terakhir = awal + len(teks[:mulai + len(MULAI)].encode())     # sesudah baris mulai interaksi ini
        if henti_rekam and '[MIC] ucapan' in bagian:
            henti_rekam()
        lanjut = bagian.find(MULAI, 10)                     # layar mendengarkan lagi otomatis = interaksi berikutnya, bukan milik baris ini
        if lanjut > 0:
            return bagian[:lanjut]
        umur = time.time() - t_mulai
        if '[WAKTU]' in bagian:
            return bagian
        if re.search(r'\[MIC\] tak ada ucapan|\[VOICE\] (gagal|ucapan tidak jelas)', bagian):
            time.sleep(2)
            return bagian
        if '\nIntent: ' in bagian and umur > 45:          # [WAKTU] baru ditulis setelah jawaban selesai diucapkan
            return bagian
        if umur > 50:
            return bagian


def tulis(baris):
    HASIL.parent.mkdir(parents=True, exist_ok=True)
    baru = not HASIL.exists()
    with open(HASIL, 'a', newline='') as f:
        w = csv.DictWriter(f, KOLOM)
        if baru:
            w.writeheader()
        w.writerow(baris)


def rekam_baris(b, total, dba, alasan, batas, tombol, awal=None):
    """Rekam satu baris formulir. -> True bila tercatat."""
    nama = f"{int(b['no']):02d}_{b['derau'].split()[0]}_{b['jarak_m']}m_k{b['id_kalimat']}_{time.strftime('%H%M%S')}"
    pcm = AUDIO / (nama + '.pcm')
    awal = log_path().stat().st_size if awal is None else awal
    print('   Menunggu tombol Berbicara ditekan...', flush=True)
    try:
        potongan = tunggu_interaksi(awal, batas, tombol, lambda: BENDERA.write_text(str(pcm)), lambda: BENDERA.unlink(missing_ok=True))
    finally:
        BENDERA.unlink(missing_ok=True)
    if potongan is None:
        print('   Tombol Berbicara tidak ditekan.', flush=True)
        pcm.unlink(missing_ok=True)
        return False
    wav = ''
    if pcm.exists():
        with wave.open(str(pcm.with_suffix('.wav')), 'wb') as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(pcm.read_bytes())
        wav = pcm.with_suffix('.wav').name
        pcm.unlink()
    h = urai(potongan)
    s, n = salah(b['kalimat'], h['transkrip'])
    h.update(salah_kata=s, jumlah_kata=n, wer_persen=round(100 * s / n, 1))
    ringkas = ' || '.join(l for l in potongan.splitlines() if re.search(r'\[MIC\]|\[VOICE\]|\[STT\]|Anda:|Intent:|WAKTU|NAVIGASI', l))[:900]
    tulis({**{x: b[x] for x in ('no', 'derau', 'jarak_m', 'id_kalimat', 'kalimat')}, **h, 'dba_terukur': dba, 'waktu': time.strftime('%F %T'),
           'audio': wav, 'ulangan_karena': alasan, 'log': ringkas})
    print(f"   HASIL no {b['no']}: tertangkap {'YA' if h['tertangkap'] else 'TIDAK'} | tingkat {h['tingkat_suara'] or '-'} (batas {h['batas_suara'] or '-'}) | transkrip: \"{h['transkrip']}\" | maksud: {h['maksud'] or '-'} | "
          f"tujuan: {h['tujuan'] or '-'} | WER {h['wer_persen']}% | respons {h['sampai_suara_pertama_s'] or '-'} dtk | audio: {wav or 'TIDAK ADA'}", flush=True)
    return True


def selesaikan_simulasi():
    try:
        if api('/api/navigation').get('status') in ('preparing', 'starting', 'navigating'):
            api('/api/navigation/cancel', {})
            time.sleep(1.5)
    except Exception as exc:
        print('   (perjalanan simulasi tidak bisa dibatalkan:', exc, ')', flush=True)


def blok(a):
    """Satu sel (derau x jarak) tanpa tombol keyboard: tiap baris menunggu tombol Berbicara di layar."""
    form = [r for r in csv.DictReader(open(FORM)) if r['derau'] == a.derau and float(r['jarak_m']) == a.jarak]
    sudah = {r['no'] for r in csv.DictReader(open(HASIL))} if HASIL.exists() else set()
    sisa = [r for r in form if r['no'] not in sudah][:a.maks]
    print(f'Blok derau {a.derau} jarak {a.jarak} m: {len(sisa)} kalimat.', flush=True)
    awal = log_path().stat().st_size
    for i, b in enumerate(sisa, 1):
        print(f"\n[{i}/{len(sisa)}] no {b['no']}: \"{b['kalimat']}\"", flush=True)
        if not rekam_baris(b, len(form), a.dba, a.alasan, a.tunggu, True, awal):
            print('BLOK DIHENTIKAN: tombol tidak ditekan.', flush=True)
            return
        awal = akhir_terakhir                              # baris berikut mencari SEJAK akhir interaksi ini: tombol tidak terlewat
        t = threading.Timer(9, selesaikan_simulasi); t.daemon = True; t.start()    # hentikan perjalanan simulasi tanpa menunda pendengaran
    print('\nBLOK SELESAI', flush=True)


def main():
    mode = api('/api/health')['navigation'].get('mode')
    if mode != 'sim':
        sys.exit(f'BERHENTI: aplikasi tidak dalam mode simulasi (mode={mode}). Robot bisa bergerak. Jalankan "record_voice.sh siap" dulu.')
    if not log_path().exists():
        sys.exit(f'Log aplikasi tidak ada: {log_path()}')
    ap = argparse.ArgumentParser()
    ap.add_argument('--derau'); ap.add_argument('--jarak', type=float); ap.add_argument('--dba', default=''); ap.add_argument('--maks', type=int, default=99)
    ap.add_argument('--tunggu', type=float, default=240); ap.add_argument('--alasan', default=''); ap.add_argument('--coba', action='store_true')
    a = ap.parse_args()
    global HASIL, AUDIO
    if a.coba:
        HASIL, AUDIO = D / 'coba' / 'hasil_coba.csv', D / 'coba' / 'audio'
    AUDIO.mkdir(parents=True, exist_ok=True)
    if a.derau:
        return blok(a)
    form = list(csv.DictReader(open(FORM)))
    sudah = {r['no'] for r in csv.DictReader(open(HASIL))} if HASIL.exists() else set()
    sisa = [r for r in form if r['no'] not in sudah]
    print(f'Mode SIMULASI (robot tidak bergerak). {len(sudah)} sudah, {len(sisa)} tersisa dari {len(form)}.')
    dba = {}
    i, alasan, terakhir = 0, '', None
    while i < len(sisa):
        b = sisa[i]
        if b['derau'] not in dba:
            dba[b['derau']] = input(f"\n=== Blok derau: {b['derau']} === Atur derau, ukur di posisi mikrofon, ketik dB(A) terukur: ").strip()
        print(f"\n[{b['no']}/{len(form)}] derau {b['derau']} | jarak {b['jarak_m']} m\n   Kalimat:  \"{b['kalimat']}\"")
        k = input('   Enter = siap (lalu tekan Berbicara di layar) | u = ulang sebelumnya | q = keluar: ').strip().lower()
        if k == 'q':
            break
        if k == 'u' and terakhir is not None:
            alasan = input('   Alasan diulang (gangguan apa): ').strip()
            if alasan:
                i = terakhir
            continue
        selesaikan_simulasi()
        if not rekam_baris(b, len(form), dba[b['derau']], alasan, 60, False):
            continue
        print('   Tunggu robot selesai bicara, lalu tekan Kembali di layar bila masih di halaman Berbicara.')
        terakhir, alasan = i, ''
        i += 1
    print(f'\nSelesai. Hasil: {HASIL}')


if __name__ == '__main__':
    main()
