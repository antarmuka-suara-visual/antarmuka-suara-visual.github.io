"""Alur suara: ucapan tak jelas -> minta diulang; tak ada suara -> tenang lalu kembali ke awal; obrolan natural; Pak Al dihapus."""
import os,shutil,sqlite3,sys,tempfile,time,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'src'))
import lecturer_registry
import llm_robot
import mic
from v8_backend import Backend,UNCLEAR_TEXTS,UNCLEAR_AGAIN_TEXT
from lecturer_registry import DOSEN

BASE=Path(__file__).resolve().parent.parent


class VoiceFlowTests(unittest.TestCase):
    def setUp(self):
        self.b=Backend();self.spoken=[]
        self.b._speak_unlocked=lambda text,event:self.spoken.append(text)

    def run_job(self,record):
        self.b._record=record
        job=self.b.start()
        for _ in range(300):
            st=self.b.get_job(job['id'])
            if st.get('done'):return st
            time.sleep(.02)
        self.fail('Interaksi suara tidak selesai')

    def test_unclear_speech_asks_to_repeat_and_keeps_listening(self):
        st=self.run_job(lambda job:'')                       # ada suara terekam tetapi pengenalan kosong
        self.assertEqual(st['phase'],'done')
        self.assertIn(self.spoken[-1],UNCLEAR_TEXTS)
        self.assertEqual(self.b.unclear_streak,1)
        self.assertEqual(self.b.voice_streak,0)              # belum kembali ke awal: layar terus mendengarkan

    def test_second_unclear_suggests_screen_and_goes_back_home(self):
        self.run_job(lambda job:'');st=self.run_job(lambda job:'')
        self.assertEqual(self.spoken[-1],UNCLEAR_AGAIN_TEXT)
        self.assertIn('layar',UNCLEAR_AGAIN_TEXT)
        self.assertEqual(self.b.voice_streak,2)              # UI membaca ini lalu kembali ke tampilan awal setelah robot selesai bicara
        self.assertEqual(self.b.unclear_streak,0)

    def test_understood_speech_resets_unclear_counter(self):
        self.run_job(lambda job:'')
        self.assertEqual(self.b.unclear_streak,1)
        st=self.run_job(lambda job:'halo')                   # salam ditangani aturan lokal (tanpa LLM)
        self.assertEqual(st['phase'],'done');self.assertEqual(self.b.unclear_streak,0);self.assertEqual(self.b.voice_streak,0)

    def test_no_speech_stays_quiet_and_counts_toward_going_home(self):
        def silent(job):raise mic.NoSpeech()
        before=len(self.spoken)
        st=self.run_job(silent)
        self.assertEqual(st['phase'],'cancelled');self.assertEqual(len(self.spoken),before)   # tidak ada yang bicara: robot juga diam
        self.assertEqual(self.b.voice_streak,1);self.assertEqual(self.b.unclear_streak,0)
        self.run_job(silent);self.assertEqual(self.b.voice_streak,2)

    def test_entering_talk_screen_resets_counters(self):
        self.b.voice_streak=2;self.b.unclear_streak=1
        self.b.manual_selection('talk')
        self.assertEqual(self.b.voice_streak,0);self.assertEqual(self.b.unclear_streak,0)

    def test_ui_patch_returns_home_only_after_robot_stops_speaking(self):
        src=(BASE/'Guide_Robot_v9.py').read_text(encoding='utf-8')
        self.assertIn("if(st.streak>=2){if(performance.now()-t0>1500&&st.ready){if(alive)t('home');return}",src)


