"""Uji jalur navigasi NYATA dengan jembatan palsu (tidak ada ROS, tidak ada gerakan robot)."""
import json,os,sys,tempfile,threading,time,unittest
from pathlib import Path
os.environ['NAV_HEARTBEAT_TIMEOUT']='1.5';os.environ['NAV_ACCEPT_TIMEOUT']='2';os.environ['NAV_DEPART_PAUSE']='0.05';os.environ['NAV_RETRY_DELAY']='0.1'
os.environ.update(NAV_WAIT_STEP='0.2',NAV_CLEAR_SETTLE='0.05',NAV_WAIT_OPEN='3',NAV_GNG_PATIENCE='0.3',NAV_FALLBACK='1',NAV_RETRIES='2')
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'src'))
from v8_backend import Backend,NavFailed
from nav_controller import RosController,NavError,load_waypoints,map_bounds
from lecturer_registry import DOSEN
TMP=Path(tempfile.mkdtemp())
WP=TMP/'wp.json'
WP.write_text(json.dumps({'waypoints':{'wp_lobi':{'x':1.0,'y':1.0,'yaw':0.0},'wp_komputer':{'x':2.0,'y':2.5,'yaw':1.57},
                                       'wp_elektro':{'x':None,'y':None,'yaw':None}}}))
(TMP/'peta.pgm').write_bytes(b'P5\n# c\n100 80\n255\n'+b'\x00'*8000)
(TMP/'peta.yaml').write_text('image: peta.pgm\nresolution: 0.05\norigin: [-1.0, -1.0, 0]\n')  # x -1..4, y -1..3

def make(mode,**env):
    os.environ.update(FAKE_RESULT='succeeded',FAKE_AFTER='0.6',RETURN_TO_LOBBY='0',RETURN_AUTO_AFTER='999',RETURN_WAIT_MAX='999')  # setiap tes mulai dari bawaan (tidak bocor antar-tes)
    os.environ.update(FAKE_MODE=mode,FAKE_LOG=str(TMP/f'log_{mode}_{time.time()}.txt'),**env)
    b=Backend();b.controller.shutdown()
    b.controller=RosController([sys.executable,str(HERE/'fake_nav_bridge.py')],WP,str(TMP/'peta.yaml'))
    b.spoken=[];b._speak_unlocked=lambda t,e:b.spoken.append(t)
    deadline=time.time()+5
    while not b.controller.health()['bridge'] and time.time()<deadline:time.sleep(.05)
    return b
def until(b,status,timeout=5):
    d=time.time()+timeout
    while time.time()<d:
        s=b.nav_status()
        if s['status']==status:return s
        time.sleep(.05)
    raise AssertionError(f'status {status} tidak tercapai: {b.nav_status()}')

def goals():
    log=Path(os.environ['FAKE_LOG'])
    return [l for l in log.read_text().splitlines() if l.startswith('{')] if log.exists() else []

