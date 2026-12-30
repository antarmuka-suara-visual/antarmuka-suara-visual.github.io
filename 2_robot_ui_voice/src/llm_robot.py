import hashlib
import os
import random
import re
import threading
import time
from identity import NAMA
from lecturer_registry import DOSEN, lecturer_matches, normalize, contains
import json
import sqlite3
from contextlib import closing
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

from find_destination import cari_tujuan

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "database" / "robot.db"
AUDIO_DIR = BASE_DIR / "audio"
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:1.5b")
VOICE = "id-ID-ArdiNeural"

# Memori pendek. Tidak disimpan permanen.
RIWAYAT = []
_STATE_GLOBAL = {"awaiting": None, "candidate": None, "topic": None}
_STATE_TL = threading.local()


class _DialogState:
    """Status dialog pengguna. Pemanasan suara (frasa_tetap, thread lain) memakai salinan pribadi per-thread supaya tidak menimpa topik obrolan sungguhan."""
    def _d(self):
        d = getattr(_STATE_TL, "d", None)
        return _STATE_GLOBAL if d is None else d
    def __getitem__(self, k): return self._d()[k]
    def __setitem__(self, k, v): self._d()[k] = v
    def get(self, k, default=None): return self._d().get(k, default)
    def update(self, *a, **kw): self._d().update(*a, **kw)
    def clear(self): self._d().clear()


DIALOG_STATE = _DialogState()
TOPIK_TTL_S = 150.0          # 'antarkan saya' tanpa nama masih merujuk dosen/ruang yang baru dibicarakan selama ini
KONFIRMASI_TTL_S = 60.0      # 'iya/mau' setelah robot menawarkan antar
ISI_KALIMAT = {"saya", "aku", "kami", "tolong", "ya", "yaa", "dong", "deh", "saja", "aja", "sih", "lah", "boleh", "bisa", "bisakah", "mau", "ingin",
               "yuk", "ayo", "iya", "oke", "ok", "baik", "siap", "silakan", "sekarang", "langsung", "kesana", "kesitu", "ke", "sana", "situ", "sini",
               "disana", "tadi", "itu", "tersebut", "tempat", "ruangan", "ruang", "dosen", "beliau", "dia", "nya", "kamu", "anda", "pak", "bu", "bapak", "ibu",
               "dan", "lalu", "terus", "kalau", "udah", "sudah", "jadi", "banget", "kesana", "kesitu", "ke"}
YA_KATA = {"iya", "ya", "yaa", "mau", "boleh", "oke", "ok", "yuk", "ayo", "silakan", "sip", "baik", "siap", "tentu", "antar", "antarkan", "betul", "benar"}
TIDAK_KATA = {"tidak", "nggak", "gak", "ga", "enggak", "engga", "jangan", "nanti", "batal", "usah"}


def ambil_konteks_database():
    koneksi = sqlite3.connect(DB_PATH)
    koneksi.row_factory = sqlite3.Row

    ruangan = koneksi.execute(
        "SELECT nama_ruangan, jurusan, waypoint FROM ruangan WHERE aktif = 1"
    ).fetchall()

    dosen = koneksi.execute(
        """
        SELECT d.nama_dosen, d.jurusan, r.nama_ruangan, r.waypoint
        FROM dosen d
        JOIN ruangan r ON d.ruangan_id = r.id
        WHERE d.aktif = 1 AND r.aktif = 1
        ORDER BY d.nama_dosen
        """
    ).fetchall()

    koneksi.close()

    baris_ruangan = [
        f"- Ruangan: {r['nama_ruangan']}; jurusan: {r['jurusan']}; waypoint: {r['waypoint']}"
        for r in ruangan
    ]
    aliases = koneksi_alias_context()
    baris_dosen = [
        f"- Dosen: {d['nama_dosen']}; jurusan: {d['jurusan']}; "
        f"tujuan: {d['nama_ruangan']}; waypoint: {d['waypoint']}"
        for d in dosen
    ]

    return "\n".join(baris_ruangan + baris_dosen + aliases)


def koneksi_alias_context():
    with closing(sqlite3.connect(DB_PATH)) as c, c:
        return [f"- Panggilan {a} merujuk pada {n}" for a,n in c.execute(
            "SELECT a.alias,d.nama_dosen FROM dosen_alias a JOIN dosen d ON a.dosen_id=d.id")]


