"""Gaya natural tidak boleh melonggarkan aturan: tebakan LLM tidak menggerakkan/membatalkan, tidak mengarang dosen."""
import os,sys,time,unittest
from pathlib import Path
os.environ.update(LLM_WARMUP="0",TTS_DISABLED="1")
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/"src"))
import llm_robot as llm
from v8_backend import Backend
from lecturer_registry import DOSEN

class Natural(unittest.TestCase):
    def setUp(self):
        llm.DIALOG_STATE.update(awaiting=None,candidate=None);llm.RIWAYAT.clear();self.orig=llm.panggil_ollama
    def tearDown(self):llm.panggil_ollama=self.orig
    def model(self,**r):llm.panggil_ollama=lambda _:r
    def test_llm_cancel_guess_ignored(self):
        self.model(intent="cancel",reply="Sama-sama, Kak!",target_name=None)
        r=llm.proses_perintah("wah robotnya lucu sekali",False)
        self.assertEqual(r["intent"],"chat");self.assertEqual(r["reply"],"Sama-sama, Kak!")
    def test_thanks_local_not_cancel(self):
        llm.panggil_ollama=lambda _:self.fail("tidak perlu LLM")
        for t in ["Terima kasih ya robot","makasih banyak!","Thanks"]:
            self.assertEqual(llm.proses_perintah(t,False)["intent"],"chat")
    def test_unsafe_promises_replaced(self):
        self.model(intent="chat",reply="Yuk ikuti saya, saya antar sekarang!",target_name=None)
        r=llm.proses_perintah("bosan nih",False)
        self.assertNotIn("antar",r["reply"]);self.assertIsNone(r["destination"])
    def test_invented_lecturer_replaced(self):
        self.model(intent="chat",reply="Mata kuliah itu diajar Pak Budi.",target_name=None)
        self.assertNotIn("Budi",llm.proses_perintah("siapa yang ngajar kalkulus",False)["reply"])
        self.model(intent="chat",reply="Coba tanya Pak Sus, Kak.",target_name=None)
        self.assertNotIn("Pak Sus",llm.proses_perintah("saya bingung soal kuliah",False)["reply"])
    def test_natural_chat_kept(self):
        self.model(intent="unknown",reply="Wah, selamat datang mahasiswa baru, Kak!",target_name=None)
        r=llm.proses_perintah("saya mahasiswa baru bingung mau ke mana",False)
        self.assertEqual(r["intent"],"chat");self.assertIn("selamat datang",r["reply"])
    def test_who_are_you_reaches_chat(self):
        self.model(intent="chat",reply="Aku robot pemandu, Kak!",target_name=None)
        self.assertEqual(llm.proses_perintah("Halo robot, kamu siapa?",False)["intent"],"chat")
    def test_llm_navigate_without_request_no_move(self):
        self.model(intent="navigate",reply="Saya antar.",target_name=DOSEN[0][1])
        r=llm.proses_perintah("hari ini cerah ya",False)
        self.assertIsNone(r["destination"]);self.assertNotEqual(r["intent"],"navigate")
    def test_voice_cancel_stops_navigation_once(self):
        b=Backend();spoken=[];b._speak_unlocked=lambda t,e:spoken.append(t)
        b.navigate("lobby","Lobi",speak=False)
        job=b.start("batal")
        for _ in range(200):
            if b.get_job(job["id"])["done"]:break
            time.sleep(.02)
        self.assertEqual(b.nav_status()["status"],"cancelled")
        self.assertEqual(sum("batal" in t for t in spoken),1,spoken)  # tidak dibacakan dua kali
    def test_sentences(self):
        self.assertEqual(len(Backend._sentences("Dr. Isa Hafidz, ST., MT. ada di ruang Teknik Elektro, Kak.")),1)

if __name__=="__main__":unittest.main(verbosity=2)