class RegistryAndDialogTests(unittest.TestCase):
    def test_pak_al_removed_everywhere(self):
        self.assertEqual(len(DOSEN),9);self.assertNotIn('Pak Al',[r[2] for r in DOSEN])
        html=(BASE/'ui'/'robot-greeting-animation-v3_6.html').read_text(encoding='utf-8')
        self.assertNotIn('Farouq',html);self.assertNotIn('Farouq',(BASE/'Guide_Robot_v9.py').read_text(encoding='utf-8'))
        tmp=Path(tempfile.mkdtemp())/'robot.db';shutil.copy(BASE/'database'/'robot.db',tmp)
        for _ in range(2):lecturer_registry.ensure_registry(tmp)          # idempoten
        names=[r[0] for r in sqlite3.connect(tmp).execute('select nama_dosen from dosen where aktif=1')]
        self.assertEqual(len(names),9);self.assertFalse(any('Farouq' in n for n in names))
        self.assertEqual(lecturer_registry.lecturer_matches('antar saya ke pak al',tmp),[])
        self.assertTrue(lecturer_registry.lecturer_matches('antar saya ke pak sus',tmp))

    def test_mumbling_asks_to_repeat_instead_of_guessing(self):
        for t in ('mmm ee itu anu','eh','apa'):
            r=llm_robot.proses_dialog_lokal(t);self.assertEqual(r['intent'],'clarify');self.assertTrue(any(k in r['reply'] for k in ('ulang','sekali lagi','dijelaskan')),r['reply'])

    def test_real_words_still_reach_normal_flow(self):
        self.assertEqual(llm_robot.proses_dialog_lokal('terima kasih')['intent'],'chat')
        self.assertEqual(llm_robot.proses_dialog_lokal('antar saya ke pak sus')['intent'],'navigate')
        self.assertIsNone(llm_robot.proses_dialog_lokal('ceritakan hal lucu tentang kucing'))   # bukan pantun kaleng: diserahkan ke LLM

    def test_prompt_allows_open_conversation_and_limits_self_promotion(self):
        p=llm_robot.system_prompt()
        self.assertIn('Mengobrol bebas',p);self.assertIn('Jangan mempromosikan dirimu',p);self.assertNotIn('Ardiansyah',p)

    def test_llm_failure_fallback_is_neutral(self):
        old=llm_robot.urllib.request.urlopen
        def boom(*a,**k):raise OSError('mati')
        llm_robot.urllib.request.urlopen=boom
        try:r=llm_robot.panggil_ollama('apa kabar')
        finally:llm_robot.urllib.request.urlopen=old
        self.assertEqual(r['intent'],'unknown');self.assertIn('ulang',r['reply']);self.assertNotIn('dosen',r['reply'])


class ConversationMemoryTests(unittest.TestCase):
    """Robot tidak 'lupa' obrolan: tanya lokasi lalu minta antar tanpa menyebut nama lagi."""
    def setUp(self):
        llm_robot.DIALOG_STATE.update(awaiting=None,candidate=None,topic=None)
    def say(self,t):
        r=llm_robot.proses_dialog_lokal(t);self.assertIsNotNone(r,t);return r

    def test_ask_then_bare_antar_goes_to_that_lecturer(self):
        r=self.say('apakah kamu tau ruangan pak sus');self.assertEqual(r['intent'],'ask_location');self.assertIn('Mau saya antar',r['reply'])
        r=self.say('antarkan saya')
        self.assertEqual(r['intent'],'navigate');self.assertEqual(r['destination']['waypoint'],'wp_komputer');self.assertIn('Pak Sus',r['reply'])

    def test_offer_then_yes_navigates_and_no_declines(self):
        self.say('pak sus di mana');r=self.say('iya')
        self.assertEqual(r['intent'],'navigate');self.assertIn('Pak Sus',r['reply'])
        self.say('pak rian di mana');r=self.say('tidak usah')
        self.assertEqual(r['intent'],'chat');self.assertIsNone(r['destination'])

    def test_pointing_words_and_new_names(self):
        self.say('pak sus di mana')
        self.assertEqual(self.say('ayo antar saja ke sana')['destination']['target_name'][:4],'Dr. ')
        self.say('pak sus di mana');r=self.say('antar ke pak rian');self.assertIn('Pak Rian',r['reply'])         # nama baru menimpa topik
        self.say('pak sus di mana');r=self.say('antarkan saya ke pak xyz')
        self.assertIsNone(r['destination']);self.assertNotIn('Pak Sus',r['reply'])                              # nama tak dikenal: jangan diam-diam ke topik lama

    def test_no_topic_or_expired_topic_asks_where(self):
        r=self.say('antarkan saya');self.assertEqual(r['intent'],'clarify');self.assertIn('ke mana',r['reply']);self.assertIsNone(r['destination'])
        self.say('pak sus di mana');llm_robot.DIALOG_STATE['topic']['t']-=llm_robot.TOPIK_TTL_S+5
        r=self.say('antarkan saya');self.assertIsNone(r['destination'])
        self.say('ruangan apa saja');r=self.say('antarkan saya');self.assertIsNone(r['destination'])             # pertanyaan umum bukan topik

    def test_room_topic_works_too(self):
        self.say('lobi di mana');r=self.say('antarkan saya ke sana')
        self.assertEqual(r['intent'],'navigate');self.assertEqual(r['destination']['waypoint'],'wp_lobi')

    def test_helper_rujukan(self):
        f=llm_robot.rujukan_antar_tanpa_nama
        for t in ('antarkan saya','antar ke sana','ayo antar saja','bawa aku ke sana','tolong antarkan ya'):self.assertTrue(f(t),t)
        for t in ('antar saya ke pak sus','antarkan ke ruang xyz','halo','di mana pak sus'):self.assertFalse(f(t),t)



