"""Uji klien layanan suara laptop: tanda tangan, STT/TTS, pemutus sirkuit, cadangan lokal. Server palsu di localhost (tanpa laptop)."""
import json,os,sys,tempfile,threading,time,unittest
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'src'))
TMP=Path(tempfile.mkdtemp())
SECRET_FILE=TMP/'secret';SECRET_FILE.write_text('rahasia-uji-123')
os.environ.update(ROBOT_PRESENCE_SECRET_FILE=str(SECRET_FILE),VOICE_URL_FILE=str(TMP/'url'),VOICE_DOWN_S='0.6',TESTING='1',SPEECH_PREWARM='0',LLM_WARMUP='0')
import voice_auth,remote_voice

WAV=b'RIFF'+b'\x00'*2000
class Fake(BaseHTTPRequestHandler):
    secret='rahasia-uji-123';mode='ok';calls=[]
    def log_message(self,*a):pass
    def do_GET(self):
        b=json.dumps({'ok':True,'stt':'uji/cuda','tts':True}).encode();self.send_response(200);self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
    def do_POST(self):
        body=self.rfile.read(int(self.headers.get('Content-Length','0')))
        Fake.calls.append(self.path.split('?')[0])
        if not voice_auth.verify(self.secret,self.path,body,self.headers.get('X-Ts'),self.headers.get('X-Sig')):
            self.send_response(401);self.send_header('Content-Length','0');self.end_headers();return
        if Fake.mode=='badreq':self.send_response(400);self.send_header('Content-Length','0');self.end_headers();return
        if Fake.mode=='error':self.send_response(500);self.send_header('Content-Length','0');self.end_headers();return
        if self.path.startswith('/stt'):
            n=len(body)//2;out=json.dumps({'segments':[{'text':'tolong antar saya ke Pak Pang','avg_logprob':-0.2,'no_speech_prob':0.01,'compression_ratio':1.1}],'ms':120,'model':f'uji{n}'}).encode();ct='application/json'
        else:
            out=WAV;ct='audio/wav'
        self.send_response(200);self.send_header('Content-Type',ct);self.send_header('Content-Length',str(len(out)));self.end_headers();self.wfile.write(out)

def serve():
    srv=ThreadingHTTPServer(('127.0.0.1',0),Fake);threading.Thread(target=srv.serve_forever,daemon=True).start();return srv

class AuthTests(unittest.TestCase):
    def test_roundtrip_and_tamper(self):
        ts,sig=voice_auth.sign('s','/stt?x=1',b'abc')
        self.assertTrue(voice_auth.verify('s','/stt?x=1',b'abc',ts,sig))
        self.assertFalse(voice_auth.verify('s','/stt?x=1',b'abd',ts,sig))      # badan diubah
        self.assertFalse(voice_auth.verify('s','/stt?x=2',b'abc',ts,sig))      # alamat diubah
        self.assertFalse(voice_auth.verify('lain','/stt?x=1',b'abc',ts,sig))   # rahasia lain
    def test_replay_window(self):
        ts,sig=voice_auth.sign('s','/tts',b'',ts=1000)
        self.assertTrue(voice_auth.verify('s','/tts',b'',ts,sig,now=1030))
        self.assertFalse(voice_auth.verify('s','/tts',b'',ts,sig,now=1000+voice_auth.MAX_SKEW+5))
        self.assertFalse(voice_auth.verify('','/tts',b'',ts,sig,now=1000));self.assertFalse(voice_auth.verify('s','/tts',b'','abc',sig,now=1000))

class ClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv=serve();os.environ['VOICE_REMOTE_URL']=f'http://127.0.0.1:{cls.srv.server_address[1]}'
    def setUp(self):
        Fake.mode='ok';Fake.secret='rahasia-uji-123';Fake.calls.clear();remote_voice._down_until=0.0;os.environ['VOICE_REMOTE']='1'
        os.environ['VOICE_REMOTE_URL']=f'http://127.0.0.1:{self.srv.server_address[1]}'
    def test_stt_roundtrip(self):
        segs=remote_voice.stt(np.zeros(16000,np.float32),prompt='Nama dosen: Pak Pang',hotwords='Pak Pang')
        self.assertEqual(segs[0]['text'],'tolong antar saya ke Pak Pang');self.assertEqual(Fake.calls,['/stt'])
    def test_tts_saved_atomically(self):
        dest=TMP/'cache'/'x.wav';self.assertTrue(remote_voice.tts('halo',dest));self.assertEqual(dest.read_bytes()[:4],b'RIFF');self.assertFalse(dest.with_suffix('.tmp').exists())
    def test_tts_rejects_non_wav(self):
        global WAV
        old=WAV;WAV=b'bukan wav'*300
        try:self.assertFalse(remote_voice.tts('halo',TMP/'bad.wav'));self.assertFalse((TMP/'bad.wav').exists())
        finally:WAV=old
    def test_wrong_secret_rejected_and_marks_down(self):
        Fake.secret='lain';self.assertIsNone(remote_voice.stt(np.zeros(100,np.float32)));self.assertFalse(remote_voice.available())
    def test_server_error_opens_circuit_then_recovers(self):
        Fake.mode='error';self.assertIsNone(remote_voice.stt(np.zeros(100,np.float32)))
        n=len(Fake.calls);t=time.time();self.assertIsNone(remote_voice.stt(np.zeros(100,np.float32)));self.assertLess(time.time()-t,0.2)
        self.assertEqual(len(Fake.calls),n)                      # tidak menghubungi laptop lagi selama 'mati'
        Fake.mode='ok';time.sleep(0.7);self.assertIsNotNone(remote_voice.stt(np.zeros(100,np.float32)))   # pulih sendiri
    def test_bad_request_does_not_open_circuit(self):
        Fake.mode='badreq';self.assertFalse(remote_voice.tts('x',TMP/'q.wav'));self.assertTrue(remote_voice.available())
    def test_unreachable_server_falls_back_quickly(self):
        os.environ['VOICE_REMOTE_URL']='http://127.0.0.1:9';t=time.time();self.assertIsNone(remote_voice.stt(np.zeros(100,np.float32),timeout=2));self.assertLess(time.time()-t,2.5)
        self.assertFalse(remote_voice.available())
    def test_disabled_and_missing(self):
        os.environ['VOICE_REMOTE']='0';self.assertIsNone(remote_voice.stt(np.zeros(100,np.float32)));self.assertFalse(remote_voice.available())
        os.environ['VOICE_REMOTE']='1';del os.environ['VOICE_REMOTE_URL'];self.assertFalse(remote_voice.available())     # tanpa alamat (berkas URL tidak ada)
    def test_url_file_used(self):
        del os.environ['VOICE_REMOTE_URL'];(TMP/'url').write_text(f'http://127.0.0.1:{self.srv.server_address[1]}/\n')
        try:self.assertTrue(remote_voice.available());self.assertIsNotNone(remote_voice.stt(np.zeros(100,np.float32)))
        finally:(TMP/'url').unlink()
    def test_status(self):
        ok,info=remote_voice.status();self.assertTrue(ok);self.assertIn('uji/cuda',info)

class BackendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv=serve();cls.url=f'http://127.0.0.1:{cls.srv.server_address[1]}'
        import supertonic_tts as st;cls.st=st;st.TTS_CACHE_DIR=TMP/'ttscache'
        from v8_backend import Backend;cls.B=Backend
    def setUp(self):
        Fake.mode='ok';Fake.calls.clear();remote_voice._down_until=0.0;os.environ.update(VOICE_REMOTE='1',VOICE_REMOTE_URL=self.url)
        self.b=self.B();self.local=[]
        self.st.synthesize_to_file=lambda text,voice_name=None,steps=None:(self.local.append((text,steps)),self.st.cache_path(text).parent.mkdir(parents=True,exist_ok=True),self.st.cache_path(text).write_bytes(b'RIFF'+b'1'*2000),self.st.cache_path(text))[-1]
    def test_tts_uses_laptop_first_full_quality(self):
        p=self.b._synth_async('Kalimat uji satu.').result(5);self.assertTrue(p.exists());self.assertEqual(self.local,[]);self.assertEqual(Fake.calls,['/tts'])
    def test_tts_falls_back_to_local_when_laptop_down(self):
        Fake.mode='error';p=self.b._synth_async('Kalimat uji dua.').result(5)
        self.assertEqual(self.local,[('Kalimat uji dua.',8)]);self.assertTrue(p.exists())      # langkah lokal lebih sedikit (cepat)
    def test_cached_sentence_never_hits_network(self):
        self.st.cache_path('Sudah ada.').parent.mkdir(parents=True,exist_ok=True);self.st.cache_path('Sudah ada.').write_bytes(b'RIFF'+b'2'*2000)
        self.b._synth_async('Sudah ada.').result(5);self.assertEqual(Fake.calls,[]);self.assertEqual(self.local,[])
    def test_same_sentence_synthesized_once_when_requested_twice(self):
        a=self.b._synth_async('Kalimat ganda.');c=self.b._synth_async('Kalimat ganda.');a.result(5);c.result(5);self.assertEqual(Fake.calls.count('/tts'),1)
    def test_keep_segments_filter(self):
        ok=dict(text=' halo ',avg_logprob=-0.3,no_speech_prob=0.1,compression_ratio=1.2)
        bad=[dict(ok,avg_logprob=-1.5),dict(ok,compression_ratio=3.0),dict(ok,no_speech_prob=0.9,avg_logprob=-0.9)]
        self.assertEqual(self.B._keep_segments([ok]+bad),['halo'])

if __name__=='__main__':unittest.main()
