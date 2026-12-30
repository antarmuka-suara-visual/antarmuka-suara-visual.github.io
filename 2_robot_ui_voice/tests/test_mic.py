"""Uji mikrofon: pemilihan sumber, peredam derau, dan perekaman satu ucapan dengan VAD (tanpa perangkat keras)."""
import os,sys,threading,time,unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'src'))
import mic
from mic import FRAME,RATE

SRC_BRIO='alsa_input.usb-046d_Logitech_BRIO_53DC789B-03.analog-stereo'
SRC_AB='alsa_input.usb-Generic_AB13X_USB_Audio_20210726905926-00.analog-stereo'
SRC_APE='alsa_input.platform-sound.analog-stereo'

class FakePactl:
    """Meniru pactl: daftar sumber + modul; mencatat perintah."""
    def __init__(self,sources,modules=(),load_ok=True):
        self.sources=list(sources);self.modules=list(modules);self.calls=[];self.load_ok=load_ok
    def __call__(self,cmd,**kw):
        a=cmd[1:];self.calls.append(a)
        class R:returncode=0;stdout='';stderr=''
        r=R()
        if a[:3]==['list','short','sources']:r.stdout='\n'.join(f'{i}\t{s}\tmodule-alsa-card.c\ts16le 2ch 48000Hz\tSUSPENDED' for i,s in enumerate(self.sources))
        elif a[:3]==['list','short','modules']:r.stdout='\n'.join(self.modules)
        elif a[0]=='load-module':
            if self.load_ok:
                r.stdout='77';self.sources.append(mic.DENOISE_SOURCE)
                self.modules.append('77\tmodule-echo-cancel\t'+' '.join(a[2:]))
            else:r.returncode=1;r.stdout='Failure: Module initialization failed'
        elif a[0]=='unload-module':
            self.modules=[m for m in self.modules if not m.startswith(a[1]+'\t')]
            if mic.DENOISE_SOURCE in self.sources:self.sources.remove(mic.DENOISE_SOURCE)
        return r

class PrepareTests(unittest.TestCase):
    def test_prefers_brio_and_loads_denoise(self):
        p=FakePactl([SRC_APE,SRC_BRIO,SRC_AB]);src,info=mic.prepare_source({'MIC_PREFER':'brio'},run=p)
        self.assertEqual(src,mic.DENOISE_SOURCE);self.assertIn('WebRTC',info)
        load=[c for c in p.calls if c[0]=='load-module'][0];self.assertIn(f'source_master={SRC_BRIO}',load);self.assertIn('aec_method=webrtc',load)
        self.assertTrue(any('noise_suppression=1' in x for x in load))
    def test_default_source_follows_selected_mic_for_browser(self):
        p=FakePactl([SRC_BRIO]);mic.prepare_source({},run=p)
        self.assertIn(['set-default-source',mic.DENOISE_SOURCE],p.calls)       # animasi gelombang di browser memakai mikrofon yang sama
        p2=FakePactl([SRC_BRIO]);mic.prepare_source({'MIC_DENOISE':'0'},run=p2);self.assertIn(['set-default-source',SRC_BRIO],p2.calls)
    def test_reuses_loaded_module_no_second_load(self):
        p=FakePactl([SRC_BRIO]);mic.prepare_source({},run=p);n=sum(c[0]=='load-module' for c in p.calls)
        mic.prepare_source({},run=p);self.assertEqual(sum(c[0]=='load-module' for c in p.calls),n)
    def test_stale_module_reloaded_for_new_master(self):
        p=FakePactl([SRC_AB,mic.DENOISE_SOURCE],modules=[f'5\tmodule-echo-cancel\tsource_master={SRC_BRIO} source_name={mic.DENOISE_SOURCE}'])
        src,_=mic.prepare_source({'MIC_PREFER':'ab13x'},run=p)
        self.assertEqual(src,mic.DENOISE_SOURCE);self.assertTrue(any(c[0]=='unload-module' for c in p.calls))
        self.assertTrue(any(c[0]=='load-module' and f'source_master={SRC_AB}' in c for c in p.calls))
    def test_denoise_off_uses_raw_mic(self):
        p=FakePactl([SRC_BRIO]);src,_=mic.prepare_source({'MIC_DENOISE':'0'},run=p);self.assertEqual(src,SRC_BRIO)
        self.assertFalse(any(c[0]=='load-module' for c in p.calls))
    def test_denoise_failure_falls_back_to_raw(self):
        p=FakePactl([SRC_BRIO],load_ok=False);src,info=mic.prepare_source({},run=p);self.assertEqual(src,SRC_BRIO);self.assertIn('gagal',info)
    def test_falls_back_to_other_usb_when_brio_missing(self):
        p=FakePactl([SRC_APE,SRC_AB]);src,_=mic.prepare_source({'MIC_DENOISE':'0','MIC_PREFER':'brio'},run=p);self.assertEqual(src,SRC_AB)
    def test_no_usb_mic_uses_default(self):
        p=FakePactl([SRC_APE]);src,info=mic.prepare_source({},run=p);self.assertIsNone(src);self.assertIn('default',info)
    def test_choose_master_ignores_monitor_and_denoise(self):
        self.assertEqual(mic.choose_master([mic.DENOISE_SOURCE,SRC_AB],'brio'),SRC_AB)