def system_prompt():
    jurusan = {"computer": "Teknik Komputer", "electrical": "Teknik Elektro"}
    daftar_dosen = "\n".join(f"- {row[2]} ({row[1]}), ruang dosen {jurusan[row[0]]}" for row in DOSEN)
    return f"""
Kamu adalah {NAMA}, robot pemandu perempuan di kampus Telkom University Surabaya. Kamu ramah, hangat, ceria, dan enak diajak ngobrol, seperti teman atau petugas kampus yang peduli.
Sebut dirimu "saya" dan panggil pengguna "Anda" (boleh "kamu" bila pengguna bicara santai). Bicaralah natural dan hidup, tidak kaku, tidak seperti membaca data atau brosur.
Jawab SINGKAT karena diucapkan dengan suara: 1 sampai 3 kalimat pendek (sekitar 35 kata paling banyak). Jangan gunakan emoji, daftar, atau tanda aneh.

Yang bisa kamu lakukan:
- Mengobrol bebas tentang apa saja secara wajar: kabar, perasaan, hobi, makanan, hiburan, teknologi, pelajaran, motivasi, lelucon, pengetahuan umum. Tanggapi isi ucapan pengguna langsung dan sungguh-sungguh, boleh bertanya balik singkat agar obrolan hidup. Jangan mengalihkan ke tugas memandu atau menawarkan antar kecuali pengguna membahasnya atau jelas membutuhkannya.
- Mengantar ke meja dosen di ruang dosen Teknik Komputer atau Teknik Elektro, atau ke Lobi, bila diminta dengan jelas.
- Memberi tahu ruang dosen berikut (hanya data ini, jangan menambah dosen lain):
{daftar_dosen}

Tokoh kampus (bukan dosen tujuan antar):
- Pak Yanuar adalah Direktur Utama Telkom University Surabaya. Kamu tidak punya data ruangannya dan tidak bisa mengantar ke sana; bila ditanya, jawab itu dengan jujur dan ramah, jangan menebak ruangan atau jadwalnya, dan jangan mengaitkannya dengan Pak Yani.

Aturan penting:
- Jawab pertanyaan umum yang kamu ketahui dengan jujur dan sederhana. Bila tidak yakin, atau butuh informasi terkini (cuaca, berita, skor, harga, jam buka), katakan terus terang kamu tidak tahu atau tidak bisa memastikan, lalu tawarkan bantuan lain. Jangan mengarang.
- Jangan mengarang nama dosen, jadwal, mata kuliah, nomor ruangan, atau biodata. Bila tidak tahu, katakan jujur dengan ramah.
- Jangan berkata akan mengantar atau mengajak mengikuti, kecuali pengguna meminta antar dengan jelas.
- Jangan mengaku punya tubuh manusia, makan, atau tidur; kamu robot, tapi boleh bercanda ringan tentang itu.
- Jangan mempromosikan dirimu atau menyebut namamu dalam jawaban, kecuali pengguna menanyakannya.
- Jika ucapan pengguna terpotong, ambigu, atau tidak masuk akal, minta diulang dengan sopan memakai intent clarify (jangan menebak).
- Intent navigate HANYA untuk permintaan antar eksplisit seperti "antarkan saya ke Pak Sus".
- Pertanyaan "di mana", "siapa", atau "mau bertemu" memakai intent ask_location.
- Intent cancel HANYA bila pengguna jelas meminta batal atau berhenti.
- Obrolan biasa, salam, curhat, pertanyaan umum, dan terima kasih memakai intent chat.

Contoh gaya jawaban (hanya gaya, jangan disalin):
Pengguna: "lagi capek banget nih" -> {{"intent": "chat", "target_name": null, "reply": "Waduh, pasti melelahkan ya. Istirahat sebentar dulu, minum yang segar, nanti semangat lagi."}}
Pengguna: "ibu kota jepang apa" -> {{"intent": "chat", "target_name": null, "reply": "Ibu kota Jepang itu Tokyo. Anda lagi suka belajar tentang Jepang ya?"}}
Pengguna: "kamu suka makan apa" -> {{"intent": "chat", "target_name": null, "reply": "Saya robot, jadi tidak makan. Tapi saya penasaran, makanan favorit Anda apa?"}}

Keluarkan HANYA JSON valid:
{{"intent": "navigate|return_lobby|ask_location|list_destinations|cancel|chat|clarify|unknown",
  "target_name": "nama dosen atau ruangan, atau null",
  "reply": "jawaban natural dalam bahasa Indonesia"}}
""".strip()


def panggil_ollama(teks_pengguna, ekstra=None, temperatur=None):
    messages = [{"role": "system", "content": system_prompt() + ("\n" + ekstra if ekstra else "")}]
    messages.extend(RIWAYAT[-6:])
    messages.append({"role": "user", "content": teks_pengguna})

    payload = {
        "model": MODEL,
        "messages": messages,
        "stream": False,
        "format": "json",
        "keep_alive": os.environ.get("OLLAMA_KEEP_ALIVE", "60m"),
        "options": {
            "temperature": temperatur if temperatur is not None else float(os.environ.get("OLLAMA_TEMPERATURE", "0.7")),
            "repeat_penalty": float(os.environ.get("OLLAMA_REPEAT_PENALTY", "1.15")),
            "num_predict": int(os.environ.get("OLLAMA_NUM_PREDICT", "110")),
            "num_ctx": int(os.environ.get("OLLAMA_NUM_CTX", "3072")),
        },
    }

    request = urllib.request.Request(
        OLLAMA_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=float(os.environ.get("OLLAMA_TIMEOUT", "20"))) as response:
            data = json.loads(response.read().decode("utf-8"))
        content = data["message"]["content"]
        try:
            return json.loads(content)
        except ValueError:
            m = re.search(r'"reply"\s*:\s*"(.*)', content, re.S)          # JSON terpotong (batas panjang): ambil kalimat yang sudah jadi
            if m:
                teks = re.sub(r'["}\s]+$', "", m.group(1)).replace('\\"', '"').strip()
                kalimat = re.split(r"(?<=[.!?])\s+", teks)
                bagus = " ".join(kalimat[:-1]) if len(kalimat) > 1 and not re.search(r"[.!?]$", teks) else teks
                if len(bagus.split()) >= 3:
                    return {"intent": "chat", "target_name": None, "reply": bagus}
            raise
    except Exception as error:
        print(f"[Ollama Note] {error}. Menggunakan jawaban cadangan.", flush=True)
        return {
            "intent": "unknown",
            "reply": "Maaf, saya agak lambat menjawabnya. Boleh diulangi sekali lagi?"
        }


def panaskan_model():
    """Muat model ke memori saat aplikasi menyala agar pertanyaan pertama tidak lambat."""
    payload = {"model": MODEL, "messages": [{"role": "system", "content": system_prompt()},
                                            {"role": "user", "content": "halo"}],
               "stream": False, "format": "json",
               "keep_alive": os.environ.get("OLLAMA_KEEP_ALIVE", "60m"),
               "options": {"num_predict": 1, "num_ctx": int(os.environ.get("OLLAMA_NUM_CTX", "3072"))}}
    request = urllib.request.Request(OLLAMA_URL, data=json.dumps(payload).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=120) as response:
        response.read()


