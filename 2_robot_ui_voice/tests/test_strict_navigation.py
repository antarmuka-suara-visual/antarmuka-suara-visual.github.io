import unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'src'))
import llm_robot as l
from lecturer_registry import DOSEN,ensure_registry
ensure_registry(Path(__file__).resolve().parent.parent/'database/robot.db')

class StrictNavigationTests(unittest.TestCase):
 def setUp(self):
  l.DIALOG_STATE.update(awaiting=None,candidate=None)
  self.original=l.panggil_ollama
  l.panggil_ollama=lambda _:(_ for _ in ()).throw(AssertionError('Known target must be local'))
 def tearDown(self):l.panggil_ollama=self.original
 def test_information_only_all_lecturers(self):
  for key,name,nick,_ in DOSEN:
   for text in [nick,'Ruangan '+nick,'Ruangan '+nick+' di mana?', 'Siapa '+nick, 'Siapa itu '+nick, 'Saya ingin bertemu '+nick,'Saya mau ke '+nick]:
    with self.subTest(text=text):
     r=l.proses_perintah(text,False)
     self.assertEqual(r['intent'],'ask_location')
     self.assertIsNone(r['destination'])
     self.assertNotIn('ingin saya antar',r['reply'])
     self.assertIn('Teknik Komputer' if key=='computer' else 'Teknik Elektro',r['reply'])
     self.assertIsNone(l.DIALOG_STATE['candidate'])
 def test_explicit_requests_all_lecturers(self):
  for key,name,nick,_ in DOSEN:
   for text in ['Antarkan saya ke '+nick,'Antar saya ke '+nick,'Tolong antar saya menemui '+nick,'Bawa saya ke '+nick,'Antarkan saya ke ruangan '+nick]:
    with self.subTest(text=text):
     r=l.proses_perintah(text,False)
     self.assertEqual(r['intent'],'navigate')
     self.assertEqual(r['destination']['target_name'],name)
     self.assertEqual(r['destination']['waypoint'],'wp_komputer' if key=='computer' else 'wp_elektro')
 def test_no_navigation_from_yes_or_model(self):
  l.DIALOG_STATE.update(awaiting=None,candidate=None,topic=None)
  self.assertIsNone(l.proses_perintah('iya',False)['destination'])                # tanpa tawaran robot: 'iya' bukan izin
  l.proses_perintah('siapa pak sus',False)
  l.DIALOG_STATE['topic']['t']-=l.KONFIRMASI_TTL_S+5                              # tawaran antar sudah basi
  self.assertIsNone(l.proses_perintah('iya',False)['destination'])
  for intent in ['navigate','return_lobby']:
   for text in ['halo','pak sus','ruangan pak sus di mana','siapa bu orin']:
    r=l.validasi_hasil(text,{'intent':intent,'target_name':DOSEN[0][1],'reply':'Saya antar sekarang.'})
    self.assertIsNone(r['destination'],(text,r))
 def test_negations_and_lobby(self):
  for text in ['jangan antarkan saya ke pak sus','jangan bawa saya ke bu orin','tidak usah antar saya ke pak al']:
   self.assertEqual(l.proses_perintah(text,False)['intent'],'cancel')
  self.assertIsNone(l.proses_perintah('lobi di mana',False)['destination'])
  self.assertEqual(l.proses_perintah('antarkan saya ke lobi',False)['destination']['waypoint'],'wp_lobi')
  self.assertEqual(l.proses_perintah('kembali ke lobi',False)['destination']['waypoint'],'wp_lobi')
 def test_unknown_and_multiple_targets(self):
  self.assertIsNone(l.proses_perintah('antarkan saya ke Pak TidakTerdaftar',False)['destination'])
  self.assertIsNone(l.proses_perintah('ruangan pak sus dan bu orin',False)['destination'])

if __name__=='__main__':unittest.main(verbosity=2)
