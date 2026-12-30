"""Tes offline: tidak perlu Ollama, Whisper, Piper atau mikrofon."""
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'src'))
from lecturer_registry import DOSEN, ensure_registry
ensure_registry(ROOT/'database/robot.db')
import llm_robot as llm

class IntentTests(unittest.TestCase):
    def setUp(self):
        llm.DIALOG_STATE.update(awaiting=None,candidate=None)
        llm.RIWAYAT.clear()
        self.original=llm.panggil_ollama
        llm.panggil_ollama=lambda _: (_ for _ in ()).throw(AssertionError('Intent pasti tidak perlu LLM'))
    def tearDown(self):llm.panggil_ollama=self.original
    def test_all_names_aliases(self):
        for key,name,nick,extras in DOSEN:
            for alias in [name,nick,*extras]:
                for text,intent in [('Antarkan saya ke '+alias,'navigate'),(alias+' di mana?','ask_location')]:
                    with self.subTest(text=text):
                        result=llm.proses_perintah(text,False)
                        self.assertEqual(result['intent'],intent)
                        self.assertEqual(result['target_name'],name)
                        if intent=='navigate':self.assertEqual(result['destination']['waypoint'], 'wp_komputer' if key=='computer' else 'wp_elektro')
                        else:self.assertIsNone(result['destination'])
    def test_ambiguous(self):
        self.assertEqual(llm.proses_perintah('Antar saya ke Pak Sus atau Pak Ubai',False)['intent'],'clarify')
    def test_information_is_not_consent(self):
        llm.DIALOG_STATE.update(awaiting=None,candidate=None,topic=None)
        result=llm.proses_perintah('iya',False)                       # 'iya' tanpa tawaran antar dari robot: bukan izin jalan
        self.assertNotEqual(result['intent'],'navigate');self.assertIsNone(result['destination'])
        r=llm.proses_perintah('bu orin',False);self.assertEqual(r['intent'],'ask_location');self.assertIsNone(r['destination'])   # informasi saja tidak menggerakkan robot
        llm.DIALOG_STATE['topic']['t']-=llm.KONFIRMASI_TTL_S+5     # tawaran sudah basi
        result=llm.proses_perintah('iya',False)
        self.assertNotEqual(result['intent'],'navigate');self.assertIsNone(result['destination'])
    def test_yes_after_robot_offer_is_consent(self):
        llm.DIALOG_STATE.update(awaiting=None,candidate=None,topic=None)
        self.assertEqual(llm.proses_perintah('bu orin',False)['intent'],'ask_location')   # robot: '... Mau saya antar ke sana?'
        result=llm.proses_perintah('iya',False)
        self.assertEqual(result['intent'],'navigate');self.assertEqual(result['destination']['waypoint'],'wp_komputer');self.assertIn('Bu Orin',result['reply'])
    def test_boundaries(self):
        for text in ['susah','musik','kalian','berjalan','ronin','pengisian']:
            self.assertIsNone(llm.deteksi_entitas_database(text))
    def test_cancel_unknown(self):
        self.assertEqual(llm.proses_perintah('jangan antar saya ke Pak Isa',False)['intent'],'cancel')
        self.assertEqual(llm.proses_perintah('Antar saya ke Pak Tidakterdaftar',False)['intent'],'unknown')
    def test_chat_still_calls_llm(self):
        llm.panggil_ollama=lambda text:{'intent':'chat','reply':'Jawaban umum dari model.','target_name':None}
        self.assertEqual(llm.proses_perintah('jelaskan kecerdasan buatan',False)['intent'],'chat')
        prompt=llm.system_prompt()
        for row in DOSEN:
            self.assertIn(row[1],prompt)
            self.assertIn(row[2],prompt)

if __name__=='__main__':unittest.main(verbosity=2)
