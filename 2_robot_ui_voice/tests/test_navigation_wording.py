import sys,time,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'src'))
from lecturer_registry import DOSEN,ensure_registry
from v8_backend import Backend
import llm_robot as llm

class NavigationWordingTests(unittest.TestCase):
    def test_voice_and_manual_match(self):
        backend=Backend()
        backend._speak_unlocked=lambda text,event:None
        for key,name,nickname,_ in DOSEN:
            jurusan='Teknik Komputer' if key=='computer' else 'Teknik Elektro'
            expected=f'Baik, saya antar ke meja {nickname} di ruang dosen {jurusan} ya. Yuk, ikuti saya.'
            llm.DIALOG_STATE.update(awaiting=None,candidate=None)
            result=llm.proses_perintah('Antarkan saya ke '+nickname,False)
            self.assertEqual(result['reply'],expected)
            self.assertEqual(result['destination']['target_name'],name)
            backend.navigate(key,name)
            self.assertEqual(backend.announcement['text'],expected)
            for _ in range(100):
                if backend.announcement['status']=='done':break
                time.sleep(.005)
            backend.cancel_nav()  # goal ganda ditolak; selesaikan dulu sebelum dosen berikutnya
    def test_explicit_followup_uses_nickname(self):
        llm.DIALOG_STATE.update(awaiting=None,candidate=None)
        llm.proses_perintah('pak sus',False)
        result=llm.proses_perintah('antarkan saya ke pak sus',False)
        self.assertEqual(result['reply'],'Baik, saya antar ke meja Pak Sus di ruang dosen Teknik Komputer ya. Yuk, ikuti saya.')

if __name__=='__main__':unittest.main(verbosity=2)