class NameCorrectionTests(unittest.TestCase):
    def test_misheard_names_are_fixed(self):
        k=lecturer_registry.koreksi_nama
        for a,b in [('Pak Yanya ada dirangan mana?','Pak Yani ada dirangan mana?'),('antar saya Klobi.','antar saya Lobi.'),('Dan kembali ke Pak Yami.','Dan kembali ke Pak Yani.'),
                    ('Pak Ubay dimana','Pak Ubai dimana'),('Bu Fandah','Bu Fanda'),('antar ke lobby','antar ke Lobi'),('Pasus ada di mana?','Pak Sus ada di mana?'),('Buorin di mana','Bu Orin di mana'),('Pak Ubaidla ada','Pak Ubai ada')]:
            self.assertEqual(k(a),b)
    def test_valid_and_ordinary_words_untouched(self):
        k=lecturer_registry.koreksi_nama
        for t in ['Pak Pangestu Widodo','Pak Susijanto','Pak Yani','Bu Orin','bisa antar saya','Kamu bisa apa','Pak ke ruang','Pak, tolong','Pak Anter, saya Wasal Lopra.','Bapak Isa','pagi','pasti','busa','kapan']:
            self.assertEqual(k(t),t)
    def test_backend_hook_present_and_failsafe(self):
        src=(BASE/'src'/'v8_backend.py').read_text(encoding='utf-8')
        self.assertIn('koreksi_nama(kept)',src);self.assertIn('koreksi nama dilewati',src)