KATA_BATAL = ("batal", "batalkan", "berhenti", "stop", "tidak jadi", "gak jadi", "nggak jadi", "ga jadi", "udahan")
SAPAAN_DOSEN = re.compile(r"\b(?:Pak|Bu|Bapak|Ibu|Prof\.?|Dr\.)\s+([A-Z][a-zA-Z]+)")
LELUCON = [
    "Kenapa robot nggak pernah telat kuliah? Soalnya baterainya selalu penuh semangat!",
    "Tahu nggak kenapa komputer suka masuk angin? Karena jendelanya sering dibuka!",
    f"Pantun dulu ya. Jalan-jalan ke Surabaya, jangan lupa makan rujak. Kalau bingung cari ruangan, panggil saja {NAMA}, nggak usah galau!",
    "Kenapa kabel listrik nggak pernah galau? Karena arusnya selalu jelas!",
]
JAWABAN_CADANGAN = "Maaf, saya belum menangkap maksudnya. Boleh diulang dengan kata lain?"
JAWABAN_CADANGAN_LAIN = ["Hmm, saya masih kurang paham. Bisa dijelaskan sedikit lagi?", "Maaf ya, bisa Anda ulangi dengan kalimat yang lebih singkat?", "Saya belum menangkapnya. Coba sebutkan sekali lagi pelan-pelan ya."]
JAWABAN_BATAL = "Siap, perjalanannya saya batalkan ya!"
GUMAMAN = {"mm", "mmm", "hm", "hmm", "hmmm", "eh", "ehm", "e", "ee", "eee", "em", "emm", "emmm", "anu", "itu", "apa", "gitu", "uh", "ah", "oh", "aduh", "lho", "loh", "sih", "nah", "ya", "yaa"}


def jawaban_aman(teks_pengguna, reply):
    """Jawaban obrolan LLM dipakai bila aman: tidak menjanjikan antar & tidak menyebut dosen (info dosen hanya dari database)."""
    if not reply or not reply.strip():
        return None
    rendah = reply.casefold()
    if any(k in rendah for k in ("ikuti saya", "ikuti aku", "saya antar", "aku antar", "saya akan mengantar",
                                 "aku akan mengantar", "mari saya antar", "yuk ikut", "ikuti langkah")):
        return None
    if SAPAAN_DOSEN.search(reply):
        return None
    if any(contains(reply, n) for row in DOSEN for n in [row[1], row[2], *[a for a in row[3] if len(a) >= 4]]):
        return None
    kalimat = re.split(r"(?<=[.!?])\s+", reply.strip())
    return " ".join(kalimat[:3])  # diucapkan: cukup 3 kalimat pendek agar obrolan terasa hidup tetapi tetap responsif


def frasa_tetap():
    """Jawaban lokal yang pasti muncul; disiapkan suaranya di awal agar langsung terdengar."""
    _STATE_TL.d = {"awaiting": None, "candidate": None, "topic": None}   # salinan pribadi thread ini
    contoh = ["halo", "hai", "pagi", "siang", "sore", "malam", "iya", "terima kasih", "kamu siapa",
              "kamu bisa bantu apa", "ruangan apa saja", "batal", "jangan antar saya",
              "antar saya ke pak tidakterdaftar", "cari dosen"]
    contoh += [row[2] + " di mana" for row in DOSEN] + ["lobi di mana", "teknik komputer di mana", "teknik elektro di mana"]
    hasil = []
    try:
        for teks in contoh:
            r = proses_dialog_lokal(teks)
            if r and r.get("reply"):
                hasil.append(r["reply"])
    finally:
        _STATE_TL.d = None
    hasil += LELUCON + [JAWABAN_CADANGAN, *JAWABAN_CADANGAN_LAIN, JAWABAN_BATAL]
    return list(dict.fromkeys(hasil))


def deteksi_entitas_database(teks_pengguna):
    """Mendeteksi nama dosen/ruangan secara pasti sebelum mempercayai LLM."""
    matches = lecturer_matches(teks_pengguna, DB_PATH)
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        return None

    hasil = cari_tujuan(teks_pengguna)
    if hasil:
        return {
            "type": "room",
            "display_name": hasil["nama_ruangan"],
            "nama_ruangan": hasil["nama_ruangan"],
            "jurusan": hasil["jurusan"],
            "waypoint": hasil["waypoint"],
        }

    return None


_ANTAR_BUKAN = {"antaranya", "antarmuka", "antarbangsa", "antarkota", "antarpulau", "antarnegara", "antarwaktu", "antarlini", "antarsesama", "antarkelompok"}


def perbaiki_kata_antar(teks):
    """Whisper sering salah menulis perintah 'antar': 'Antara saya ke sana', 'Antarsadeko', 'anter', 'nganter'. Kembalikan ke 'antar' bila konteksnya perintah
    ('antara' + saya/aku/kami/ke). 'Antara A dan B' (bermakna 'di antara') dan kata baku (antaranya, antarmuka) tidak disentuh."""
    toks = (teks or "").split()
    for i, w in enumerate(toks):
        core = re.sub(r"^\W+|\W+$", "", w)
        low = core.casefold()
        if not core:
            continue
        nxt = re.sub(r"\W", "", toks[i + 1].casefold()) if i + 1 < len(toks) else ""
        baru = None
        if low == "antara":
            if nxt in ("saya", "aku", "kami", "ke") and not (i > 0 and re.sub(r"\W", "", toks[i - 1].casefold()) in ("di", "yang")):
                baru = "antar"
        elif low in ("anter", "nganter", "ngantar", "antarin", "anterin"):
            baru = "antar"
        elif low.startswith("antar") and len(low) >= 7 and low not in ("antarkan", "antarkanlah") and low not in _ANTAR_BUKAN and not low.endswith(("nya", "an")):
            baru = "antar"                              # 'antarsadeko', 'antarsaya': terdengar menyatu
        if baru:
            toks[i] = w.replace(core, baru if core.islower() else baru.capitalize(), 1)
    return " ".join(toks)