class RealNav(unittest.TestCase):
    def tearDown(self):
        getattr(self,'b',None) and self.b.controller.shutdown()
    def test_arrived_only_after_nav2_success(self):
        self.b=make('ok',FAKE_AFTER='0.8')
        self.assertEqual(self.b.navigate('lobby','Lobi')['status'],'preparing')  # bicara dulu, belum ada goal
        until(self.b,'navigating')
        time.sleep(.3);self.assertEqual(self.b.nav_status()['status'],'navigating')  # bukan timer 9 detik
        until(self.b,'arrived');time.sleep(.1)
        self.assertTrue(any('sampai' in t for t in self.b.spoken))
        log=Path(os.environ['FAKE_LOG']).read_text().splitlines()
        self.assertEqual(len(log),1);g=json.loads(log[0]);self.assertEqual((g['x'],g['y'],g['yaw']),(1.0,1.0,0.0))
    def test_goal_failed_reports_failed_not_arrived(self):
        self.b=make('ok',FAKE_AFTER='0.3',FAKE_RESULT='failed')
        self.b.navigate('lobby','Lobi');s=until(self.b,'failed');time.sleep(.1)
        self.assertFalse(any('sudah sampai' in t for t in self.b.spoken))
    def test_cancel_goes_to_controller(self):
        self.b=make('ok',FAKE_AFTER='30')
        self.b.navigate('lobby','Lobi');until(self.b,'navigating');r=self.b.cancel_nav()
        self.assertEqual(r['status'],'cancelled');time.sleep(.2)
        self.assertEqual(sum('batalkan' in t for t in self.b.spoken),1)  # tepat sekali
        self.assertEqual(self.b.nav_status()['status'],'cancelled')
    def test_speaks_first_then_departs(self):
        self.b=make('ok',FAKE_AFTER='30');talk=[]
        def slow(t,e):self.b.spoken.append(t);talk.append(time.time());time.sleep(0.8);talk.append(time.time())
        self.b._speak_unlocked=slow
        self.b.navigate('lobby','Lobi');time.sleep(0.4)
        self.assertEqual(self.b.nav_status()['status'],'preparing');self.assertEqual(goals(),[])  # masih bicara: robot diam
        until(self.b,'navigating');self.assertEqual(len(goals()),1)
        self.assertGreaterEqual(Path(os.environ['FAKE_LOG']).stat().st_mtime,talk[1]-0.05)       # goal setelah ucapan selesai
        self.assertIn('ikuti',self.b.spoken[0])
    def test_cancel_while_speaking_never_moves(self):
        self.b=make('ok',FAKE_AFTER='30')
        self.b._speak_unlocked=lambda t,e:(self.b.spoken.append(t),e.wait(1.0))
        self.b.navigate('lobby','Lobi');time.sleep(0.2)
        self.assertEqual(self.b.cancel_nav()['status'],'cancelled');time.sleep(1.5)
        self.assertEqual(goals(),[]);self.assertEqual(self.b.nav_status()['status'],'cancelled')
        self.assertTrue(any('batalkan' in t for t in self.b.spoken))
        self.b.navigate('lobby','Lobi');until(self.b,'navigating')                               # perjalanan berikutnya tetap bisa
    def test_cancel_unconfirmed_keeps_cancelling_and_retries(self):
        self.b=make('ignore_cancel',FAKE_AFTER='30')
        self.b.navigate('lobby','Lobi');until(self.b,'navigating');r=self.b.cancel_nav()
        self.assertEqual(r['status'],'cancelling')  # tidak pernah mengaku batal tanpa konfirmasi
        self.assertFalse(any('batalkan' in t for t in self.b.spoken))
    def test_duplicate_requests_single_goal(self):
        self.b=make('ok',FAKE_AFTER='30')
        a=self.b.navigate('lobby','Lobi');c=self.b.navigate('lobby','Lobi')
        self.assertEqual(a['id'],c['id']);until(self.b,'navigating');time.sleep(.2);self.assertEqual(len(goals()),1)
        self.assertEqual(self.b.navigate('lobby','Lobi')['id'],a['id'])
        with self.assertRaises(NavFailed):self.b.navigate('computer',DOSEN[0][1])
        time.sleep(.2);self.assertEqual(len(goals()),1)
    def test_voice_prestart_then_ui_call_is_idempotent(self):
        self.b=make('ok',FAKE_AFTER='30')
        res={'intent':'navigate','reply':'Oke saya antar','target_name':DOSEN[2][1],
             'destination':{'target_name':DOSEN[2][1],'waypoint':'wp_komputer'}}
        job={'_cancel':threading.Event()}
        out=self.b._start_voice_navigation(res,job);self.assertEqual(out['intent'],'navigate')
        r=self.b.navigate('computer',DOSEN[2][1],speak=False)  # panggilan UI menyusul
        self.assertEqual(r['status'],'preparing');time.sleep(.3);self.assertEqual(goals(),[])  # jawaban suara belum selesai
        self.b._release_voice_nav(job)                         # jawaban selesai diucapkan -> berangkat
        until(self.b,'navigating');time.sleep(.2);self.assertEqual(len(goals()),1)
    def test_voice_rejected_speaks_failure_not_follow_me(self):
        self.b=make('not_localized')
        res={'intent':'navigate','reply':'Oke saya antar','target_name':'Lobi','destination':{'target_name':'Lobi','waypoint':'wp_lobi'}}
        out=self.b._start_voice_navigation(res)
        self.assertEqual(out['intent'],'nav_failed');self.assertNotIn('antar',out['reply']);self.assertIsNone(out['destination'])
        self.assertIsNone(self.b.navigation)
    def test_rejections_never_report_navigating(self):
        for mode in ('no_nav2','not_localized','blocked','no_path'):        # ditolak saat pemeriksaan: robot tidak berjanji mengantar
            b=make(mode)
            try:
                with self.assertRaises(NavFailed):b.navigate('lobby','Lobi')
                time.sleep(.2)
                self.assertIsNone(b.navigation);self.assertFalse(any('ikuti saya' in t or 'antar' in t for t in b.spoken),b.spoken)  # alasan boleh diucapkan, janji antar tidak
            finally:b.controller.shutdown()
        b=make('nav_refuse')                                     # Nav2 menolak saat goal dikirim (jarang): gagal + alasan diucapkan
        try:
            b.navigate('lobby','Lobi');until(b,'failed');time.sleep(.2)
            self.assertIn('ditolak',b.spoken[-1])
        finally:b.controller.shutdown()
    def test_bridge_silent_times_out_and_cancels(self):
        self.b=make('silent')
        with self.assertRaises(NavFailed):self.b.navigate('lobby','Lobi')
        self.assertIsNone(self.b.navigation)
    def test_waypoint_without_coordinates_refused(self):
        self.b=make('ok')
        with self.assertRaises(NavFailed):self.b.navigate('electrical',DOSEN[7][1])
        self.assertIsNone(self.b.navigation)
    def test_out_of_map_refused(self):
        self.b=make('ok');c=self.b.controller
        bad=TMP/'bad.json';bad.write_text(json.dumps({'waypoints':{'wp_komputer':{'x':-20.4,'y':6.9,'yaw':1.57}}}))
        c.waypoints_path=bad
        with self.assertRaises(NavFailed):self.b.navigate('computer',DOSEN[0][1])
    def test_bridge_crash_marks_failed_and_recovers(self):
        self.b=make('crash')
        self.b.navigate('lobby','Lobi')  # jembatan mati tepat setelah 'accepted' -> gagal (tidak pernah dilaporkan tiba)
        until(self.b,'failed')
        d=time.time()+6
        log=Path(os.environ['FAKE_LOG'])
        while time.time()<d and not (self.b.controller.health()['bridge'] and log.exists() and 'cancel_all' in log.read_text()):time.sleep(.1)
        self.assertTrue(self.b.controller.health()['bridge'])  # jembatan dinyalakan ulang
        self.assertIn('cancel_all',log.read_text())            # goal yang mungkin masih jalan dibatalkan
    def test_heartbeat_loss_marks_failed(self):
        self.b=make('stall_hb',FAKE_AFTER='30')
        self.b.navigate('lobby','Lobi');until(self.b,'failed',8)
    def test_permisi_when_person_blocks_then_thanks(self):
        self.b=make('block_then_go',FAKE_AFTER='1.5')
        self.b.navigate('lobby','Lobi');until(self.b,'navigating');until(self.b,'arrived',6);time.sleep(.3)
        sp=self.b.spoken;i=next(k for k,t in enumerate(sp) if 'Permisi' in t)
        self.assertTrue(any('Terima kasih ya' in t for t in sp[i+1:]),sp)          # terima kasih setelah permisi
        self.assertTrue(any('sudah sampai' in t for t in sp),sp)
    def test_failure_midway_recovers_by_itself(self):
        self.b=make('fail_once',FAKE_AFTER='0.5')
        self.b.navigate('lobby','Lobi');until(self.b,'arrived',8);time.sleep(.2)
        self.assertEqual(len(goals()),2)                                            # dicoba ulang sekali
        self.assertTrue(any('coba jalan lain' in t for t in self.b.spoken));self.assertFalse(any('belum bisa sampai' in t for t in self.b.spoken))
    def test_failure_retries_then_gives_up_politely(self):
        self.b=make('ok',FAKE_AFTER='0.2',FAKE_RESULT='failed')
        self.b.navigate('lobby','Lobi');until(self.b,'failed',10);time.sleep(.3)
        self.assertEqual(len(goals()),3)                                            # 1 + 2 percobaan ulang
        self.assertEqual(sum('belum bisa sampai' in t for t in self.b.spoken),1)
    def test_cancel_during_retry_pause(self):
        os.environ['NAV_RETRY_DELAY']='1.0'
        try:
            self.b=make('fail_once',FAKE_AFTER='30')
            self.b.navigate('lobby','Lobi');d=time.time()+5
            while time.time()<d and self.b.nav_status()['status']!='starting' or len(goals())<1:time.sleep(.02)
            time.sleep(.3);self.b.cancel_nav();time.sleep(1.5)
            self.assertEqual(self.b.nav_status()['status'],'cancelled');self.assertEqual(len(goals()),1)  # tidak ada goal baru
            self.assertTrue(any('batalkan' in t for t in self.b.spoken))
        finally:os.environ['NAV_RETRY_DELAY']='0.1'
    def test_fallback_to_nav2_planner_when_gng_stuck(self):
        self.b=make('gng_fail_nav2_ok',FAKE_AFTER='0.5')
        self.b.navigate('lobby','Lobi');until(self.b,'arrived',10);time.sleep(.2)
        g=[json.loads(l) for l in goals()]
        self.assertEqual(len(g),2);self.assertIsNone(g[0].get('bt'));self.assertEqual(g[1].get('bt'),'nav2')   # DBL-GNG dulu, lalu cadangan
        self.b.navigate('lobby','Lobi');until(self.b,'arrived',6)
        self.assertIsNone(json.loads(goals()[-1]).get('bt'))                                                 # perjalanan berikutnya DBL-GNG lagi
    def test_no_fallback_when_disabled(self):
        os.environ['NAV_FALLBACK']='0'
        try:
            self.b=make('gng_fail_nav2_ok',FAKE_AFTER='0.5')
            self.b.navigate('lobby','Lobi');until(self.b,'failed',12);time.sleep(.2)
            self.assertEqual(len(goals()),1)
        finally:os.environ['NAV_FALLBACK']='1'
    def test_gng_failure_switches_to_nav2_immediately(self):
        self.b=make('fail_once',FAKE_AFTER='0.5')
        self.b.navigate('lobby','Lobi');until(self.b,'arrived',8);time.sleep(.2)
        g=[json.loads(l) for l in goals()]
        self.assertEqual([x.get('bt') for x in g],[None,'nav2'])   # DBL-GNG gagal -> langsung cadangan, tanpa menunggu 8 dtk
    def test_initial_gng_no_path_uses_nav2_planner(self):
        self.b=make('gng_blocked_nav2_ok',FAKE_AFTER='0.5')
        r=self.b.navigate('lobby','Lobi');self.assertEqual(r['status'],'preparing')       # tidak ditolak: cadangan tersedia
        until(self.b,'arrived',8);time.sleep(.2)
        self.assertEqual([json.loads(l).get('bt') for l in goals()],['nav2'])
        self.assertFalse(any('belum bisa saya lewati' in t for t in self.b.spoken))
    def test_initial_no_path_anywhere_still_refused(self):
        self.b=make('no_path')
        with self.assertRaises(NavFailed):self.b.navigate('lobby','Lobi')
        self.assertEqual(goals(),[])
    def test_stale_costmap_cleared_then_goes(self):
        self.b=make('stale_costmap',FAKE_AFTER='0.5')
        r=self.b.navigate('lobby','Lobi');self.assertEqual(r['status'],'preparing')       # tidak ditolak: dibersihkan lalu lolos
        until(self.b,'arrived',8);time.sleep(.2)
        self.assertIn('clear_costmaps',Path(os.environ['FAKE_LOG']).read_text())
        self.assertEqual(sum('jalannya sedang tertutup' in t for t in self.b.spoken),1)
        self.assertFalse(any('belum bisa saya lewati' in t for t in self.b.spoken))
        self.assertEqual([json.loads(l).get('bt') for l in goals()],[None])                # DBL-GNG, bukan cadangan
    def test_status_carries_pose_path_for_map(self):
        self.b=make('ok',FAKE_AFTER='30')
        self.b.navigate('lobby','Lobi');until(self.b,'navigating');time.sleep(.3)
        st=self.b.nav_status()
        self.assertEqual(st['pose'],{'x':1.0,'y':2.0,'yaw':0.5});self.assertEqual(st['path'],[[0,0],[1,1],[2,2]])
        self.assertEqual(st['goal_xy'],[1.0,1.0])                                      # titik Lobi dari waypoints uji
        self.b.cancel_nav()
    def _komputer(self,i=0):
        return [r[1] for r in DOSEN if r[0]=='computer'][i]
    def _arrive(self,**env):
        self.b=make('ok',**{'FAKE_AFTER':'0.4','RETURN_TO_LOBBY':'1',**env})
        self.b.navigate('computer',self._komputer());return until(self.b,'arrived')
    def test_asks_when_finished_and_waits_for_answer(self):
        s=self._arrive()
        self.assertEqual(s['finish'],'asking');self.assertGreater(s['auto_return_in'],900)
        time.sleep(.2)
        self.assertTrue(any('Apakah informasinya sudah jelas' in t for t in self.b.spoken))  # robot menanyakan pilihan di layar
        time.sleep(1.5);self.assertEqual(len(goals()),1)  # tidak pulang sendiri sebelum dijawab
    def test_yes_returns_to_lobby_quietly(self):
        self._arrive()
        r=self.b.finish_trip(True);self.assertTrue(r['return']);self.assertEqual(r['key'],'lobby')
        s=until(self.b,'arrived');self.assertTrue(s['return']);self.assertNotIn('finish',s)
        g=[json.loads(x) for x in goals()]
        self.assertEqual([(x['x'],x['y']) for x in g],[(2.0,2.5),(1.0,1.0)]);self.assertEqual(g[1]['yaw'],0.0)
        time.sleep(.3)
        self.assertEqual(sum('sudah sampai' in t for t in self.b.spoken),1)  # tiba di lobi: diam
        self.assertEqual(sum('kembali ke lobi dulu' in t for t in self.b.spoken),1)
        time.sleep(.6);self.assertEqual(len(goals()),2)
    def test_not_yet_waits_then_yes_returns(self):
        self._arrive()
        r=self.b.finish_trip(False);self.assertEqual(self.b.nav_status()['finish'],'waiting')
        time.sleep(.2);self.assertTrue(any('Ada lagi yang bisa saya bantu' in t for t in self.b.spoken))
        self.b.finish_trip(False)  # ketuk lagi: tetap menunggu, tidak berucap dua kali
        time.sleep(.2);self.assertEqual(sum('Ada lagi yang bisa saya bantu' in t for t in self.b.spoken),1)
        time.sleep(.8);self.assertEqual(len(goals()),1)
        self.b.finish_trip(True);until(self.b,'arrived');self.assertEqual(len(goals()),2)
    def test_double_tap_yes_single_goal(self):
        self._arrive(FAKE_AFTER='1.0')
        out=[]
        ts=[threading.Thread(target=lambda:out.append(self.b.finish_trip(True))) for _ in range(3)]
        [t.start() for t in ts];[t.join() for t in ts]
        self.assertEqual(len(out),3);time.sleep(.4);self.assertEqual(len(goals()),2)
    def test_auto_return_when_nobody_answers(self):
        s=self._arrive(RETURN_AUTO_AFTER='1.2')
        self.assertLessEqual(s['auto_return_in'],2)
        d=time.time()+6
        while len(goals())<2 and time.time()<d:time.sleep(.05)
        self.assertEqual(len(goals()),2);self.assertTrue(self.b.nav_status()['return'])
    def test_countdown_waits_until_robot_finished_speaking(self):
        self._arrive(RETURN_AUTO_AFTER='0.6')
        with self.b.lock:
            self.b.announcement={'kind':'arrival','status':'speaking','text':'x'}  # robot masih berbicara
        time.sleep(1.6);self.assertEqual(len(goals()),1)  # tidak berangkat selagi bicara
        self.assertGreaterEqual(self.b.nav_status()['auto_return_in'],1)
        with self.b.lock:
            self.b.announcement['status']='done'
        d=time.time()+5
        while len(goals())<2 and time.time()<d:time.sleep(.05)
        self.assertEqual(len(goals()),2)
    def test_arrival_speech_at_desk_points_to_nearest_desk(self):
        self._arrive();time.sleep(.2)
        txt=[t for t in self.b.spoken if 'sudah sampai' in t][0]
        self.assertIn('meja',txt);self.assertIn('tanya ke meja terdekat',txt);self.assertIn('Apakah informasinya sudah jelas',txt)
        self.assertNotIn('praktikum',' '.join(self.b.spoken).lower())
    def test_screen_touch_postpones_auto_return(self):
        self._arrive(RETURN_AUTO_AFTER='1.0')
        end=time.time()+2.2
        while time.time()<end:
            self.b.touch();time.sleep(.2)  # pengunjung masih aktif di layar
        self.assertEqual(len(goals()),1)
        d=time.time()+5
        while len(goals())<2 and time.time()<d:time.sleep(.05)
        self.assertEqual(len(goals()),2)  # setelah berhenti disentuh, hitung mundur habis -> pulang
    def test_not_yet_then_idle_returns_after_wait_max(self):
        self._arrive(RETURN_WAIT_MAX='1.0')
        self.b.finish_trip(False);time.sleep(.3);self.assertEqual(len(goals()),1)
        d=time.time()+5
        while len(goals())<2 and time.time()<d:time.sleep(.05)
        self.assertEqual(len(goals()),2);self.assertTrue(self.b.nav_status()['return'])
    def test_not_yet_then_new_trip_cancels_wait_return(self):
        self._arrive(RETURN_WAIT_MAX='1.2')
        self.b.finish_trip(False)
        self.b.navigate('computer',self._komputer(1));until(self.b,'arrived')  # pengunjung memilih tujuan lagi dari halaman awal
        self.b.finish_trip(True);until(self.b,'arrived')
        g=[json.loads(x) for x in goals()]
        self.assertEqual([(x['x'],x['y']) for x in g],[(2.0,2.5),(2.0,2.5),(1.0,1.0)])
    def test_return_failure_keeps_asking_without_loop(self):
        self._arrive(RETURN_AUTO_AFTER='0.5')
        real=self.b.navigate
        def refuse(*a,**k):raise NavFailed('Maaf, jalur menuju lobi sedang terhalang.')
        self.b.navigate=refuse
        time.sleep(1.5);s=self.b.nav_status()  # percobaan otomatis gagal sekali, tidak mengulang
        self.assertEqual(s['status'],'arrived');self.assertEqual(s['finish'],'asking');self.assertIn('terhalang',s['finish_error'])
        self.assertNotIn('auto_return_in',s)
        with self.assertRaises(ValueError):self.b.finish_trip(True)  # pengunjung mencoba lagi: ditolak dengan pesan
        self.b.navigate=real
        self.b.finish_trip(True);until(self.b,'arrived');self.assertEqual(len(goals()),2)  # sekarang berhasil
    def test_finish_rejected_when_nothing_to_finish(self):
        self.b=make('ok',RETURN_TO_LOBBY='1')
        with self.assertRaises(ValueError):self.b.finish_trip(True)  # belum ada perjalanan
        with self.assertRaises(ValueError):self.b.finish_trip(False)
        self.b.navigate('computer',self._komputer())
        with self.assertRaises(ValueError):self.b.finish_trip(True)  # masih menuju, belum tiba
    def test_feature_off_by_default(self):
        self.b=make('ok',FAKE_AFTER='0.3')
        self.b.navigate('computer',self._komputer());s=until(self.b,'arrived');time.sleep(.8)
        self.assertNotIn('finish',s);self.assertEqual(len(goals()),1)
        self.assertFalse(any('Apakah informasinya sudah jelas' in t for t in self.b.spoken))
        with self.assertRaises(ValueError):self.b.finish_trip(True)
    def test_lobby_trip_does_not_ask(self):
        self.b=make('ok',FAKE_AFTER='0.3',RETURN_TO_LOBBY='1')
        self.b.navigate('lobby','Lobi');s=until(self.b,'arrived');self.assertNotIn('finish',s)
    def test_no_return_after_failure(self):
        self.b=make('ok',FAKE_AFTER='0.3',FAKE_RESULT='failed',RETURN_TO_LOBBY='1',RETURN_AUTO_AFTER='0.3')
        self.b.navigate('computer',self._komputer());until(self.b,'failed');time.sleep(1.2)
        self.assertEqual(len(goals()),3)  # percobaan ulang saja (1+2), tidak pulang ke lobi
        self.assertTrue(all((json.loads(x)['x'],json.loads(x)['y'])==(2.0,2.5) for x in goals()))
    def test_new_trip_before_answer_cancels_auto_return(self):
        self._arrive(RETURN_AUTO_AFTER='1.5')
        self.b.navigate('computer',self._komputer(1));until(self.b,'arrived')
        d=time.time()+6
        while len(goals())<3 and time.time()<d:time.sleep(.05)
        time.sleep(.5)
        g=[json.loads(x) for x in goals()]
        self.assertEqual([(x['x'],x['y']) for x in g[:2]],[(2.0,2.5),(2.0,2.5)])
        self.assertEqual(len(g),3);self.assertEqual((g[2]['x'],g[2]['y']),(1.0,1.0))  # hanya satu pulang, sesudah perjalanan terakhir
    def test_interaction_locked_only_while_returning(self):
        self._arrive(FAKE_AFTER='1.0')
        self.assertFalse(self.b.interaction_locked())  # menunggu jawaban: layar boleh dipakai (overlay menanyakan)
        self.b.finish_trip(True)
        self.assertTrue(self.b.interaction_locked())
        until(self.b,'arrived');self.assertFalse(self.b.interaction_locked())
    def test_idle_screen_does_not_cancel_return_trip(self):
        self._arrive(FAKE_AFTER='1.0')
        self.b.finish_trip(True)
        self.assertEqual(self.b.cancel_nav(idle=True)['status'],'navigating' if self.b.nav_status()['status']=='navigating' else self.b.nav_status()['status'])
        time.sleep(.1);self.assertIn(self.b.nav_status()['status'],('preparing','starting','navigating'))
        until(self.b,'navigating',6)
        self.assertEqual(self.b.cancel_nav(idle=True)['status'],'navigating')  # layar kembali ke beranda: abaikan
        self.assertEqual(self.b.cancel_nav()['status'],'cancelled')  # pembatalan sengaja (mis. `robot batal`) tetap bekerja
    def test_bounds_parse(self):
        self.assertEqual(map_bounds(TMP/'peta.yaml'),(-1.0,-1.0,4.0,3.0))
        self.assertEqual(set(load_waypoints(WP)),{'wp_lobi','wp_komputer'})  # null diabaikan

if __name__=='__main__':unittest.main(verbosity=2)