class VoiceAddressAutoUpdateTests(unittest.TestCase):
    """Alamat laptop di robot diperbarui otomatis dari paket kehadiran bertanda tangan."""
    def setUp(self):
        import presence,json,threading
        from http.server import BaseHTTPRequestHandler,HTTPServer
        self.presence=presence;presence._ALAMAT_SUARA['t'].clear()
        class H(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_GET(self):
                b=json.dumps({'ok':self.server.sehat}).encode();self.send_response(200);self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
        self.srv=HTTPServer(('127.0.0.1',0),H);self.srv.sehat=True;self.port=self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever,daemon=True).start()
        self.tmp=Path(tempfile.mkdtemp());self.f=self.tmp/'url'
        for k in ('VOICE_REMOTE_URL','VOICE_REMOTE'):os.environ.pop(k,None)
    def tearDown(self):self.srv.shutdown()
    def run_(self,ip='127.0.0.1',**kw):
        # alamat loopback ditolak oleh aturan produksi; uji memakai 127.0.0.1 lewat now/port + ip alias 'localtest'
        ok=self.presence.perbarui_alamat_suara(ip,log=lambda *a:None,port=self.port,url_file=self.f,**kw);time.sleep(0.5);return ok
    def test_loopback_and_explicit_settings_are_ignored(self):
        self.assertFalse(self.run_('127.0.0.1'));self.assertFalse(self.f.exists())
        os.environ['VOICE_REMOTE_URL']='http://x:1'
        try:self.assertFalse(self.run_('10.1.2.3'));self.assertFalse(self.f.exists())
        finally:del os.environ['VOICE_REMOTE_URL']
        os.environ['VOICE_REMOTE']='0'
        try:self.assertFalse(self.run_('10.1.2.4'))
        finally:del os.environ['VOICE_REMOTE']
    def test_writes_new_address_only_after_health_ok(self):
        import urllib.request
        real=urllib.request.urlopen
        urllib.request.urlopen=lambda url,timeout=0:real(url.replace('10.9.9.9','127.0.0.1'),timeout=timeout)
        try:
            self.srv.sehat=False;self.run_('10.9.9.9');self.assertFalse(self.f.exists())          # layanan belum sehat: jangan tulis
            self.presence._ALAMAT_SUARA['t'].clear();self.srv.sehat=True;self.run_('10.9.9.9')
            self.assertEqual(self.f.read_text().strip(),f'http://10.9.9.9:{self.port}')
            self.presence._ALAMAT_SUARA['t'].clear();self.assertFalse(self.run_('10.9.9.9'))        # sama: tidak ditulis ulang
        finally:urllib.request.urlopen=real
    def test_unreachable_leaves_old_address_and_throttles(self):
        self.f.write_text('http://10.0.0.1:8768\n');self.srv.shutdown()
        self.run_('10.9.9.8');self.assertEqual(self.f.read_text().strip(),'http://10.0.0.1:8768')
        self.assertFalse(self.run_('10.9.9.8'))                                                      # dibatasi 30 dtk per alamat
    def test_receiver_hook_is_failsafe(self):
        src=(BASE/'src'/'presence.py').read_text(encoding='utf-8')
        self.assertIn('perbarui_alamat_suara(self.client_address[0], log)',src);self.assertIn('tidak boleh mengganggu kehadiran',src)


class MisheardAntarTests(unittest.TestCase):
    """Kasus nyata dari log 10 Nov: Whisper menulis 'Antara saya ke sana' / 'Antarsadeko' untuk 'Antar saya ...'."""
    def setUp(self):llm_robot.DIALOG_STATE.update(awaiting=None,candidate=None,topic=None,offer_nama=None,offer_t=-1e9)
    def test_word_fixes_and_untouched_cases(self):
        f=llm_robot.perbaiki_kata_antar
        for a,b in [('Antara saya ke sana, Pak Sus.','Antar saya ke sana, Pak Sus.'),('Antara saya ke ruangan Pak Sus.','Antar saya ke ruangan Pak Sus.'),('Antarsadeko, Pak Sus.','Antar, Pak Sus.'),
                    ('anter saya ke lobi','antar saya ke lobi'),('Antara ke lobi.','Antar ke lobi.')]:self.assertEqual(f(a),b)
        for t in ['Antara Pak Sus dan Pak Rian siapa yang di sini','jarak antara lobi dan ruang','di antara saya dan kamu','antarmuka robot','antaranya apa','Antarkan saya ke Lobi','antar saya ke pak sus']:
            self.assertEqual(f(t),t)
    def test_real_log_sequences_now_navigate(self):
        self.assertEqual(llm_robot.proses_dialog_lokal('Ruangan Pak Sus ada di mana?')['intent'],'ask_location')
        r=llm_robot.proses_dialog_lokal('Antara saya ke sana, Pak Sus.');self.assertEqual(r['intent'],'navigate');self.assertEqual(r['destination']['waypoint'],'wp_komputer')
        self.assertEqual(llm_robot.proses_dialog_lokal('Antara saya ke lobi.')['destination']['waypoint'],'wp_lobi')
        r=llm_robot.proses_dialog_lokal(lecturer_registry.koreksi_nama('Antarsadeko, Pak Sun.'));self.assertEqual(r['intent'],'navigate')
        self.assertEqual(llm_robot.proses_dialog_lokal('antar pak sus')['intent'],'navigate')
    def test_negations_and_questions_still_not_navigate(self):
        for t in ['jangan antar saya','tidak usah antar pak sus','bisakah kamu antar saya ke pak sus','pak sus ada di mana']:
            r=llm_robot.proses_dialog_lokal(t);self.assertNotEqual(r['intent'],'navigate',t);self.assertIsNone(r.get('destination'),t)
    def test_repeated_question_gets_different_answer_and_other_name_resets(self):
        a=llm_robot.proses_dialog_lokal('Pak Sus ada di mana?')['reply'];b=llm_robot.proses_dialog_lokal('Pak Sus ada di mana?')['reply']
        self.assertNotEqual(a,b);self.assertIn('antar',b)
        llm_robot.proses_dialog_lokal('Pak Rian ada di mana?');self.assertEqual(llm_robot.proses_dialog_lokal('Pak Sus ada di mana?')['reply'],a)
    def test_whisper_prompt_has_command_examples(self):
        src=(BASE/'src'/'v8_backend.py').read_text(encoding='utf-8');self.assertIn('Antar saya ke Pak Sus',src);self.assertIn('antarkan',src)