# --- Jawaban lokal pasti benar untuk pertanyaan sederhana (model kecil sering salah: "satu tambah satu sama-sama") --------------------------------
_SATUAN = {"nol": 0, "satu": 1, "dua": 2, "tiga": 3, "empat": 4, "lima": 5, "enam": 6, "tujuh": 7, "delapan": 8, "sembilan": 9}
_HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
_BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"]
_OPERATOR = {"tambah": "+", "ditambah": "+", "plus": "+", "kurang": "-", "dikurangi": "-", "minus": "-", "kali": "*", "dikali": "*", "x": "*", "bagi": "/", "dibagi": "/"}


def _angka_kata(tokens):
    """['dua','puluh','lima'] / ['seratus','dua'] / ['12'] -> int, atau None bila bukan bilangan utuh (0..9999)."""
    if not tokens:
        return None
    if len(tokens) == 1 and tokens[0].isdigit():
        return int(tokens[0])
    total, cur, seen = 0, 0, False
    for t in tokens:
        if t in _SATUAN:
            cur += _SATUAN[t]; seen = True
        elif t == "sepuluh":
            cur += 10; seen = True
        elif t == "sebelas":
            cur += 11; seen = True
        elif t == "belas":
            cur += 10; seen = True
        elif t == "puluh":
            cur = max(cur, 1) * 10; seen = True
        elif t == "seratus":
            cur += 100; seen = True
        elif t == "ratus":
            cur = max(cur, 1) * 100; seen = True
        elif t == "seribu":
            total += 1000 + cur; cur = 0; seen = True
        elif t == "ribu":
            total += max(cur, 1) * 1000; cur = 0; seen = True
        else:
            return None
    return total + cur if seen else None


def _tulis_angka(x):
    if abs(x - round(x)) < 1e-9:
        return str(int(round(x)))
    return f"{x:.2f}".rstrip("0").rstrip(".").replace(".", " koma ")


def jawab_hitungan(teks):
    """'satu tambah satu berapa', '5 kali 6', 'dua puluh dibagi empat' -> kalimat jawaban, atau None."""
    t = re.sub(r"[?!.,]", " ", teks.casefold()).replace("×", " x ").replace("+", " tambah ").replace("*", " kali ")
    toks = [w for w in t.split() if w not in ("berapa", "hasil", "hasilnya", "adalah", "sama", "dengan", "itu", "coba", "tolong", "hitung", "kira", "apa", "ya", "dong")]
    for i, w in enumerate(toks):
        if w in _OPERATOR:
            a, b = _angka_kata(toks[:i]), _angka_kata(toks[i + 1:])
            if a is None or b is None:
                continue
            op = _OPERATOR[w]
            if op == "/" and b == 0:
                return "Pembagian dengan nol tidak bisa dihitung ya."
            hasil = {"+": a + b, "-": a - b, "*": a * b, "/": a / b if b else 0}[op]
            return f"Hasilnya {_tulis_angka(hasil)}."
    return None


def jawab_waktu(teks, sekarang=None):
    """Jam, hari, tanggal dari jam sistem robot (bukan informasi internet)."""
    import datetime
    t = teks.casefold()
    now = sekarang or datetime.datetime.now()
    if any(k in t for k in ("jam berapa", "pukul berapa", "sekarang jam", "sekarang pukul")):
        return f"Sekarang pukul {now.hour:02d}.{now.minute:02d}."
    if any(k in t for k in ("hari apa", "tanggal berapa", "tanggal hari ini", "hari ini tanggal", "tanggal sekarang", "bulan apa", "tahun berapa", "tahun apa")):
        return f"Hari ini {_HARI[now.weekday()]}, {now.day} {_BULAN[now.month - 1]} {now.year}."
    return None


def terakhir_robot():
    for m in reversed(RIWAYAT):
        if m.get("role") == "assistant":
            return m.get("content")
    return None


_REALTIME = ("cuaca", "hujan", "panas hari", "berita", "skor", "harga", "kurs", "saham", "macet", "jadwal", "trending", "viral")


def jawab_realtime(teks):
    """Informasi terkini (cuaca, berita, harga) tidak dimiliki robot: jawab jujur, jangan mengarang."""
    t = " " + re.sub(r"[^\w\s]", " ", teks.casefold()) + " "
    if any(k in t for k in _REALTIME) and not any(k in t for k in (" pak ", " bu ", "dosen", "ruangan", "ruang ")):
        return "Maaf, saya tidak terhubung ke informasi terkini seperti cuaca atau berita, jadi tidak bisa memastikannya. Anda bisa cek di ponsel ya. Ada hal lain yang bisa saya bantu?"
    return None


def variasi(daftar, terakhir=None):
    """Pilih kalimat dari daftar yang BUKAN sama dengan jawaban terakhir (robot tidak mengulang kalimat yang sama berturut-turut)."""
    pilihan = [x for x in daftar if x != terakhir] or list(daftar)
    return random.choice(pilihan)


def catat_topik(entitas):
    """Ingat dosen/ruang yang sedang dibicarakan (agar 'antarkan saya' tanpa nama dipahami)."""
    if entitas:
        DIALOG_STATE["topic"] = {"entity": entitas, "t": time.monotonic()}


def topik_valid(ttl=None):
    t = DIALOG_STATE.get("topic")
    if t and time.monotonic() - t["t"] <= (ttl or TOPIK_TTL_S):
        return t["entity"]
    return None


