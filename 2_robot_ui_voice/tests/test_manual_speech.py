import sys,time,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'src'))
from identity import NAMA
from v8_backend import Backend
from lecturer_registry import DOSEN

class ManualSpeechTests(unittest.TestCase):
    def setUp(self):
        self.b=Backend();self.spoken=[]
        self.b._speak_unlocked=lambda text,event:self.spoken.append(text)
    def wait(self):
        for _ in range(100):
            state=self.b.announcement
            if state and state['status'] in {'done','error','cancelled'}:return
            time.sleep(.01)
        self.fail('Ucapan tidak selesai')
    def test_all_lecturers(self):
        for key,name,nickname,_ in DOSEN:
            self.b.manual_selection('lecturer',key,name);self.wait()
            self.assertIn(name,self.spoken[-1]);self.assertIn(nickname,self.spoken[-1])
    def test_navigation_arrival_cancel(self):
        self.b.navigate('computer',DOSEN[0][1]);self.wait()
        self.assertIn('Pak Sus',self.spoken[-1])
        self.b.cancel_nav();self.wait();self.assertIn('batalkan',self.spoken[-1])
        self.b.navigate('electrical',DOSEN[8][1]);self.wait()
        for _ in range(200):  # robot berangkat setelah ucapan pengantaran selesai
            if self.b.nav_status()['status']=='navigating':break
            time.sleep(.01)
        self.b.controller.goals[self.b.navigation['goal_id']]['t']-=10  # simulasi 9 detik berlalu
        self.b.nav_status();self.wait();self.assertIn('sampai',self.spoken[-1])
        n=len(self.spoken)
        self.b.nav_status();self.b.nav_status();time.sleep(.03)
        self.assertEqual(len(self.spoken),n)
    def test_voice_navigation_no_duplicate(self):
        self.b.navigate('computer',DOSEN[4][1],speak=False)
        time.sleep(.03);self.assertEqual(self.spoken,[])
    def test_department_and_lobby(self):
        for key in ['computer','electrical','lobby']:
            self.b.manual_selection('department',key);self.wait()
        self.assertIn('Lobi',self.spoken[-1])
        self.b.navigate('lobby','Lobi');self.wait();self.assertIn('Lobi',self.spoken[-1])
    def test_latest_click_interrupts_old_speech(self):
        started=[]
        def fake(text,event):
            started.append(text)
            if text=='ucapan pertama':event.wait(1)
        self.b._speak_unlocked=fake
        self.b.announce('ucapan pertama')
        for _ in range(100):
            if started:break
            time.sleep(.01)
        first=self.b.announcement_event
        self.b.announce('ucapan kedua');self.wait()
        self.assertTrue(first.is_set());self.assertEqual(started[-1],'ucapan kedua')
    def test_invalid_selection(self):
        with self.assertRaises(ValueError):self.b.manual_selection('lecturer','computer',DOSEN[8][1])
    def test_robot_touch_greeting(self):
        self.b.manual_selection('robot_touch');self.wait()
        self.assertIn(NAMA,self.spoken[-1])
        self.assertIn('robot pemandu',self.spoken[-1])

    def test_wording_has_no_praktikum_and_uses_robot_name(self):
        for kind,key,name in [('welcome',None,None),('destinations',None,None),('talk',None,None),('department','computer',None),
                              ('department','electrical',None),('department','lobby',None),('robot_touch',None,None)]:
            self.b.announcement=None;self.b.manual_selection(kind,key,name);self.wait()
            self.assertNotIn('praktikum',self.spoken[-1].lower());self.assertNotIn('cleo',self.spoken[-1].lower())
        self.b.announcement=None;self.b.manual_selection('lecturer','computer',DOSEN[0][1]);self.wait()
        self.assertIn('meja',self.spoken[-1])

    def test_voice_ready_and_streak_for_hands_free_listening(self):
        self.assertTrue(self.b.voice_ready()['ready'])
        self.b.manual_selection('talk');self.wait()
        self.assertEqual(self.b.voice_ready()['streak'],0)
        self.assertIn('mendengarkan',self.spoken[-1])           # kalimatnya tidak lagi menyuruh menekan mikrofon
        self.assertNotIn('Tekan',self.spoken[-1])
        for _ in range(2):                                      # dua ronde tanpa ucapan terdengar
            job=self.b.start('   ')
            for _ in range(100):
                st=self.b.get_job(job['id'])
                if st.get('done'):break
                time.sleep(.05)
            self.assertEqual(st['phase'],'cancelled')   # tidak ada ucapan: tenang, tanpa pesan galat
        self.assertEqual(self.b.voice_ready()['streak'],2)      # layar berhenti mendengarkan otomatis
        self.b.manual_selection('talk');self.wait()
        self.assertEqual(self.b.voice_ready()['streak'],0)      # masuk Berbicara lagi: mulai otomatis lagi
    def test_voice_not_ready_while_robot_speaks(self):
        self.b.announcement={'kind':'manual','status':'speaking','text':'x'}
        self.assertFalse(self.b.voice_ready()['ready'])
        self.b.announcement['status']='done'
        self.assertTrue(self.b.voice_ready()['ready'])

if __name__=='__main__':unittest.main(verbosity=2)