class GeneralAnswerTests(unittest.TestCase):
    """Pertanyaan umum sederhana dijawab lokal (pasti benar) dan robot tidak mengulang jawaban yang sama."""
    def setUp(self):
        llm_robot.DIALOG_STATE.update(awaiting=None,candidate=None,topic=None,offer_nama=None,offer_t=-1e9);llm_robot.RIWAYAT.clear()
    def test_arithmetic_words_and_digits(self):
        f=llm_robot.jawab_hitungan
        for t,e in [('Satu tambah satu berapa?','Hasilnya 2.'),('lima kali enam','Hasilnya 30.'),('dua puluh dibagi empat','Hasilnya 5.'),('12 dikurangi 7','Hasilnya 5.'),
                    ('seratus ditambah dua puluh lima','Hasilnya 125.'),('2 + 3','Hasilnya 5.'),('sepuluh dibagi nol','Pembagian dengan nol tidak bisa dihitung ya.')]:self.assertEqual(f(t),e,t)
        for t in ['pak sus di mana','kamu bisa apa','dua orang itu siapa','ibu kota jepang','halo kamu kurang sehat ya']:self.assertIsNone(f(t),t)
    def test_time_day_date(self):
        import datetime
        d=datetime.datetime(2026,11,10,0,47)
        self.assertEqual(llm_robot.jawab_waktu('sekarang jam berapa?',d),'Sekarang pukul 00.47.')
        self.assertEqual(llm_robot.jawab_waktu('hari ini tanggal berapa',d),'Hari ini Selasa, 10 November 2026.')
        self.assertIsNone(llm_robot.jawab_waktu('halo',d))
    def test_dialog_answers_locally_without_model(self):
        old=llm_robot.panggil_ollama
        llm_robot.panggil_ollama=lambda *a,**k:(_ for _ in ()).throw(AssertionError('model tidak boleh dipanggil'))
        try:
            r=llm_robot.proses_perintah('Satu tambah satu berapa?',False);self.assertEqual(r['reply'],'Hasilnya 2.');self.assertEqual(r['intent'],'chat')
            self.assertIn('pukul',llm_robot.proses_perintah('jam berapa sekarang',False)['reply'])
        finally:llm_robot.panggil_ollama=old
    def test_names_and_commands_not_hijacked_by_math(self):
        self.assertEqual(llm_robot.proses_perintah('antar saya ke pak sus',False)['intent'],'navigate')
    def test_model_repeating_itself_is_retried_then_varied(self):
        calls=[];old=llm_robot.panggil_ollama
        def fake(t,ekstra=None,temperatur=None):
            calls.append(ekstra);return {'intent':'chat','reply':'Sama.' if not ekstra else 'Yang baru.','target_name':None}
        llm_robot.panggil_ollama=fake
        try:
            a=llm_robot.proses_perintah('ceritakan sesuatu',False)['reply'];b=llm_robot.proses_perintah('ceritakan lagi',False)['reply']
            self.assertEqual((a,b),('Sama.','Yang baru.'));self.assertIsNotNone(calls[-1])
            llm_robot.panggil_ollama=lambda *a,**k:{'intent':'chat','reply':'Terus sama.','target_name':None};llm_robot.RIWAYAT.clear()
            x=llm_robot.proses_perintah('apa saja',False)['reply'];y=llm_robot.proses_perintah('lagi',False)['reply'];self.assertNotEqual(x,y)
        finally:llm_robot.panggil_ollama=old

    def test_realtime_questions_answered_honestly_and_truncated_json_is_salvaged(self):
        r=llm_robot.proses_dialog_lokal('besok hujan nggak');self.assertEqual(r['intent'],'chat');self.assertIn('tidak terhubung',r['reply'])
        self.assertIsNone(llm_robot.jawab_realtime('antar saya ke pak sus'))
        import json as _j,io
        class R:
            def __init__(s,b):s.b=b
            def read(s):return s.b
            def __enter__(s):return s
            def __exit__(s,*a):return False
        potong=_j.dumps({'message':{'content':'{"intent": "chat",\n "target_name": null,\n "reply": "Kucing itu hewan yang lucu. Mereka suka tidur seharian. Kadang mereka mengejar"'}}).encode()
        old=llm_robot.urllib.request.urlopen;llm_robot.urllib.request.urlopen=lambda *a,**k:R(potong)
        try:r=llm_robot.panggil_ollama('ceritakan kucing')
        finally:llm_robot.urllib.request.urlopen=old
        self.assertEqual(r['intent'],'chat');self.assertTrue(r['reply'].startswith('Kucing itu hewan yang lucu.'));self.assertNotIn('mengejar',r['reply'])
    def test_mumble_fallback_varies(self):
        a=llm_robot.proses_dialog_lokal('eh')['reply']
        llm_robot.RIWAYAT.append({'role':'assistant','content':a});b=llm_robot.proses_dialog_lokal('eh')['reply'];self.assertNotEqual(a,b)