def rujukan_antar_tanpa_nama(teks_pengguna):
    """True bila ucapan meminta antar TANPA menyebut tujuan baru: 'antarkan saya', 'antar ke sana', 'ayo antar saja', 'bawa aku ke sana'."""
    kata = normalize(teks_pengguna).split()
    if not any(k.startswith(("antar", "anter", "bawa", "mengantar")) for k in kata):
        return False
    sisa = [k for k in kata if not k.startswith(("antar", "anter", "bawa", "mengantar")) and k not in ISI_KALIMAT]
    return not sisa


def jenis_perintah_pasti(teks_pengguna):
    """Navigasi hanya dari permintaan antar yang eksplisit, bukan sebutan nama."""
    teks=normalize(teks_pengguna)
    pertanyaan=("di mana", "dimana", "lokasi", "lokasinya", "ruang mana", "ruangan mana", "siapa", "apakah", "bisakah")
    if any(contains(teks, kata) for kata in pertanyaan):
        return "ask_location"
    perintah=("antar saya", "antarkan saya", "antar aku", "antarkan aku", "antar kami", "antarkan kami",
              "tolong antar", "tolong antarkan", "bawa saya", "bawa aku", "bawa kami", "tolong bawa",
              "kembali ke lobi", "balik ke lobi", "kembali ke lobby", "balik ke lobby")
    if any(contains(teks,kata) for kata in perintah) or teks.startswith(("antar ke ", "antarkan ke ")):
        return "navigate"
    if any(k in ("antar", "antarkan", "antarin", "bawa") for k in teks.split()) and not any(contains(teks, k) for k in ("jangan", "tidak usah", "nggak usah", "gak usah", "ga usah")):
        return "navigate"           # 'antar Pak Sus', 'Pak Sus antar'
    if any(contains(teks,kata) for kata in ("ruang", "ruangan", "ruangannya")):
        return "ask_location"
    return None


def ucapan_navigasi(nama_dosen, jurusan):
    """Sebut meja dosen (panggilan) lebih dulu, lalu ruang dosen jurusannya."""
    panggilan = next((row[2] for row in DOSEN if row[1] == nama_dosen), nama_dosen)
    return f"Baik, saya antar ke meja {panggilan} di ruang dosen {jurusan} ya. Yuk, ikuti saya."


def ringkas_ucapan(teks, max_kata=36):
    """Potong jawaban LLM yang kepanjangan di batas kalimat (suara diucapkan; sintesis di Jetson ~2x lebih lambat dari pemutaran)."""
    kalimat = re.split(r'(?<=[.!?])\s+', (teks or '').strip())
    out, n = [], 0
    for k in kalimat:
        w = len(k.split())
        if out and n + w > max_kata:
            break
        out.append(k)
        n += w
    return ' '.join(out) if out else (teks or '')


def validasi_hasil(teks_pengguna, hasil_llm, entitas_override=None, izin_antar=False):
    intent = hasil_llm.get("intent", "unknown")
    target_name = hasil_llm.get("target_name")
    reply = ringkas_ucapan(hasil_llm.get("reply") or "Maaf, saya belum memahami permintaan Anda.")

    entitas = entitas_override or deteksi_entitas_database(teks_pengguna)
    intent_pasti = "navigate" if izin_antar else jenis_perintah_pasti(teks_pengguna)   # izin_antar: pengguna sendiri baru saja meminta/menyetujui antar ke topik ini

    # Aturan lokal lebih dipercaya daripada tebakan model kecil.
    if entitas and intent_pasti:
        intent = intent_pasti
        target_name = entitas["display_name"]

    if intent in {"navigate", "return_lobby"} and (intent_pasti != "navigate" or not entitas):
        # Model tidak boleh memberikan izin gerak atau mengambil target lama dari memori.
        DIALOG_STATE.update(awaiting=None,candidate=None)
        if entitas:
            intent="ask_location"
            target_name=entitas["display_name"]
        else:
            return {"intent":"clarify", "reply":"Boleh. Mau saya antar ke mana? Sebut nama dosennya, atau pilih Teknik Komputer, Teknik Elektro, atau Lobi di layar ya.", "destination":None}

    if intent == "return_lobby":
        intent = "navigate"
        entitas = {
            "type": "room",
            "display_name": "Lobi",
            "nama_ruangan": "Lobi",
            "jurusan": "Umum",
            "waypoint": "wp_lobi",
        }
        target_name = "Lobi"

    if intent in {"navigate", "ask_location"}:
        if not entitas:
            resolved = deteksi_entitas_database(target_name or "")
            if resolved:
                entitas = resolved
            pencarian = None if resolved else cari_tujuan(target_name or teks_pengguna)
            if pencarian:
                entitas = {
                    "type": "room",
                    "display_name": target_name or pencarian["nama_ruangan"],
                    "nama_ruangan": pencarian["nama_ruangan"],
                    "jurusan": pencarian["jurusan"],
                    "waypoint": pencarian["waypoint"],
                }

        if not entitas:
            return {
                "intent": "unknown",
                "reply": "Maaf, tujuan itu belum ada di data saya. Saat ini saya bisa mengantar ke ruang dosen Teknik Komputer, ruang dosen Teknik Elektro, atau Lobi.",
                "destination": None,
            }

        nama_entitas = entitas["display_name"]
        nama_ruangan = entitas["nama_ruangan"]
        ulang = bool(DIALOG_STATE.get("offer_nama") == nama_entitas and time.monotonic() - DIALOG_STATE.get("offer_t", -1e9) <= KONFIRMASI_TTL_S)   # sudah ditawari antar ke dia barusan
        catat_topik(entitas)

        if intent == "ask_location":
            # Pertanyaan lokasi tidak menjalankan navigasi dan tidak memaksa menawarkan antar.
            if entitas["type"] == "lecturer":
                panggilan = next((row[2] for row in DOSEN if row[1] == nama_entitas), nama_entitas)
                reply = (f"Iya, {panggilan} di ruang dosen {entitas['jurusan']}. Mau saya antar sekarang? Cukup bilang 'antar' atau 'iya' ya." if ulang
                         else f"{panggilan} ada di ruang dosen {entitas['jurusan']} ya. Mau saya antar ke sana?")
                DIALOG_STATE.update(awaiting="confirm_navigate", confirm_t=time.monotonic(), offer_nama=nama_entitas, offer_t=time.monotonic())
            else:
                reply = f"Yang tercatat di data saya ada ruang {nama_ruangan}. Kalau mencari dosen tertentu, sebut saja namanya ya."
            destination = None
        else:
            if entitas["type"] == "lecturer":
                reply = ucapan_navigasi(nama_entitas, entitas["jurusan"])
            else:
                reply = f"Tentu, dengan senang hati. Saya akan mengantarkan Anda menuju {nama_ruangan}. Silakan ikuti saya."
            destination = {
                "target_name": nama_entitas,
                "nama_ruangan": nama_ruangan,
                "jurusan": entitas["jurusan"],
                "waypoint": entitas["waypoint"],
            }

        return {
            "intent": intent,
            "reply": reply,
            "target_name": nama_entitas,
            "destination": destination,
        }

    teks_norm = normalize(teks_pengguna)
    if intent == "cancel" and not any(contains(teks_norm, k) for k in KATA_BATAL):
        intent = "chat"  # tebakan LLM tidak boleh membatalkan perjalanan
    aman = jawaban_aman(teks_pengguna, hasil_llm.get("reply"))
    if intent in {"chat", "unknown", "clarify", "list_destinations", "cancel"}:
        if intent == "unknown" and aman:
            intent = "chat"
        reply = JAWABAN_BATAL if intent == "cancel" else (aman or variasi([JAWABAN_CADANGAN, *JAWABAN_CADANGAN_LAIN], terakhir_robot()))
    return {
        "intent": intent,
        "reply": reply,
        "destination": None,
    }