class FakeStream:
    def __init__(self,cb):self.cb=cb;self.alive=True;self.closed=False
    def close(self):self.alive=False;self.closed=True
class Feeder:
    """Opener palsu; frames didorong dari uji."""
    def __init__(self):self.streams=[]
    def __call__(self,cb,source):
        s=FakeStream(cb);self.streams.append(s);return s

def tone(sec,amp,f=300):
    t=np.arange(int(sec*RATE))/RATE;return (amp*np.sin(2*np.pi*f*t)).astype(np.float32)
def frames(sig):
    n=len(sig)//FRAME*FRAME;return [sig[i:i+FRAME] for i in range(0,n,FRAME)]

class ListenerTests(unittest.TestCase):
    def mk(self):
        self.feed=Feeder();L=mic.Listener(opener=self.feed,prepare=lambda:('x','uji'),env={'MIC_IDLE_CLOSE':'0'});return L
    def run_record(self,L,sig,stop=None,cancel=None,pace=0.002,**kw):
        """Jalankan record() di thread; dorong sinyal ke stream palsu."""
        out={};stop=stop or threading.Event();cancel=cancel or threading.Event()
        def go():
            try:out['audio']=L.record(stop,cancel,**kw)
            except Exception as exc:out['exc']=exc
        t=threading.Thread(target=go);t.start()
        for _ in range(100):
            if self.feed.streams:break
            time.sleep(.01)
        time.sleep(.35)   # record() selesai membuka & mengosongkan antrean
        cb=self.feed.streams[0].cb
        for f in frames(sig):
            cb(f)
            if pace:time.sleep(pace)
        t.join(8);self.assertFalse(t.is_alive(),'record() menggantung');return out
    def test_speech_between_silence_is_cut_after_hangover(self):
        L=self.mk();sig=np.concatenate([tone(.6,.002),tone(1.2,.12),tone(2.0,.002)])
        out=self.run_record(L,sig,hang_s=.5)
        a=out['audio'];sec=len(a)/RATE
        self.assertGreater(sec,1.2+.2);self.assertLess(sec,1.2+.4+.5+.3)   # seluruh ucapan + pra-rekam + sedikit ekor (ekor hening dipangkas), tidak sampai habis sinyal
        self.assertGreater(float(np.abs(a).max()),.1)
    def test_short_click_is_ignored_and_waiting_continues(self):
        L=self.mk();sig=np.concatenate([tone(.5,.002),tone(.12,.3),tone(1.0,.002),tone(1.0,.12),tone(2.0,.002)])   # klik 0,12 dtk lalu ucapan sungguhan
        out=self.run_record(L,sig,hang_s=.4,no_speech_s=6.0)
        a=out['audio'];sec=len(a)/RATE;self.assertGreater(sec,.9);self.assertLess(sec,2.4)   # hanya ucapan, bukan klik + diam di antaranya
    def test_click_only_ends_with_nospeech_not_hang(self):
        L=self.mk();sig=np.concatenate([tone(.5,.002),tone(.12,.3),tone(3.0,.002)])
        out=self.run_record(L,sig,hang_s=.4,no_speech_s=2.0);self.assertIsInstance(out.get('exc'),mic.NoSpeech)
    def test_long_utterance_not_cut_by_rising_reference(self):
        L=self.mk();sig=np.concatenate([tone(2.0,.002),tone(5.0,.12),tone(2.0,.002)])   # 5 dtk bicara terus di ruang tenang
        out=self.run_record(L,sig,hang_s=.5,max_s=8.0);self.assertNotIn('exc',out,out.get('exc'))
        self.assertGreater(len(out['audio'])/RATE,4.9)              # seluruh ucapan terekam, tidak terpotong di tengah
    def test_utterance_ends_in_babble_relative_to_speaker_level(self):
        L=self.mk();babble=lambda sec:tone(sec,.08)       # keramaian terus-menerus (rms .057) di atas ambang akhir lama
        sig=np.concatenate([tone(4.0,.04),tone(1.5,.35),babble(4.0)])   # 4 dtk keramaian dulu: acuan mengikuti keramaian (rms .028)
        out=self.run_record(L,sig,hang_s=.5,max_s=8.0,no_speech_s=9.0);self.assertNotIn('exc',out,out.get('exc'))
        self.assertLess(len(out['audio'])/RATE,3.2)            # berakhir sesudah ucapan, tidak jalan terus sampai batas 8 dtk
    def test_non_dominant_capped_audio_discarded_as_other_people(self):
        L=self.mk();L.noise.ref=0.04
        out=self.run_record(L,tone(10.0,.14),max_s=2.0);self.assertIsInstance(out.get('exc'),mic.NoSpeech)   # 8 dtk tanpa jeda & tak lebih keras 3x keramaian
    def test_close_speaker_passes_dominance_in_crowd(self):
        L=self.mk();L.noise.ref=0.02
        out=self.run_record(L,np.concatenate([tone(.6,.04),tone(1.2,.35),tone(1.5,.04)]),hang_s=.5);self.assertNotIn('exc',out,out.get('exc'))
    def test_other_talkers_rejected_but_close_speaker_accepted(self):
        rng=np.random.default_rng(9)
        def room():   # latar: dengung + orang lain berbicara sesekali (r ~ .03 selama ~15% waktu)
            x=tone(12.0,.014)
            for s in range(0,int(12*RATE),int(2.5*RATE)):x[s:s+int(.4*RATE)]+=tone(.4,.03)[:len(x[s:s+int(.4*RATE)])]
            return x
        def run(level):
            L=self.mk();self.feed.streams.clear()
            sig=np.concatenate([room(),tone(1.2,level),tone(2.0,.014)])
            return self.run_record(L,sig,hang_s=.5,no_speech_s=14.0,max_s=8.0)
        far=run(.05);near=run(.35)       # orang lain (rms .035 < batas .045) vs penutur dekat jauh lebih keras
        self.assertIsInstance(far.get('exc'),mic.NoSpeech)
        self.assertNotIn('exc',near,near.get('exc'))
    def test_keeps_listening_after_rejecting_background_talker(self):
        L=self.mk();sig=np.concatenate([tone(1.0,.002),tone(1.0,.05),tone(1.5,.002),tone(1.2,.35),tone(2.0,.002)])   # orang jauh dulu, lalu penutur dekat
        out=self.run_record(L,sig,hang_s=.5,no_speech_s=9.0);self.assertNotIn('exc',out,out.get('exc'))
        self.assertGreater(float(np.abs(out['audio']).max()),.3)    # yang dikembalikan penutur dekat, bukan suara jauh
    def test_only_silence_raises_nospeech(self):
        L=self.mk();out=self.run_record(L,tone(3.0,.002),no_speech_s=1.0)
        self.assertIsInstance(out.get('exc'),mic.NoSpeech)
    def test_steady_noise_does_not_trigger(self):
        L=self.mk();rng=np.random.default_rng(0);noise=(rng.normal(0,.01,int(3*RATE))).astype(np.float32)
        out=self.run_record(L,noise,no_speech_s=1.5);self.assertIsInstance(out.get('exc'),mic.NoSpeech)
    def test_long_speech_capped_at_max(self):
        L=self.mk();out=self.run_record(L,tone(6.0,.12),max_s=2.0,pace=.002)
        self.assertLessEqual(len(out['audio'])/RATE,2.0+.05);self.assertGreater(len(out['audio'])/RATE,1.9)
    def test_stop_during_speech_returns_partial(self):
        L=self.mk();stop=threading.Event();sig=tone(5.0,.12)
        res={}
        def go():res['a']=L.record(stop,threading.Event(),max_s=10)
        t=threading.Thread(target=go);t.start()
        for _ in range(100):
            if self.feed.streams:break
            time.sleep(.01)
        time.sleep(.35);cb=self.feed.streams[0].cb
        for i,f in enumerate(frames(sig)):
            cb(f);time.sleep(.002)
            if i==60:stop.set()
        t.join(8);self.assertFalse(t.is_alive());self.assertGreater(len(res['a'])/RATE,.5);self.assertLess(len(res['a'])/RATE,2.5)
    def test_cancel_returns_none(self):
        L=self.mk();cancel=threading.Event();cancel.set();out=self.run_record(L,tone(1.0,.12),cancel=cancel);self.assertIsNone(out['audio'])
    def test_stale_audio_before_record_is_dropped(self):
        L=self.mk();L.ensure_open();cb=self.feed.streams[0].cb
        for f in frames(tone(1.0,.2)):cb(f)           # suara lama (mis. ucapan robot sendiri) menumpuk di antrean
        out=self.run_record(L,tone(2.0,.002),no_speech_s=1.0);self.assertIsInstance(out.get('exc'),mic.NoSpeech)
    def test_speech_still_detected_in_loud_room(self):
        L=self.mk();rng=np.random.default_rng(2)
        noise=lambda sec:(rng.normal(0,.03,int(sec*RATE))).astype(np.float32)          # ruang ramai terus-menerus (rms 0,03)
        speech=lambda sec:(tone(sec,.35)+rng.normal(0,.03,int(sec*RATE)).astype(np.float32))  # penutur dekat mikrofon
        L.ensure_open();cb=self.feed.streams[0].cb
        for f in frames(noise(4.0)):cb(f);time.sleep(.002)   # keramaian sudah ada sebelum ada yang bicara: acuan terisi (mikrofon dibuka saat layar Berbicara terbuka)
        sig=np.concatenate([noise(1.0),speech(1.5),noise(2.0)])
        out=self.run_record(L,sig,pace=.002,hang_s=.5,no_speech_s=9.0,max_s=6.0)
        self.assertNotIn('exc',out,out.get('exc'));self.assertGreater(len(out['audio'])/RATE,1.4)
    def test_noise_reference_tracks_crowd_level_and_ignores_bursts(self):
        L=self.mk();L.ensure_open();cb=self.feed.streams[0].cb;rng=np.random.default_rng(4)
        for f in frames((rng.normal(0,.01,5*RATE)).astype(np.float32)):cb(f)
        quiet=L.noise.ref
        for f in frames((rng.normal(0,.04,10*RATE)).astype(np.float32)):cb(f)
        crowd=L.noise.ref
        self.assertGreater(crowd,quiet*2)                      # ruang jadi ramai -> acuan naik
        for f in frames(tone(1.0,.5)):cb(f)                   # satu ucapan keras 1 dtk tidak boleh menaikkan acuan banyak
        self.assertLess(L.noise.ref,crowd*1.6)
    def test_robot_own_speech_is_hushed_from_noise_reference(self):
        L=self.mk();L.ensure_open();cb=self.feed.streams[0].cb
        for f in frames(tone(4.0,.004)):cb(f)
        base=L.noise.ref;L.hush(True)
        for f in frames(tone(6.0,.3)):cb(f)                   # robot berbicara keras
        L.hush(False,tail=0.0)
        self.assertLess(L.noise.ref,base*1.3+0.002)
    def test_dead_stream_reopens_once_then_errors(self):
        L=self.mk();L.ensure_open();self.feed.streams[0].alive=False;L.ensure_open()
        self.assertEqual(len(self.feed.streams),2);self.assertTrue(self.feed.streams[0].closed)  # lama ditutup, baru dibuka
    def test_open_failure_raises_miceerror(self):
        def bad(cb,source):raise OSError('tidak ada parec')
        L=mic.Listener(opener=bad,prepare=lambda:('x','uji'),env={'MIC_IDLE_CLOSE':'0'})
        with self.assertRaises(mic.MicError):L.ensure_open()
    def test_stalled_stream_raises_miceerror(self):
        L=self.mk();L.ensure_open();L._next.__func__  # antrean kosong, aliran hidup -> macet
        t0=time.time()
        with self.assertRaises(mic.MicError):L._next(timeout=.4)
        self.assertLess(time.time()-t0,2)
    def test_idle_closer_does_not_close_fresh_stream(self):
        feed=Feeder();L=mic.Listener(opener=feed,prepare=lambda:('x','uji'),env={'MIC_IDLE_CLOSE':'0.3'})
        import mic as m
        L.ensure_open();self.assertGreater(L.last_used,0)                       # dihitung sejak dibuka, bukan sejak epoch
        self.assertLess(time.monotonic()-L.last_used,1.0)
    def test_same_stream_reused_between_utterances(self):
        L=self.mk()
        self.run_record(L,np.concatenate([tone(.4,.002),tone(.8,.12),tone(1.5,.002)]),hang_s=.4)
        self.run_record_again=True
        L.ensure_open();self.assertEqual(len(self.feed.streams),1)   # tidak dibuka-tutup per ucapan (aman untuk USB Brio)

class CleanTranscriptTests(unittest.TestCase):
    def test_repetition_hallucination_dropped(self):
        from v8_backend import Backend
        self.assertEqual(Backend._clean_transcript('bermalu '*40),'')
        self.assertEqual(Backend._clean_transcript('tolong antar saya ke Pak Pang'),'tolong antar saya ke Pak Pang')

if __name__=='__main__':unittest.main()
