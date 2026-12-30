import re
from lecturer_registry import contains
import sqlite3
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "database" / "robot.db"


def bersihkan_teks(teks):
    """
    Mengubah teks menjadi huruf kecil dan menghapus tanda baca.
    """
    teks = teks.casefold()
    teks = re.sub(r"[^\w\s]", " ", teks)
    teks = re.sub(r"\s+", " ", teks)
    return teks.strip()


def cari_tujuan(teks_pengguna):
    """
    Mencari alias tujuan yang terdapat dalam teks pengguna.
    """
    teks_bersih = bersihkan_teks(teks_pengguna)

    koneksi = sqlite3.connect(DB_PATH)
    koneksi.row_factory = sqlite3.Row

    query = """
        SELECT
            alias_tujuan.alias,
            ruangan.id,
            ruangan.nama_ruangan,
            ruangan.jurusan,
            ruangan.waypoint
        FROM alias_tujuan
        JOIN ruangan
            ON alias_tujuan.ruangan_id = ruangan.id
        WHERE ruangan.aktif = 1
        ORDER BY LENGTH(alias_tujuan.alias) DESC
    """

    daftar_tujuan = koneksi.execute(query).fetchall()
    koneksi.close()

    for tujuan in daftar_tujuan:
        alias_bersih = bersihkan_teks(tujuan["alias"])

        if contains(teks_bersih, alias_bersih):
            return {
                "id": tujuan["id"],
                "alias": tujuan["alias"],
                "nama_ruangan": tujuan["nama_ruangan"],
                "jurusan": tujuan["jurusan"],
                "waypoint": tujuan["waypoint"],
            }

    return None


if __name__ == "__main__":
    daftar_pengujian = [
        "Antarkan saya ke ruang Teknik Elektro.",
        "Saya ingin bertemu Pak Rian.",
        "Tolong antar saya menemui Pak Yani.",
        "Saya mau ke Teknik Komputer.",
        "Tolong kembali ke lobi.",
        "Saya ingin pergi ke kantin.",
    ]

    for teks in daftar_pengujian:
        hasil = cari_tujuan(teks)

        print(f"\nInput: {teks}")

        if hasil:
            print(f"Tujuan: {hasil['nama_ruangan']}")
            print(f"Jurusan: {hasil['jurusan']}")
            print(f"Waypoint: {hasil['waypoint']}")
            print(f"Alias ditemukan: {hasil['alias']}")
        else:
            print("Tujuan tidak ditemukan.")