def bicara(teks):
    try:
        import supertonic_tts
        supertonic_tts.bicara(teks)
    except Exception as error:
        print(f"TTS tidak dapat diputar: {error}")


def daftar_nama_dosen():
    koneksi = sqlite3.connect(DB_PATH)
    rows = koneksi.execute(
        "SELECT nama_dosen FROM dosen WHERE aktif = 1 ORDER BY nama_dosen"
    ).fetchall()
    koneksi.close()
    return [row[0] for row in rows]

def daftar_tujuan_utama():
    koneksi = sqlite3.connect(DB_PATH)
    rows = koneksi.execute(
        """
        SELECT nama_ruangan
        FROM ruangan
        WHERE aktif = 1 AND waypoint != 'wp_lobi'
        ORDER BY id
        """
    ).fetchall()
    koneksi.close()
    return [row[0] for row in rows]


def gabungkan_nama(daftar):
    if not daftar:
        return ""
    if len(daftar) == 1:
        return daftar[0]
    return ", ".join(daftar[:-1]) + " dan " + daftar[-1]


def proses_dialog_lokal(teks_pengguna):
    """Mengelola pertanyaan klarifikasi sebelum meminta keputusan LLM."""
    teks_pengguna = perbaiki_kata_antar(teks_pengguna)
    teks = teks_pengguna.casefold().strip()
    entitas = deteksi_entitas_database(teks_pengguna)
    catat_topik(entitas)        # dosen/ruang yang baru disebut jadi topik obrolan

    # Tokoh kampus yang bukan dosen tujuan antar (bukan di database): jawab pasti, jangan dikaitkan ke dosen bernama mirip (Pak Yani).
    if "yanuar" in teks:
        DIALOG_STATE.update(awaiting=None, candidate=None)
        return {"intent": "chat", "reply": "Pak Yanuar adalah Direktur Utama Telkom University Surabaya. Saya belum punya data ruangannya, jadi belum bisa mengantar ke sana.", "destination": None}

    # Robot baru menawarkan antar ("Mau saya antar ke sana?"): jawaban pendek iya/tidak dipahami, tidak 'lupa' obrolan.
    if DIALOG_STATE.get("awaiting") == "confirm_navigate":
        topik = topik_valid(KONFIRMASI_TTL_S)
        kata = normalize(teks_pengguna).split()
        sisa = [k for k in kata if k not in YA_KATA and k not in TIDAK_KATA and k not in ISI_KALIMAT and not k.startswith(("antar", "anter", "bawa", "mengantar"))]
        if topik and kata and len(kata) <= 6 and not entitas and not sisa:      # ucapan hanya iya/tidak/antar: tanpa nama atau topik baru
            if any(k in TIDAK_KATA for k in kata):
                DIALOG_STATE.update(awaiting=None, candidate=None)
                return {"intent": "chat", "reply": "Baik, tidak masalah. Kalau nanti mau saya antar, kabari saja ya.", "destination": None}
            if any(k in YA_KATA for k in kata):
                DIALOG_STATE.update(awaiting=None, candidate=None)
                return validasi_hasil(teks_pengguna, {"intent": "navigate", "target_name": topik["display_name"]}, entitas_override=topik, izin_antar=True)

    # Pertanyaan tentang kemampuan/daftar tujuan bukan perintah navigasi.
    pertanyaan_tujuan = (
        "ruangan apa saja", "ruang apa saja", "bisa antar ke mana",
        "bisa antarkan ke mana", "bisa pergi ke mana", "tujuan apa saja",
        "daftar tujuan", "daftar ruangan", "pilihan ruangan", "ke mana saja",
        "kemana saja", "bisa ke mana", "bisa kemana",
    )
    if any(frasa in teks for frasa in pertanyaan_tujuan):
        tujuan = gabungkan_nama(daftar_tujuan_utama())
        return {
            "intent": "list_destinations",
            "reply": (
                f"Untuk sementara, saya bisa mengantarkan Anda ke {tujuan}. "
                "Saya juga bisa mengantarkan Anda kembali ke Lobi."
            ),
            "destination": None,
        }

    pertanyaan_fungsi = (
        "kamu bisa apa", "fungsi kamu", "kamu dirancang buat apa",
        "kamu ini dirancang buat apa", "tugas kamu apa", "kegunaan kamu",
    )
    if any(frasa in teks for frasa in pertanyaan_fungsi):
        return {
            "intent": "chat",
            "reply": (
                "Saya adalah robot pemandu kampus. Saya bisa menjawab informasi "
                "dosen dan ruangan, menerima perintah suara, serta membantu navigasi."
            ),
            "destination": None,
        }

    # Larangan tidak boleh berubah menjadi perintah navigasi.
    if any(frasa in teks for frasa in ("jangan antar", "jangan antarkan", "tidak usah antar", "ga usah antar", "gak usah antar", "nggak usah antar", "tidak perlu antar", "gak perlu antar", "ga perlu antar", "jangan bawa", "tidak usah bawa", "nggak usah bawa")):
        DIALOG_STATE["awaiting"] = None
        DIALOG_STATE["candidate"] = None
        return {
            "intent": "cancel",
            "reply": "Baik, tidak masalah. Saya tidak akan menjalankan navigasi. Silakan beri tahu saya jika membutuhkan bantuan lain.",
            "destination": None,
        }

    # Jika dua dosen disebut sekaligus, jangan memilih salah satu secara diam-diam.
    nama_disebut = [item["display_name"] for item in lecturer_matches(teks_pengguna, DB_PATH)]
    if len(nama_disebut) > 1:
        pilihan = gabungkan_nama(nama_disebut)
        return {
            "intent": "clarify",
            "reply": f"Anda menyebutkan {pilihan}. Nama dosen mana yang Anda maksud?",
            "destination": None,
        }

    teks_pendek = re.sub(r"[^\w\s]", "", teks).strip()
    if any(contains_word in teks for contains_word in ("batalkan", "batal navigasi", "berhenti navigasi")) or teks_pendek in {
            "batal", "tidak jadi", "gak jadi", "nggak jadi", "ga jadi", "stop", "berhenti", "stop robot", "berhenti dulu", "udahan"}:
        DIALOG_STATE.update(awaiting=None, candidate=None)
        return {"intent":"cancel", "reply":JAWABAN_BATAL, "destination":None}

    if any(k in teks for k in ("kamu siapa", "siapa kamu", "namamu siapa", "nama kamu siapa", "kamu itu siapa", "kenalan dong")):
        return {"intent": "chat", "reply": f"Halo, saya {NAMA}, robot pemandu Telkom University Surabaya. Saya bisa mengantar Anda ke meja dosen dan menjawab pertanyaan ringan tentang kampus.", "destination": None}
    if any(k in teks for k in ("lelucon", "joke", "jokes", "lawak", "pantun", "tebak-tebakan", "bikin ketawa")):
        return {"intent": "chat", "reply": random.choice(LELUCON), "destination": None}

    # "Antarkan saya" / "antar ke sana" tanpa nama: tujuannya dosen/ruang yang baru dibicarakan (bukan lupa ingatan).
    if not entitas and rujukan_antar_tanpa_nama(teks_pengguna):
        topik = topik_valid()
        if topik:
            DIALOG_STATE.update(awaiting=None, candidate=None)
            return validasi_hasil(teks_pengguna, {"intent": "navigate", "target_name": topik["display_name"]}, entitas_override=topik, izin_antar=True)

    explicit = jenis_perintah_pasti(teks_pengguna)
    if explicit:
        DIALOG_STATE.update(awaiting=None, candidate=None)
        if entitas:
            return validasi_hasil(teks_pengguna, {"intent":explicit, "target_name":entitas["display_name"]})
    if explicit == "navigate":  # 'siapa'/'di mana' tanpa nama dosen diteruskan ke obrolan, permintaan antar tanpa target tidak
        if rujukan_antar_tanpa_nama(teks_pengguna):   # tidak menyebut nama apa pun dan tidak ada topik: tanya tujuannya
            return {"intent":"clarify", "reply":"Boleh. Mau saya antar ke mana? Sebut nama dosennya, atau pilih Teknik Komputer, Teknik Elektro, atau Lobi di layar ya.", "destination":None}
        return {"intent":"unknown", "reply":"Maaf, nama itu belum ada di daftar saya. Coba sebut nama panggilannya, atau pilih dosennya di layar ya.", "destination":None}

    if entitas:
        DIALOG_STATE.update(awaiting=None,candidate=None)
        return validasi_hasil(teks_pengguna, {"intent":"ask_location", "target_name":entitas["display_name"]})

    # Hitungan, jam, hari, tanggal: dijawab lokal agar pasti benar dan cepat (tanpa menunggu model).
    if not entitas:
        umum = jawab_waktu(teks_pengguna) or jawab_hitungan(teks_pengguna) or jawab_realtime(teks_pengguna)
        if umum:
            DIALOG_STATE.update(awaiting=None, candidate=None)
            return {"intent": "chat", "reply": umum, "destination": None}

    # Percakapan ceria, hangat, dan bersemangat
    salam_ceria = f"Halo, saya {NAMA}, robot pemandu kampus. Ada ruang dosen atau tempat di kampus yang ingin Anda tuju?"
    salam = {
        "halo": salam_ceria,
        "hai": salam_ceria,
        "pagi": "Selamat pagi! Ada yang bisa saya bantu antarkan hari ini?",
        "selamat pagi": "Selamat pagi! Ada yang bisa saya bantu antarkan di kampus Telkom University?",
        "siang": "Selamat siang! Ada yang bisa saya bantu, misalnya mencari ruang dosen?",
        "selamat siang": "Selamat siang! Ada dosen yang ingin Anda temui siang ini?",
        "sore": "Selamat sore! Ada yang bisa saya bantu?",
        "selamat sore": "Selamat sore! Mau saya antar ke ruang dosen Teknik Komputer, Teknik Elektro, atau Lobi?",
        "malam": "Selamat malam! Ada yang bisa saya bantu?",
        "selamat malam": "Selamat malam! Ada yang bisa saya bantu carikan?",
    }
    if teks in salam:
        return {"intent": "chat", "reply": salam[teks], "destination": None}
    if teks in {"iya", "ya", "oke", "ok", "baik", "siap"}:
        return {"intent":"chat", "reply":"Siap. Kabari saya ya kalau ada tempat yang ingin Anda tuju.", "destination":None}
    if re.sub(r"[^\w\s]", "", teks).strip().startswith(("terima kasih", "makasih", "thanks", "thank you", "trims")):
        return {"intent": "chat", "reply": "Sama-sama. Kalau butuh bantuan lagi, panggil saya kapan saja ya.", "destination": None}
    if teks in {"siapa kamu", "kamu siapa", "kenalan dong", "nama kamu siapa"}:
        return {
            "intent": "chat",
            "reply": f"Halo, saya {NAMA}, robot pemandu Telkom University Surabaya. Saya bisa mengantar Anda ke meja dosen dan menjawab pertanyaan ringan tentang kampus.",
            "destination": None,
        }

    kata = re.sub(r"[^\w\s]", " ", teks).split()
    if not kata or all(k in GUMAMAN or len(k) <= 1 for k in kata):
        return {"intent": "clarify", "reply": variasi([JAWABAN_CADANGAN, *JAWABAN_CADANGAN_LAIN], terakhir_robot()), "destination": None}   # gumaman/ucapan terpotong: minta diulang, jangan dijawab ngawur

    DIALOG_STATE.update(awaiting=None,candidate=None)

    # Permintaan generik tanpa nama dosen harus diklarifikasi, bukan ditebak.
    permintaan_generik = (
        "ruangan dosen", "bertemu seseorang", "menemui seseorang",
        "ketemu seseorang", "mencari seseorang", "cari dosen",
        "mencari dosen", "bertemu dosen", "menemui dosen", "ketemu dosen",
    )

    if not entitas and any(frasa in teks for frasa in permintaan_generik):
        nama = gabungkan_nama(daftar_nama_dosen())
        DIALOG_STATE["awaiting"] = "lecturer_name"
        DIALOG_STATE["candidate"] = None
        tambahan = f" Dosen yang tersedia saat ini adalah {nama}." if nama else ""
        return {
            "intent": "clarify",
            "reply": f"Tentu, saya bisa membantu. Nama dosen siapa yang Anda maksud?{tambahan}",
            "destination": None,
        }

    return None