class NoisyRoomFilterTests(unittest.TestCase):
    """Ruang berisik (lagu): ucapan tipis di atas batas dan halusinasi Whisper disaring; ucapan jelas tetap lolos."""
    def seg(self,text,lp,nsp=0.0,cr=1.2):return dict(text=text,avg_logprob=lp,no_speech_prob=nsp,compression_ratio=cr)
    def test_borderline_level_needs_more_confident_recognition(self):
        k=Backend._keep_segments
        self.assertEqual(k([self.seg('Antar saya ke Pak Sus',-1.1)],margin=2.0),['Antar saya ke Pak Sus'])      # tingkat kuat: ambang lama (-1.2)
        self.assertEqual(k([self.seg('Antar saya ke Pak Sus',-1.1)],margin=1.1),[])                              # tipis di atas batas: ditolak
        self.assertEqual(k([self.seg('Antar saya ke Pak Sus',-0.5)],margin=1.0),['Antar saya ke Pak Sus'])       # tipis tetapi pengenal yakin: lolos
        self.assertEqual(k([self.seg('Pak Sus di mana',-1.1)]),['Pak Sus di mana'])                              # tanpa info tingkat: perilaku lama
    def test_whisper_hallucinations_dropped_only_when_unsure(self):
        k=Backend._keep_segments
        self.assertEqual(k([self.seg('Terima kasih.',-1.01)],margin=2.0),[])
        self.assertEqual(k([self.seg('Terima kasih telah menonton!',-0.9)]),[])
        self.assertEqual(k([self.seg('Terima kasih.',-0.3)],margin=2.0),['Terima kasih.'])                       # terima kasih sungguhan (yakin): tetap dijawab
        self.assertEqual(k([self.seg('Terima kasih pak sus',-0.9)],margin=2.0),['Terima kasih pak sus'])         # kalimat lain tidak terkena
    def test_recorded_info_and_backend_hook(self):
        import mic as _m
        src=(BASE/'src'/'mic.py').read_text(encoding='utf-8');self.assertIn("self.last_info = {'median'",src)
        self.assertIn("_keep_segments(segs,info.get('margin'))",(BASE/'src'/'v8_backend.py').read_text(encoding='utf-8'))

if __name__=='__main__':unittest.main(verbosity=2)