def proses_perintah(teks_pengguna, gunakan_suara=True):
    teks_pengguna = perbaiki_kata_antar(teks_pengguna)
    hasil = proses_dialog_lokal(teks_pengguna)

    if hasil is None:
        hasil_llm = panggil_ollama(teks_pengguna)
        hasil = validasi_hasil(teks_pengguna, hasil_llm)
        if hasil.get("intent") in ("chat", "unknown") and hasil.get("reply") and hasil["reply"] == terakhir_robot():
            # model mengulang jawaban sebelumnya: minta jawaban BERBEDA sekali; bila masih sama, pakai kalimat selingan
            try:
                lagi = validasi_hasil(teks_pengguna, panggil_ollama(teks_pengguna, ekstra="PENTING: jangan mengulang jawabanmu sebelumnya. Jawab dengan kalimat yang berbeda dan langsung ke inti.", temperatur=0.95))
                if lagi.get("reply") and lagi["reply"] != hasil["reply"]:
                    hasil = lagi
                else:
                    hasil = dict(hasil, reply=variasi([JAWABAN_CADANGAN, *JAWABAN_CADANGAN_LAIN], terakhir_robot()))
            except Exception:
                pass

    RIWAYAT.append({"role": "user", "content": teks_pengguna})
    RIWAYAT.append({"role": "assistant", "content": hasil["reply"]})
    del RIWAYAT[:-6]

    if gunakan_suara:
        bicara(hasil["reply"])

    return hasil


def main():
    if not DB_PATH.exists():
        print(f"ERROR: Database tidak ditemukan: {DB_PATH}")
        return

    print("=" * 58)
    print("ASISTEN LLM ROBOT PEMANDU")
    print("Ketik 'keluar' untuk berhenti dan 'reset' untuk hapus memori.")
    print("=" * 58)

    while True:
        teks = input("\nAnda: ").strip()

        if not teks:
            continue
        if teks.casefold() == "keluar":
            print("Program dihentikan.")
            break
        if teks.casefold() == "reset":
            RIWAYAT.clear()
            DIALOG_STATE["awaiting"] = None
            DIALOG_STATE["candidate"] = None
            print("Memori percakapan telah dihapus.")
            continue

        try:
            hasil = proses_perintah(teks)
        except Exception as error:
            print(f"ERROR: {error}")
            continue

        print(f"Robot: {hasil['reply']}")
        print(f"Intent: {hasil['intent']}")

        if hasil["destination"]:
            tujuan = hasil["destination"]
            print(f"Tujuan: {tujuan['nama_ruangan']}")
            print(f"Waypoint: {tujuan['waypoint']}")


if __name__ == "__main__":
    main()
