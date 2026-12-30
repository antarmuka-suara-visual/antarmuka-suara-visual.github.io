"""Backend asynchronous lokal. Navigasi: NAV_MODE=ros2 -> Nav2 nyata (DBL-GNG); NAV_MODE=sim (bawaan) -> simulasi 9 detik."""
from __future__ import annotations
import math
import os
import random
import re
from concurrent.futures import ThreadPoolExecutor
import shutil
import sqlite3
from contextlib import closing
import subprocess
import threading
import time
import uuid
from pathlib import Path
from lecturer_registry import DOSEN, ensure_registry, lecturer_matches, koreksi_nama
from identity import NAMA
import remote_voice
from llm_robot import ucapan_navigasi
from nav_controller import create_controller, NavError

BASE = Path(__file__).resolve().parent.parent
DB = BASE / 'database' / 'robot.db'
LOBBY_TEXT = 'Baik, saya antar ke Lobi ya. Yuk, ikuti saya.'
HOME_TEXT = 'Baik, kalau begitu saya kembali ke lobi dulu ya. Sampai jumpa!'
ASK_MORE_TEXT = 'Baik. Ada lagi yang bisa saya bantu? Silakan pilih tujuan di layar, atau ketuk Berbicara kalau ingin bertanya.'
CANCEL_TEXT = 'Baik, perjalanannya saya batalkan. Silakan pilih tujuan lagi kapan pun Anda siap.'
JURUSAN = {'computer':'Teknik Komputer','electrical':'Teknik Elektro'}
ARRIVAL_ASK = ' Apakah informasinya sudah jelas? Silakan pilih jawabannya di layar.'
ARRIVAL_THANKS = ' Terima kasih sudah ikut saya ya.'
FAILURE_TEXT = 'Maaf, saya belum bisa sampai ke tujuan. Silakan hubungi petugas, atau coba lagi sebentar lagi ya.'
PERMISI_TEXTS = ['Permisi ya, saya mau lewat!',
                 'Permisi, boleh minta jalan sebentar? Saya sedang mengantar tamu.',
                 'Mohon maaf, permisi ya. Terima kasih atas pengertiannya.']
THANKS_TEXT = 'Terima kasih ya!'
HOLD_TEXT = 'Sepertinya Anda tertinggal. Saya berhenti dan tunggu di sini ya.'
HOLD_REMIND_TEXT = 'Saya masih menunggu Anda ya. Silakan kembali dekat robot.'
RESUME_TEXT = 'Baik, ayo kita lanjut.'
ABANDON_TEXT = 'Sepertinya Anda sudah pergi. Saya kembali ke lobi ya.'
FOLLOW_TEXTS = ['Silakan ikuti saya ya.', 'Saya ada di depan, yuk ikuti saya.']  # pengingat saat pengguna tertinggal (kamera)
STUCK_TEXT = 'Sebentar ya, saya cari jalan lain.'
RETRY_TEXT = 'Ups, sebentar ya, saya coba jalan lain.'
WAIT_TEXT = 'Sebentar ya, jalannya sedang tertutup. Saya tunggu sebentar.'
FILLERS = ['Hmm, sebentar ya.', 'Oke, saya pikir dulu ya.', 'Wah, pertanyaan bagus! Sebentar ya.']
# Ada suara tetapi tidak terbaca jelas (derau/jauh/terlalu pelan): minta diulang, jangan diam saja. Setelah 2x berturut-turut: sarankan layar lalu kembali ke awal.
UNCLEAR_TEXTS = ['Maaf, saya kurang jelas mendengarnya. Boleh diulangi sekali lagi?', 'Hmm, suaranya kurang terdengar jelas. Bisa diulang pelan-pelan?', 'Maaf ya, saya belum menangkapnya. Coba ucapkan sekali lagi.']
UNCLEAR_AGAIN_TEXT = 'Maaf, saya masih belum bisa menangkapnya. Coba bicara lebih dekat, atau pilih tujuan lewat layar ya.'
HALUSINASI_WHISPER = {'terima kasih','terima kasih telah menonton','terima kasih sudah menonton','sampai jumpa','sampai jumpa lagi','sampai jumpa di video berikutnya','selamat menonton','subtitle by','amara org','thank you','thanks for watching','you','bye','tidak ada suara'}
ACTIVE_NAV = ('preparing','starting','navigating','cancelling')  # perjalanan sedang berlangsung
WAYPOINT_KEYS = {'wp_komputer': 'computer', 'wp_elektro': 'electrical', 'wp_lobi': 'lobby'}


def arrival_text(nav,ask):
    """Ucapan saat tiba: di meja dosen (atau ruang dosen), lalu arahan bila beliau tidak ada, lalu pertanyaan 'sudah jelas?'."""
    if nav['key']=='lobby':
        base='Kita sudah sampai di Lobi.'
    else:
        nick=nav.get('target') or 'beliau'
        base=f"Kita sudah sampai di {nav['place']}. Kalau {nick} sedang tidak di tempat, silakan tanya ke meja terdekat ya."
    return base+(ARRIVAL_ASK if ask else ARRIVAL_THANKS)


from mic import NoSpeech as _NoSpeech


class _Unclear(Exception):
    """Ucapan terekam tetapi hasil pengenalan kosong/tidak yakin: robot meminta diulang."""


class NavFailed(ValueError):
    """Perintah navigasi tidak diterima/gagal; pesan ramah pengguna."""

_GLOBAL_WHISPER = None
_WHISPER_LOCK = threading.Lock()

def _get_whisper_model():
    global _GLOBAL_WHISPER
    with _WHISPER_LOCK:
        if _GLOBAL_WHISPER is None:
            from faster_whisper import WhisperModel
            _GLOBAL_WHISPER = WhisperModel(
                os.environ.get('WHISPER_MODEL', 'tiny'),
                device=os.environ.get('WHISPER_DEVICE', 'cpu'),
                compute_type=os.environ.get('WHISPER_COMPUTE', 'int8')
            )
        return _GLOBAL_WHISPER


class Backend:
    def __init__(self):
        ensure_registry(DB)
        self.jobs = {}
        self.lock = threading.RLock()
        self.dialog_lock = threading.Lock()
        self.busy = False
        self.model = None
        self.navigation = None
        self.audio_lock = threading.Lock()
        self.announcement_event = None
        self.announcement = None
        self.nav_lock = threading.Lock()
        self.last_touch = 0.0
        self.synth_lock = threading.Lock()
        self.synth_inflight = {}
        self.synth_pool = ThreadPoolExecutor(max_workers=1)   # sintesis berurutan (CPU Jetson padat), tapi paralel dengan pemutaran
        self.first_audio_at = None
        self.voice_streak = 0   # ronde suara berturut-turut tanpa ucapan terdengar (layar Berbicara kembali ke awal setelah 2 ronde)
        self.unclear_streak = 0  # ronde berturut-turut: ada suara tetapi tidak terbaca jelas (robot minta diulang)
        self.nav_claim = None
        self.controller = create_controller()
        self._presence_init()
        if os.environ.get('LLM_WARMUP','1')!='0':
            threading.Thread(target=self._warm_llm,daemon=True).start()
        if not os.environ.get('TESTING') and os.environ.get('MIC_WARM','1')=='1':
            import mic
            threading.Thread(target=mic.warm,daemon=True).start()   # peredam derau siap sebelum ucapan pertama
        if os.environ.get('TTS_DISABLED')!='1' and os.environ.get('SPEECH_PREWARM','1')!='0':
            threading.Thread(target=self._prewarm_speech,daemon=True).start()

        # Pre-warm Whisper sekali di latar belakang
        if _GLOBAL_WHISPER is None and not os.environ.get('TESTING'):
            threading.Thread(target=_get_whisper_model, daemon=True).start()

    def _update(self, job, **fields):
        with self.lock:
            old_message=job.get('message')
            job.update(fields)
        if 'message' in fields and fields['message']!=old_message:
            # Status teknis tetap tersedia di terminal, bukan di panel pengunjung.
            print(f"[VOICE {job['phase']}] {fields['message']}",flush=True)

    def start(self, text=None):
        with self.lock:
            if self.busy:
                raise ValueError('Robot masih memproses. Tunggu jawaban selesai.')
            self.stop_announcement()
            if len(self.jobs)>30:
                self.jobs = {k:v for k,v in self.jobs.items() if not v.get('done')}
            job = {'id':uuid.uuid4().hex,'phase':'listening' if text is None else 'thinking',
                   'message':'Robot sedang mendengarkan… Silakan berbicara.', 'done':False,
                   '_stop':threading.Event(), '_cancel':threading.Event()}
            self.jobs[job['id']] = job
            self.busy = True
        threading.Thread(target=self._worker,args=(job,text),daemon=True).start()
        return {'id':job['id']}

    def get_job(self, job_id):
        with self.lock:
            if job_id not in self.jobs:
                raise ValueError('Interaksi tidak ditemukan.')
            return {k:v for k,v in self.jobs[job_id].items() if not k.startswith('_')}

    def stop_job(self, job_id, cancel=False):
        with self.lock:
            job=self.jobs.get(job_id)
            if job:
                job['_stop'].set()
                if cancel:
                    job['_cancel'].set()
        return {'ok':True}

    def _record(self,job):
        """Rekam satu ucapan dari mikrofon persisten (akhir ucapan dideteksi otomatis), lalu ubah ke teks."""
        import mic
        import numpy as np
        try:
            audio=mic.listener().record(job['_stop'],job['_cancel'],
                max_s=float(os.environ.get('RECORD_SECONDS','8')),no_speech_s=float(os.environ.get('MIC_NO_SPEECH_S','7')),
                hang_s=float(os.environ.get('MIC_HANG_S','0.6')),min_speech_s=float(os.environ.get('MIC_MIN_SPEECH_S','0.3')))
        except mic.MicError as exc:
            raise RuntimeError(f'Mikrofon belum bisa dibuka: {exc}') from exc
        if audio is None or job['_cancel'].is_set():
            return None
        if len(audio)<3200:
            raise mic.NoSpeech()
        peak=float(np.abs(audio).max())
        if peak>0: audio=(audio*min(0.7/peak,12.0)).astype(np.float32)  # peredam derau tanpa gain: samakan level untuk Whisper (SNR tidak berubah)
        job['_t_rec_end']=time.monotonic()
        self._update(job,phase='transcribing',message='Mengubah suara menjadi teks…')
        nicks=', '.join(row[2] for row in DOSEN)
        prompt='Nama dosen kampus: '+', '.join(row[2] for row in DOSEN)+'. Teknik Komputer, Teknik Elektro, Lobi. Contoh ucapan: Antar saya ke Pak Sus. Antarkan saya ke Lobi. Pak Yani ada di ruangan mana?'
        hot=nicks+', Lobi, antar, antarkan, ruang dosen'
        segs=None
        if remote_voice.available():   # laptop (GPU, model lebih besar) lebih dulu; gagal -> proses lokal di Jetson
            segs=remote_voice.stt(audio,prompt=prompt,hotwords=hot)
            if segs is None:print('[STT] laptop tidak menjawab; memakai Whisper di robot.',flush=True)
        if segs is None:
            model = _get_whisper_model()
            opts=dict(language='id',beam_size=1,best_of=1,temperature=0.0,vad_filter=True,vad_parameters=dict(min_silence_duration_ms=250),
                      condition_on_previous_text=False,initial_prompt=prompt,no_speech_threshold=0.6)
            try:
                raw,_=model.transcribe(audio,hotwords=hot,**opts)
            except TypeError:  # faster-whisper lama tanpa hotwords
                raw,_=model.transcribe(audio,**opts)
            segs=[dict(text=s.text,avg_logprob=s.avg_logprob,no_speech_prob=s.no_speech_prob,compression_ratio=s.compression_ratio) for s in raw]
        job['_t_stt_end']=time.monotonic()
        info=getattr(mic.listener(),'last_info',None) or {}
        kept=self._clean_transcript(' '.join(self._keep_segments(segs,info.get('margin'))).strip())
        if kept:
            try:
                fixed=koreksi_nama(kept)
                if fixed!=kept:print(f'[STT] koreksi nama: "{kept}" -> "{fixed}"',flush=True)
                kept=fixed
            except Exception as exc:print(f'[STT] koreksi nama dilewati: {exc}',flush=True)   # gagal koreksi tidak boleh menggagalkan ucapan
        print('[STT] '+('; '.join(f"lp={x['avg_logprob']:.2f} nsp={x['no_speech_prob']:.2f} \"{x['text'].strip()[:40]}\"" for x in segs) or '(kosong)')+('' if kept else '  -> DIBUANG'),flush=True)
        return kept

    @staticmethod
    def _keep_segments(segs,margin=None):
        """Buang bacaan yang tidak yakin (khas halusinasi pada derau): log-prob rendah / berulang / dianggap bukan ucapan."""
        cut=-1.2 if margin is None or margin>=1.5 else -1.0   # ucapan yang tingkatnya hanya tipis di atas batas (bisa suara latar/lagu): pengenal harus lebih yakin
        out=[]
        for s in segs:
            lp=s['avg_logprob']
            if lp<cut or s['compression_ratio']>2.4 or (s['no_speech_prob']>0.7 and lp<-0.8):continue
            low=re.sub(r'[^\w\s]','',s['text'].casefold()).strip()
            if low in HALUSINASI_WHISPER and lp<-0.7:continue   # kalimat khas halusinasi Whisper pada derau/musik ('Terima kasih'), bukan ucapan sungguhan
            out.append(s['text'].strip())
        return out

    @staticmethod
    def _clean_transcript(text):
        """Buang keluaran khas halusinasi Whisper (pengulangan kata tanpa henti)."""
        words=text.lower().replace(',',' ').replace('.',' ').split()
        if len(words)>=8 and len(set(words))/len(words)<0.3:
            return ''
        bigrams=[tuple(words[i:i+2]) for i in range(len(words)-1)]
        if len(bigrams)>=6 and max(bigrams.count(b) for b in set(bigrams))>=3:   # 'Siapa, Rian' berulang: halusinasi pada derau
            return ''
        return text

    def _worker(self,job,text):
        from_mic=text is None   # ucapan dari mikrofon (bukan teks ketikan)
        try:
            if text is None:
                # Jangan rekam sebelum ucapan tombol yang dibatalkan selesai berhenti.
                with self.audio_lock:
                    if job['_cancel'].is_set(): return
                    text=self._record(job)
            if job['_cancel'].is_set(): return
            if not text or not text.strip():
                raise (_Unclear() if from_mic else _NoSpeech())   # dari mikrofon: ada suara tetapi hasil kosong/tidak yakin -> minta diulang; ketikan kosong -> diam
            self._update(job,phase='thinking',text=text,message=f'Saya mendengar: “{text}”\nMemproses…')
            from llm_robot import proses_perintah
            ready=threading.Event()
            def filler():  # jawaban lambat (LLM): langsung beri respons singkat dari cache
                if ready.wait(float(os.environ.get('FILLER_DELAY','2.5'))) or job['_cancel'].is_set():return
                try:self.speak(random.choice(FILLERS),job['_cancel'])
                except Exception as exc:print(f'Kata jeda belum terputar: {exc}',flush=True)
            if os.environ.get('TTS_DISABLED')!='1' and os.environ.get('FILLER_DELAY','2.5')!='off':
                threading.Thread(target=filler,daemon=True).start()
            t_llm0=time.monotonic()
            try:
                with self.dialog_lock:
                    if job['_cancel'].is_set(): return
                    result=proses_perintah(text,gunakan_suara=False)
            finally:
                ready.set()
            t_llm1=time.monotonic()
            if job['_cancel'].is_set(): return
            result=self._start_voice_navigation(result,job)
            if result.get('intent')=='cancel':
                with self.lock:
                    moving=bool(self.navigation and self.navigation['status'] in ('preparing','starting','navigating'))
                if moving:
                    status=self.cancel_nav(speak=False)['status']  # jawaban suara menggantikan ucapan batal
                    if status!='cancelled':
                        result=dict(result,reply='Sedang saya hentikan ya. Mohon tunggu sebentar.')
            if job['_cancel'].is_set(): return
            self._update(job,phase='speaking',result=result,message=result['reply'])
            print(f"\nAnda: {text}\nIntent: {result['intent']}\nRobot: {result['reply']}",flush=True)
            self.first_audio_at=None
            try:
                self.speak(result['reply'],job['_cancel'])
                t0=job.get('_t_rec_end');t1=job.get('_t_stt_end');fa=self.first_audio_at
                if t0 and t1 and fa:  # waktu tiap tahap (untuk menyetel respons)
                    print(f"[WAKTU] Whisper {t1-t0:.1f}s | jawaban {t_llm1-t_llm0:.1f}s | suara mulai {fa-t_llm1:.1f}s setelah jawaban | "
                          f"dari ucapan selesai sampai suara pertama {fa-t0:.1f}s",flush=True)
            except Exception as exc:
                self._update(job,tts_error=str(exc))
                print(f'TTS: {exc}',flush=True)
            if job['_cancel'].is_set(): return
            self.voice_streak=0;self.unclear_streak=0
            self._update(job,phase='done',done=True)
        except _NoSpeech:
            self.voice_streak+=1   # tidak ada yang bicara: layar tetap tenang (tanpa pesan galat); setelah 2 ronde layar kembali ke awal
            self._update(job,phase='cancelled',done=True)
        except _Unclear:
            self.unclear_streak+=1
            again=self.unclear_streak>=2
            reply=UNCLEAR_AGAIN_TEXT if again else random.choice(UNCLEAR_TEXTS)
            if again:self.voice_streak=2   # sudah 2x tidak jelas: setelah ucapan selesai layar kembali ke awal
            print(f'[VOICE] ucapan tidak jelas ({self.unclear_streak}x): minta diulang.',flush=True)
            try:
                if not job['_cancel'].is_set():
                    self._update(job,phase='speaking',result={'intent':'chat','reply':reply,'destination':None},message=reply)
                    self.speak(reply,job['_cancel'])
            except Exception as exc:
                print(f'TTS: {exc}',flush=True)
            if again:self.unclear_streak=0
            self._update(job,phase='done',done=True)
        except Exception as exc:
            self.voice_streak+=1
            print(f'[VOICE] gagal: {exc}',flush=True)  # detail teknis hanya di log
            self._update(job,phase='error',error='Maaf, saya belum bisa mendengar dengan jelas. Silakan coba lagi atau pilih lewat layar ya.',
                         message='Maaf, saya belum bisa mendengar dengan jelas. Silakan coba lagi atau pilih lewat layar ya.',done=True)
        finally:
            self._release_voice_nav(job)  # ucapan selesai -> robot berangkat (atau batal bila interaksi dibatalkan)
            if job['_cancel'].is_set():
                self._update(job,phase='cancelled',done=True)
            with self.lock:
                self.busy=False

    def _run(self,args,event,stdin=None):
        proc=subprocess.Popen(args,stdin=subprocess.PIPE if stdin is not None else None,
                              stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        if stdin is not None:
            proc.stdin.write(stdin.encode('utf-8'));proc.stdin.close()
        until=time.monotonic()+90
        while proc.poll() is None:
            if event.wait(.05) or time.monotonic()>until:
                proc.terminate()
                try: proc.wait(timeout=3)
                except subprocess.TimeoutExpired: proc.kill();proc.wait()
                if event.is_set(): return False
                raise RuntimeError('Proses TTS melewati batas waktu.')
        if proc.returncode:
            raise RuntimeError(f'{args[0]} gagal (kode {proc.returncode}).')
        return True

    def _synth_async(self,part,event=None):
        """Future jalur audio untuk satu kalimat: dari cache, atau sintesis di kolam 1 pekerja; sintesis yang sama tidak dikerjakan dua kali."""
        import supertonic_tts as st
        from concurrent.futures import Future
        with self.synth_lock:
            if st.is_cached(part):
                f=Future();f.set_result(st.cache_path(part));return f
            f=self.synth_inflight.get(part)
            if f is not None and not f.cancelled():return f
            live=int(os.environ.get('SUPERTONIC_LIVE_STEPS','8'))
            def job():
                if event is not None and event.is_set():return None   # ucapan sudah dibatalkan
                if st.is_cached(part):return st.cache_path(part)
                if remote_voice.available():   # laptop: kualitas penuh & jauh lebih cepat; gagal -> sintesis lokal (langkah lebih sedikit)
                    dest=st.cache_path(part)
                    if remote_voice.tts(part,dest,steps=int(os.environ.get('VOICE_REMOTE_STEPS','24'))):return dest
                return st.synthesize_to_file(part,steps=live)
            f=self.synth_pool.submit(job);self.synth_inflight[part]=f
            f.add_done_callback(lambda _f,p=part:self.synth_inflight.pop(p,None))
            return f

    def _prefetch_speech(self,text,event):
        """Mulai mensintesis jawaban SEKARANG (selagi kata jeda masih diputar), bukan setelah giliran putar tiba."""
        if os.environ.get('TTS_DISABLED')=='1' or not text or not text.strip():return
        if getattr(self._speak_unlocked,'__func__',None) is not Backend._speak_unlocked:return   # uji: pemutar diganti
        try:
            for part in self._sentences(text):self._synth_async(part,event)
        except Exception as exc:
            print(f'[TTS prefetch] {exc}',flush=True)

    def speak(self,text,event):
        # Satu pemutar/file audio aktif; klik manual dan jawaban suara tidak bertumpuk.
        self._prefetch_speech(text,event)
        with self.audio_lock:
            if event.is_set(): return
            return self._speak_unlocked(text,event)

    _ABBR={'dr','prof','ir','st','s','m','mt','ph','kom','eng','si','phil','sst'}

    @classmethod
    def _sentences(cls,text):
        """Pecah per kalimat agar kalimat pertama segera diucapkan; gelar seperti 'Dr.' tidak dipotong."""
        parts,start=[],0
        for m in re.finditer(r'([.!?])\s+(?=[A-Z])',text):
            word=re.findall(r'(\w+)$',text[start:m.start()])
            if m.group(1)=='.' and word and word[0].casefold() in cls._ABBR:continue
            parts.append(text[start:m.end()].strip());start=m.end()
        parts.append(text[start:].strip())
        return [x for x in parts if x]

    def _speak_unlocked(self,text,event):
        """Putar ucapan; selama itu mikrofon 'di-hush' agar suara robot sendiri tidak dihitung sebagai keramaian/ucapan."""
        import mic
        lst=mic.listener() if not os.environ.get('TESTING') else None
        if lst:lst.hush(True)
        try:
            return self._play_speech(text,event)
        finally:
            if lst:lst.hush(False)

    def _play_speech(self,text,event):
        """Suara robot (Supertonic, suara "cleo"). Kalimat di cache diputar seketika; kalimat baru (jawaban LLM) disintesis per kalimat
        dengan langkah lebih sedikit (SUPERTONIC_LIVE_STEPS) sambil kalimat sebelumnya diputar."""
        if os.environ.get('TTS_DISABLED')=='1' or not text or not text.strip(): return
        if event.is_set(): return
        try:
            import supertonic_tts as st
            if st.is_cached(text):
                if self.first_audio_at is None:self.first_audio_at=time.monotonic()
                st.play_audio_file(st.cache_path(text),event);return
            parts=self._sentences(text)
            futures=[self._synth_async(p,event) for p in parts]   # semua kalimat antre berurutan; yang sudah dimulai tidak diulang
            for fut in futures:
                path=fut.result()
                if event.is_set() or path is None:return
                if self.first_audio_at is None:self.first_audio_at=time.monotonic()
                st.play_audio_file(path,event)
        except Exception as exc:
            print(f"[Supertonic TTS Error] {exc}", flush=True)

    def stop_announcement(self):
        with self.lock:
            if self.announcement_event:self.announcement_event.set()
            try:
                import supertonic_tts
                supertonic_tts.stop_playback()
            except Exception:
                pass
        return {'ok':True}

    def announce(self,text,kind='manual',on_done=None):
        """Ucapkan kalimat tombol. on_done dipanggil setelah ucapan selesai/berhenti/gagal (mis. robot baru berangkat)."""
        with self.lock:
            self.stop_announcement()
            # Tombol manual menggantikan dialog suara yang sedang berjalan.
            for job in self.jobs.values():
                if not job.get('done'):
                    job['_cancel'].set();job['_stop'].set()
            event=threading.Event()
            self.announcement_event=event
            record={'id':uuid.uuid4().hex,'text':text,'kind':kind,'status':'queued'}
            self.announcement=record
        def worker():
            try:
                with self.audio_lock:
                    if event.is_set():
                        record['status']='cancelled';return
                    record['status']='speaking'
                    print(f'UCAPAN TOMBOL [{kind}]: {text}',flush=True)
                    self._speak_unlocked(text,event)
                record['status']='cancelled' if event.is_set() else 'done'
            except Exception as exc:
                record.update(status='error',error=str(exc))
                print(f'Suara tombol belum berhasil: {exc}',flush=True)
            finally:
                if on_done:on_done()
        threading.Thread(target=worker,daemon=True).start()
        return {'ok':True,'id':record['id'],'text':text}

    @staticmethod
    def manual_text(kind,key=None,name=None):
        """Kalimat tombol/ketukan di layar (satu tempat, agar bisa di-cache lebih dulu)."""
        departments={'computer':'Teknik Komputer','electrical':'Teknik Elektro'}
        if kind=='welcome':
            return f'Halo, selamat datang di Telkom University Surabaya! Saya {NAMA}, robot pemandu kampus. Mau saya antar ke ruang dosen? Silakan pilih tujuan di layar, atau ketuk Berbicara kalau ingin ngobrol dulu.'
        if kind=='destinations':
            return 'Silakan pilih tujuannya ya. Ada jurusan Teknik Komputer, Teknik Elektro, atau Lobi.'
        if kind=='talk':
            return 'Silakan, saya mendengarkan.'
        if kind=='department' and key=='computer':
            return 'Teknik Komputer ya. Silakan pilih dosen yang ingin Anda temui di layar.'
        if kind=='department' and key=='electrical':
            return 'Teknik Elektro ya. Silakan pilih dosen yang ingin Anda temui di layar.'
        if kind=='department' and key=='lobby':
            return 'Lobi utama ya. Tekan Mulai Navigasi, nanti saya antar.'
        if kind=='lecturer' and key in departments:
            matches=[row for row in DOSEN if row[0]==key and row[1]==name]
            if not matches:
                raise ValueError('Pilih dosen yang terdaftar di jurusan ini.')
            return f'Anda memilih {matches[0][2]}, {name}. Tekan Mulai Navigasi, nanti saya antar ke meja beliau.'
        if kind=='robot_touch':
            return f'Halo, saya {NAMA}, robot pemandu Telkom University Surabaya. Ada yang bisa saya bantu?'
        raise ValueError('Pilihan ucapan tidak valid.')

    def manual_selection(self,kind,key=None,name=None):
        if kind=='robot_touch':
            with self.lock:
                if self.announcement and self.announcement.get('status') in {'queued', 'speaking'}:
                    return {'ok': True, 'ignored': True}
        if kind=='talk':self.voice_streak=0;self.unclear_streak=0  # masuk layar Berbicara: mulai mendengarkan otomatis lagi
        if kind=='talk' and not os.environ.get('TESTING'):
            def _warm_mic():
                try:
                    import mic
                    mic.listener().ensure_open()
                except Exception as exc:
                    print(f'[MIC] belum siap: {exc}',flush=True)
            threading.Thread(target=_warm_mic,daemon=True).start()
        return self.announce(self.manual_text(kind,key,name),kind)

    def _start_voice_navigation(self,result,job=None):
        """Jalur suara: tujuan DIPERIKSA sebelum ucapan 'saya antar'; ditolak -> ucapkan alasannya, bukan 'ikuti saya'.
        Robot baru berangkat setelah jawaban suara selesai diucapkan (lihat _release_voice_nav)."""
        dest=result.get('destination')
        key=WAYPOINT_KEYS.get((dest or {}).get('waypoint'))
        if result.get('intent')!='navigate' or not key:
            return result
        name=dest.get('target_name') or result.get('target_name') or 'Lobi'
        try:
            nav=self.navigate(key,name,speak=False,claim=True)
            if job is not None:job['_nav_id']=nav['id']
        except NavFailed as exc:
            return {'intent':'nav_failed','reply':str(exc),'destination':None}
        except ValueError:
            pass  # validasi lama; UI menanganinya seperti sebelumnya
        return result

    def _release_voice_nav(self,job):
        """Setelah jawaban suara selesai: berangkat. Bila interaksi dibatalkan (ketukan lain), batalkan keberangkatan."""
        nav_id=job.pop('_nav_id',None)
        if not nav_id:return
        with self.lock:
            nav=self.navigation
            mine=bool(nav and nav['id']==nav_id and nav['status']=='preparing')
        if not mine:return
        if job['_cancel'].is_set():
            self.cancel_nav(speak=False)
        else:
            nav['_go'].set()

    def navigate(self,key,name=None,speak=True,claim=False,home=False):
        """Urutan robot pemandu: periksa tujuan -> ucapkan pengantaran sampai selesai -> jeda singkat -> berangkat (goal Nav2).
        Kembali segera dengan status 'preparing'; layar pindah ke 'Sedang Mengantar' selama robot berbicara."""
        points={'computer':'wp_komputer','electrical':'wp_elektro','lobby':'wp_lobi'}
        if key not in points:raise ValueError('Jurusan tujuan tidak valid.')
        if key!='lobby':
            valid=[row[1] for row in DOSEN if row[0]==key]
            if name not in valid:raise ValueError('Pilih dosen yang terdaftar di jurusan ini.')
        with closing(sqlite3.connect(DB)) as c, c:
            row=c.execute('SELECT nama_ruangan,waypoint FROM ruangan WHERE waypoint=? AND aktif=1',(points[key],)).fetchone()
        if not row:raise ValueError('Waypoint tidak tersedia.')
        with self.lock:
            cur=self.navigation
            returning=bool(cur and cur.get('return') and cur['status'] in ACTIVE_NAV and not home and key!='lobby')
        if returning:  # robot sedang pulang ke lobi, lalu ada tujuan baru: hentikan perjalanan pulang dulu
            self.cancel_nav(speak=False)
            for _ in range(40):
                with self.lock:
                    if not self.navigation or self.navigation['status'] not in ACTIVE_NAV:break
                time.sleep(0.25)
        with self.nav_lock:  # satu goal per interaksi; permintaan ganda tidak membuat goal kedua
            now=time.monotonic()
            with self.lock:
                nav=self.navigation
                claimed=self.nav_claim
                if (not claim and speak is False and claimed and claimed[:2]==(key,name) and now-claimed[2]<30
                        and nav and nav['id']==claimed[3]):
                    self.nav_claim=None  # UI menyusul perjalanan yang sudah disiapkan oleh jalur suara
                    return self._public(nav)
                if nav and nav['status'] in ACTIVE_NAV:
                    if nav['key']==key and nav['name']==name and nav['status']!='cancelling':
                        return self._public(nav)
                    raise NavFailed('Robot sedang mengantar. Tunggu atau batalkan perjalanan lebih dulu.')
            nick=next((r[2] for r in DOSEN if r[1]==name),None) if key!='lobby' else None
            first_bt=None
            preview=None
            refreshes=int(os.environ.get('NAV_CHECK_REFRESH','5'))
            attempt=0
            while True:
                try:
                    preview=self.controller.check_goal(row[1],target=nick)  # sebelum berkata 'saya antar'
                    exc=None
                    break
                except NavError as e:
                    exc=e
                if exc.reason in ('no_path','goal_blocked') and attempt<refreshes:
                    # 'tidak ada jalur' sering hanya tanda rintangan lama (orang sudah lewat) yang belum terhapus: bersihkan lalu periksa lagi
                    attempt+=1
                    print(f'COSTMAP MUNGKIN BASI: dibersihkan & diperiksa ulang ({attempt}/{refreshes})',flush=True)
                    if attempt==1 and speak:self.announce(WAIT_TEXT,'wait')
                    self.controller.clear_costmaps()
                    time.sleep(float(os.environ.get('NAV_CLEAR_SETTLE','1.5')))  # LiDAR memasang ulang rintangan yang benar-benar ada
                    continue
                break
            if exc is not None and exc.reason=='no_path' and os.environ.get('NAV_FALLBACK','1')!='0':
                try:  # DBL-GNG tidak punya rute (mis. celah sempit): planner grid Nav2 sebagai cadangan, hanya untuk perjalanan ini
                    preview=self.controller.check_goal(row[1],target=nick,planner='nav2')
                    first_bt='nav2'
                    print('CADANGAN PLANNER NAV2: DBL-GNG tidak punya rute sejak awal; perjalanan ini memakai planner grid Nav2 (controller tetap MPPI).',flush=True)
                    exc=None
                except NavError:
                    pass
            if exc is not None:
                print(f'NAVIGASI TIDAK BISA DIMULAI: {name or row[0]} -> {row[1]}: {exc}',flush=True)
                if speak:self.announce(str(exc),'failure')  # tombol manual: alasan diucapkan, bukan hanya di layar
                raise NavFailed(str(exc))
            own_point=bool(nick and nick in getattr(self.controller,'available_targets',lambda:[])())
            goal_xy=None
            coords=getattr(self.controller,'_coordinates',None)
            if coords:  # titik tujuan untuk peta (sudah lolos pemeriksaan di atas)
                try:
                    gx,gy,_=coords(row[1],nick,quiet=True);goal_xy=[gx,gy]
                except Exception:
                    pass
            nav_id=uuid.uuid4().hex
            go=threading.Event()
            with self.lock:
                self.navigation={'id':nav_id,'goal_id':None,'key':key,'name':name,'waypoint':row[1],'target':nick,
                                 'room':row[0],'place':'Lobi' if key=='lobby' else (f'meja {nick}' if own_point else f'ruang dosen {JURUSAN.get(key,row[0])}'),
                                 'started':None,'status':'preparing','simulation':self.controller.simulation,'_go':go,'bt':first_bt,'goal_xy':goal_xy,'_preview':preview,'return':bool(home)}
                if claim:self.nav_claim=(key,name,time.monotonic(),nav_id)
                nav=self.navigation
                result=self._public(nav)
        print(f"NAVIGASI {'SIMULASI' if self.controller.simulation else 'NYATA'} disiapkan: {name or row[0]} -> {row[1]}",flush=True)
        threading.Thread(target=self._depart,args=(nav,),daemon=True).start()
        if speak:
            if key=='lobby':
                text=LOBBY_TEXT
            else:
                jurusan='Teknik Komputer' if key=='computer' else 'Teknik Elektro'
                text=ucapan_navigasi(name,jurusan)
            self.announce(text,'navigation',on_done=go.set)
        elif not claim:
            go.set()  # tanpa ucapan dari sini: langsung berangkat
        return result

    def _depart(self,nav):
        """Tunggu ucapan pengantaran selesai, jeda sebentar, lalu kirim goal. Dibatalkan di tahap ini = robot tidak bergerak."""
        nav['_go'].wait(float(os.environ.get('NAV_SPEECH_WAIT_MAX','25')))
        time.sleep(float(os.environ.get('NAV_DEPART_PAUSE','0.4')))
        with self.lock:
            if self.navigation is not nav or nav['status']!='preparing':return  # dibatalkan sebelum berangkat
            nav['status']='starting'
        self._launch(nav)

    def _launch(self,nav):
        """Kirim goal (percobaan pertama atau ulang). Gagal dikirim -> status gagal + alasan diucapkan."""
        attempt=nav.get('retries',0);jeda=nav.get('resumes',0)
        goal_id=nav['id'] if attempt==0 and jeda==0 else f"{nav['id']}-ulang{attempt}"+(f"-jeda{jeda}" if jeda else '')
        try:
            self.controller.send_goal(goal_id,nav['waypoint'],nav['name'] or nav['room'],target=nav['target'],bt=nav.get('bt'))
        except NavError as exc:
            print(f'NAVIGASI GAGAL DIMULAI: {nav["name"] or nav["room"]}: {exc}',flush=True)
            with self.lock:
                if nav['status'] in ('starting','cancelling'):
                    cancelled=nav['status']=='cancelling'
                    nav['status']='cancelled' if cancelled else 'failed'
            if nav['status']=='failed':self.announce(str(exc),'failure')
            elif nav['status']=='cancelled' and nav.get('_announce_cancel',True):self.announce(CANCEL_TEXT,'cancel')
            return
        cancel_now=False
        with self.lock:
            nav['goal_id']=goal_id;nav['started']=nav['started'] or time.monotonic()
            if nav['status']=='starting':
                nav['status']='navigating'
            else:
                cancel_now=nav['status']=='cancelling'  # 'Batalkan' ditekan saat goal sedang dikirim
            start_monitor=not nav.get('_monitor')
            nav['_monitor']=True
        print(f"NAVIGASI {'SIMULASI' if self.controller.simulation else 'NYATA'}: berangkat ke {nav['name'] or nav['room']} (goal diterima{', percobaan ulang '+str(attempt) if attempt else ''})",flush=True)
        if start_monitor:
            threading.Thread(target=self._monitor,args=(nav,),daemon=True).start()
        if cancel_now:
            self._finish_cancel(nav,goal_id,nav.get('_announce_cancel',True))

    def _monitor(self,nav):
        """Pengamat perjalanan (tidak bergantung layar): tiba/gagal/coba ulang, permisi saat terhalang orang, terima kasih."""
        while True:
            with self.lock:
                if self.navigation is not nav or nav['status'] not in ACTIVE_NAV:break
                goal_id=nav['goal_id'] if nav['status']=='navigating' else None
            if goal_id:
                for ev in self.controller.pop_events(goal_id):
                    self._trip_event(nav,ev)
            self.nav_status()
            time.sleep(0.25)

    def _trip_event(self,nav,ev):
        now=time.monotonic()
        if ev=='person_blocking':
            n=nav.get('permisi',0)
            nav['permisi']=n+1;nav['last_permisi']=now
            print(f'TERHALANG ORANG: permisi ke-{n+1}',flush=True)
            self.announce(PERMISI_TEXTS[min(n,len(PERMISI_TEXTS)-1)],'permisi')
        elif ev=='resumed' and now-nav.get('last_permisi',-1e9)<45:
            self.announce(THANKS_TEXT,'thanks')
        elif ev=='stuck':
            print('PERJALANAN TERTAHAN: recovery Nav2 berjalan',flush=True)
            if nav.get('stuck_said',0)<2:  # tidak cerewet: paling banyak 2 kali per perjalanan
                nav['stuck_said']=nav.get('stuck_said',0)+1
                self.announce(STUCK_TEXT,'stuck')

    def _retry(self,nav,say=True):
        """Goal gagal di tengah jalan (bukan dibatalkan) atau dilanjutkan setelah jeda: periksa & rencana ulang, lalu lanjut."""
        if say:self.announce(RETRY_TEXT,'retry')
        time.sleep(float(os.environ.get('NAV_RETRY_DELAY','2.0')))
        with self.lock:
            if self.navigation is not nav:return
            if nav['status']=='cancelling':  # 'Batalkan' ditekan selama jeda: belum ada goal baru, robot diam
                nav['status']='cancelled';speak=nav.get('_announce_cancel',True)
            elif nav['status']!='starting':return
            else:speak=None
        if speak is not None:
            if speak:self.announce(CANCEL_TEXT,'cancel')
            return
        # Jalan tertutup sementara (orang/kursi): bersihkan costmap lama, periksa ulang dengan sabar sampai NAV_WAIT_OPEN detik.
        # DBL-GNG tetap utama; setelah NAV_GNG_PATIENCE detik DBL-GNG masih buntu, planner grid Nav2 dipakai sebagai cadangan
        # untuk perjalanan ini saja (NAV_FALLBACK=0 mematikan cadangan).
        start=time.monotonic()
        deadline=start+float(os.environ.get('NAV_WAIT_OPEN','180'))
        waited=False
        # DBL-GNG baru saja gagal di tengah jalan (mis. celah lebih sempit dari jarak antar node graf): coba planner grid
        # Nav2 lebih dulu, jangan ulangi DBL-GNG di tempat yang sama. Bila cadangan yang gagal, kembali ke DBL-GNG.
        try_nav2_first=nav.get('bt') is None and os.environ.get('NAV_FALLBACK','1')!='0'
        nav['bt']=None
        while True:
            self.controller.clear_costmaps()
            time.sleep(float(os.environ.get('NAV_CLEAR_SETTLE','1.5')))  # costmap terisi lagi dari LiDAR sekarang
            with self.lock:
                if self.navigation is not nav:return
                if nav['status']=='cancelling':
                    nav['status']='cancelled';speak=nav.get('_announce_cancel',True)
                elif nav['status']!='starting':return
                else:speak=None
            if speak is not None:
                if speak:self.announce(CANCEL_TEXT,'cancel')
                return
            if try_nav2_first:
                try_nav2_first=False
                try:
                    self.controller.check_goal(nav['waypoint'],target=nav['target'],planner='nav2')
                    nav['bt']='nav2'
                    print('CADANGAN PLANNER NAV2: DBL-GNG gagal di tengah jalan; perjalanan ini dilanjutkan dengan planner grid Nav2 (controller tetap MPPI).',flush=True)
                    break
                except NavError:
                    pass
            try:
                self.controller.check_goal(nav['waypoint'],target=nav['target'],planner='gng')
                break
            except NavError as exc:
                if (exc.reason=='no_path' and os.environ.get('NAV_FALLBACK','1')!='0'
                        and time.monotonic()-start>=float(os.environ.get('NAV_GNG_PATIENCE','8'))):
                    try:
                        self.controller.check_goal(nav['waypoint'],target=nav['target'],planner='nav2')
                        nav['bt']='nav2'
                        print('CADANGAN PLANNER NAV2: DBL-GNG tidak menemukan rute; perjalanan ini dilanjutkan dengan planner grid Nav2.',flush=True)
                        break
                    except NavError:
                        pass
                if exc.reason in ('no_path','goal_blocked') and time.monotonic()<deadline:
                    if not waited:
                        waited=True
                        print('JALAN TERTUTUP SEMENTARA: menunggu jalan terbuka',flush=True)
                        self.announce(WAIT_TEXT,'wait');said=time.monotonic()
                    elif time.monotonic()-said>=float(os.environ.get('NAV_WAIT_REMIND','30')):
                        self.announce(WAIT_TEXT,'wait');said=time.monotonic()  # tetap memberi tahu selama menunggu lama
                    time.sleep(float(os.environ.get('NAV_WAIT_STEP','4')))
                    continue
                with self.lock:
                    if nav['status']!='starting':return
                    nav['status']='failed'
                print(f'NAVIGASI GAGAL setelah {nav.get("retries",0)} percobaan ulang: {exc}',flush=True)  # 'retries' tidak ada pada jalur lanjut-setelah-jeda
                self.announce(str(exc),'failure');return
        self._launch(nav)

    def _finish_cancel(self,nav,goal_id,speak):
        """Batalkan goal & tunggu Nav2 benar-benar berhenti; status 'cancelled' + ucapan batal tepat sekali."""
        confirmed=self.controller.cancel(goal_id)  # menunggu konfirmasi Nav2 (~3 dtk); watchdog mengulang bila belum
        end=time.monotonic()+30
        while not confirmed and time.monotonic()<end:
            if self.controller.poll(goal_id)['state'] in ('canceled','failed','rejected','succeeded'):
                confirmed=True;break
            time.sleep(0.3)
        if not confirmed:
            print('PERINGATAN: pembatalan belum dikonfirmasi Nav2; pengulangan berjalan. Siapkan e-stop.',flush=True)
            return False
        with self.lock:
            done=bool(self.navigation is nav and nav['status']=='cancelling')
            if done:nav['status']='cancelled'
        if done and speak:self.announce(CANCEL_TEXT,'cancel')
        return done

    @staticmethod
    def _public(nav):
        return {k:v for k,v in nav.items() if k!='goal_id' and not k.startswith('_')}

    @staticmethod
    def _return_enabled():
        return os.environ.get('RETURN_TO_LOBBY','0')=='1'

    def voice_ready(self):
        """Layar Berbicara memakai ini untuk mulai mendengarkan otomatis: robot tidak sedang berbicara/memproses & layar tidak dikunci."""
        with self.lock:
            speaking=bool(self.announcement and self.announcement.get('status') in ('queued','speaking')) or any(not j.get('done') for j in self.jobs.values())
            nav=self.navigation
            locked=bool(nav and nav.get('return') and nav['status'] in ACTIVE_NAV)
            return {'ready':not speaking and not locked,'streak':self.voice_streak}

    def touch(self):
        """Dipanggil tiap ada ketukan/permintaan dari layar: pengunjung masih aktif, jadi robot tidak pulang dulu."""
        self.last_touch=time.monotonic()
        self.go_idle_until=0.0   # layar disentuh: pengunjung masih ada, batalkan perintah kembali ke awal

    def _quiet_since(self,nav):
        """Detik monotonik terakhir ada aktivitas (ucapan, dialog suara, ketukan layar) sejak robot tiba. Dipanggil dengan self.lock."""
        if (self.announcement and self.announcement.get('status') in ('queued','speaking')) or any(not j.get('done') for j in self.jobs.values()):
            nav['_since']=time.monotonic()
        return max(nav['_since'],self.last_touch)

    def interaction_locked(self):
        """True selama robot pulang ke lobi: layar & suara tidak melayani pengunjung (robot tidak boleh dialihkan/diajak bicara)."""
        with self.lock:
            nav=self.navigation
            return bool(nav and nav.get('return') and nav['status'] in ACTIVE_NAV)

    def _begin_return(self,nav):
        """Mulai perjalanan pulang ke Lobi setelah pengunjung memilih 'sudah selesai' (atau batas waktu habis). Aman dipanggil ganda."""
        with self.lock:
            cur=self.navigation
            if cur and cur.get('return') and cur['status'] in ACTIVE_NAV:return self._public(cur)  # sudah pulang
            if nav is None or cur is not nav or nav['status']!='arrived' or nav.get('return') or nav['key']=='lobby':
                raise ValueError('Tidak ada perjalanan yang bisa diakhiri.')
            if nav.get('_return_started'):return self._public(nav)  # klik ganda saat jalur disiapkan
            nav['_return_started']=True;nav.pop('finish_error',None)
        try:
            new=self.navigate('lobby','Lobi',speak=False,home=True)
        except (NavFailed,ValueError) as exc:
            with self.lock:  # gagal siap: tetap di tempat, pengunjung bisa mencoba lagi; tidak otomatis mengulang
                nav['_return_started']=False;nav['_finish']='asking';nav['_since']=time.monotonic();nav['_auto_off']=True
                nav['finish_error']=str(exc)
            print(f'PULANG KE LOBI TIDAK BISA DIMULAI: {exc}',flush=True)
            self.announce(str(exc),'failure')
            raise ValueError(str(exc))
        print('PULANG KE LOBI: pengunjung selesai, robot kembali ke titik lobi.',flush=True)
        self.announce(HOME_TEXT,'return')
        return new

    def finish_trip(self,done):
        """Pilihan di layar setelah tiba: done=True -> robot kembali ke lobi; done=False -> robot menunggu di tempat."""
        if not self._return_enabled():raise ValueError('Fitur kembali ke lobi tidak aktif.')
        with self.lock:
            nav=self.navigation
        if done:return self._begin_return(nav)
        first=False
        with self.lock:
            if not nav or self.navigation is not nav or nav['status']!='arrived' or nav.get('return') or nav.get('_return_started'):
                raise ValueError('Tidak ada perjalanan yang menunggu pilihan.')
            if nav.get('_finish')!='waiting':
                nav['_finish']='waiting';nav['_since']=time.monotonic();nav.pop('finish_error',None);first=True
        if first:self.announce(ASK_MORE_TEXT,'manual')
        return self._public(nav)

    def _auto_return(self,nav):
        """Cadangan bila pengunjung pergi tanpa menekan apa pun: pulang sendiri setelah RETURN_AUTO_AFTER dtk
        (RETURN_WAIT_MAX dtk bila pengunjung memilih 'belum selesai'). Layar menampilkan hitung mundurnya."""
        while True:
            time.sleep(0.5)
            with self.lock:
                if self.navigation is not nav or nav['status']!='arrived' or nav.get('_return_started') or nav.get('_auto_off'):return
                limit=float(os.environ.get('RETURN_WAIT_MAX','60') if nav.get('_finish')=='waiting' else os.environ.get('RETURN_AUTO_AFTER','10'))
                if time.monotonic()-self._quiet_since(nav)>=limit:break  # hitung mundur baru jalan setelah robot diam & layar tidak disentuh
        try:
            self._begin_return(nav)
        except ValueError:
            pass

    def nav_status(self):
        notice_text=None;start_return=False
        with self.lock:
            nav=self.navigation
            if not nav:return {'status':'idle','simulation':self.controller.simulation}
            if nav['status']=='navigating' and nav['goal_id']:  # pembatalan diselesaikan oleh _finish_cancel
                polled=self.controller.poll(nav['goal_id'])
                state=polled['state']
                nav['distance']=polled.get('distance')
                if state=='succeeded' and nav['status']=='navigating':
                    nav['status']='arrived'
                    asks=self._return_enabled() and not nav.get('return') and nav['key']!='lobby'
                    if not nav.get('return'):  # tiba kembali di lobi: diam, tanpa ucapan
                        notice_text=(arrival_text(nav,asks),'arrival')
                    if asks:
                        nav['_since']=time.monotonic();start_return=True
                elif state=='canceled':
                    was_cancelling=nav['status']=='cancelling'
                    nav['status']='cancelled'
                    if was_cancelling and nav.get('_announce_cancel',True):notice_text=(CANCEL_TEXT,'cancel')
                elif state in ('failed','rejected') and nav.get('retries',0)<int(os.environ.get('NAV_RETRIES','5')):
                    nav['retries']=nav.get('retries',0)+1;nav['status']='starting'  # pulihkan sendiri, bukan langsung gagal
                    print(f"NAVIGASI TERHENTI ({polled.get('reason') or 'Nav2 gagal'}): percobaan ulang {nav['retries']}",flush=True)
                    threading.Thread(target=self._retry,args=(nav,),daemon=True).start()
                elif state in ('failed','rejected') or (state=='succeeded' and nav['status']=='cancelling'):
                    nav['status']='failed' if state!='succeeded' else 'arrived'
                    if nav['status']=='failed':
                        notice_text=(FAILURE_TEXT,'failure')
                        print(f"NAVIGASI GAGAL: {polled.get('reason')}",flush=True)
            result=self._public(nav)
            view=self.controller.view(nav['goal_id']) if nav.get('goal_id') else {'pose':getattr(self.controller,'pose',None),'path':None,'goal_xy':None}
            pose,path=view.get('pose'),view.get('path')
            if not path:  # robot masih bicara / goal belum terkirim: tampilkan jalur rencana dari pemeriksaan awal
                path=nav.get('_preview')
            if self.controller.simulation and nav.get('goal_xy'):  # uji tanpa robot: garis lurus dari Lobi
                gx,gy=nav['goal_xy'][:2]
                path=path or [[round(gx*i/10,2),round(gy*i/10,2)] for i in range(11)]
                pose=pose or {'x':0.0,'y':0.0,'yaw':math.atan2(gy,gx)}
            result['pose']=pose;result['path']=path;result['goal_xy']=view.get('goal_xy') or nav.get('goal_xy')
            if self._return_enabled() and nav['status']=='arrived' and not nav.get('return') and nav['key']!='lobby':
                # layar menanyakan 'sudah selesai?': asking | waiting | starting (jalur pulang sedang disiapkan)
                result['finish']='starting' if nav.get('_return_started') else nav.get('_finish','asking')
                if not nav.get('_return_started') and not nav.get('_auto_off'):
                    limit=float(os.environ.get('RETURN_WAIT_MAX','60') if result['finish']=='waiting' else os.environ.get('RETURN_AUTO_AFTER','10'))
                    result['auto_return_in']=max(0,int(limit-(time.monotonic()-self._quiet_since(nav))+0.999))
        if notice_text:self.announce(*notice_text)
        if start_return:threading.Thread(target=self._auto_return,args=(nav,),daemon=True).start()
        with self.lock:
            notice=self.announcement or {}
            result['arrival_speech_pending']=bool(result['status']=='arrived' and notice.get('kind')=='arrival'
                and notice.get('status') in {'queued','speaking'})
        return result

    def cancel_nav(self,speak=True,idle=False):
        """Batal di tahap mana pun: sebelum berangkat (robot diam), saat goal dikirim, atau saat berjalan.
        idle=True: layar kembali ke beranda karena tidak disentuh; itu tidak boleh membatalkan perjalanan pulang ke lobi."""
        with self.lock:
            nav=self.navigation
            if idle and nav and nav.get('return') and nav['status'] in ACTIVE_NAV:
                return {'ok':True,'status':nav['status']}
            stage=nav['status'] if nav else None
            held=bool(nav and stage=='navigating' and nav.get('_hold'))
            if held:  # robot sudah berhenti menunggu pengguna; tidak ada goal aktif -> batalkan perjalanan langsung
                nav['status']='cancelled';nav['_hold']=None;nav['hold']=False
            elif stage=='preparing':
                nav['status']='cancelled'
            elif stage=='starting':
                nav['status']='cancelling';nav['_announce_cancel']=speak  # _depart membatalkan begitu goal diterima
            elif stage=='navigating':
                nav['status']='cancelling';nav['_announce_cancel']=speak
            goal_id=nav['goal_id'] if stage=='navigating' and not held else None
        if held:
            if speak:self.announce(CANCEL_TEXT,'cancel')
        elif stage=='preparing':
            self.stop_announcement()  # hentikan ucapan 'saya antar'; robot belum bergerak
            if speak:self.announce(CANCEL_TEXT,'cancel')
        elif goal_id:
            if not self.controller.cancel(goal_id,wait=3.0):  # belum terkonfirmasi: lanjutkan di belakang, layar tidak menunggu
                print('Pembatalan menunggu konfirmasi Nav2...',flush=True)
                threading.Thread(target=self._finish_cancel,args=(nav,goal_id,speak),daemon=True).start()
            else:
                self._finish_cancel(nav,goal_id,speak)
        print(f'Pembatalan navigasi diproses (tahap: {stage or "-"}).',flush=True)
        with self.lock:
            return {'ok':True,'status':self.navigation['status'] if self.navigation else 'idle'}

    def nav_map(self):
        """Peta semantik untuk layar 'Sedang Mengantar': gambar + objek + titik tujuan (lihat src/nav_map.py)."""
        from nav_map import build_bundle
        yaml=os.environ.get('NAV_MAP_YAML','').strip()
        if not yaml or not Path(yaml).is_file():
            raise ValueError('Peta navigasi belum diatur (NAV_MAP_YAML).')
        wp=os.environ.get('NAV_WAYPOINTS') or str(BASE/'config'/'waypoints_real.json')
        return build_bundle(yaml,BASE/'config'/'semantic'/f'{Path(yaml).stem}.json',wp)

    def _warm_llm(self):
        t=time.monotonic()
        try:
            from llm_robot import panaskan_model
            panaskan_model()
            print(f'LLM siap ({time.monotonic()-t:.1f} s).',flush=True)
        except Exception as exc:
            print(f'Pemanasan LLM belum berhasil: {exc}',flush=True)

    def _unavailable_texts(self):
        """Pesan 'titik belum ada' untuk dosen tanpa koordinat (disiapkan suaranya agar langsung terdengar)."""
        coords=getattr(self.controller,'_coordinates',None)
        if coords is None:return []
        out=[]
        rooms={'computer':'wp_komputer','electrical':'wp_elektro'}
        for key,_,nick,_ in DOSEN:
            try:coords(rooms[key],nick,quiet=True)
            except NavError as exc:out.append(str(exc))
            except Exception:pass
        return list(dict.fromkeys(out))

    def _prewarm_speech(self):
        """Siapkan suara kalimat navigasi yang belum ada di cache Supertonic agar langsung terdengar."""
        try:
            import supertonic_tts
        except Exception as exc:
            print(f'Persiapan suara belum berhasil: {exc}',flush=True);return
        texts=[*FILLERS,*UNCLEAR_TEXTS,UNCLEAR_AGAIN_TEXT,*PERMISI_TEXTS,*FOLLOW_TEXTS,HOLD_TEXT,HOLD_REMIND_TEXT,RESUME_TEXT,ABANDON_TEXT,THANKS_TEXT,STUCK_TEXT,RETRY_TEXT,WAIT_TEXT,LOBBY_TEXT,HOME_TEXT,ASK_MORE_TEXT,CANCEL_TEXT,FAILURE_TEXT,'Sedang saya hentikan ya. Mohon tunggu sebentar.']
        texts+=[self.manual_text(k) for k in ('welcome','destinations','talk','robot_touch')]
        texts+=[self.manual_text('department',k) for k in ('computer','electrical','lobby')]
        texts+=[self.manual_text('lecturer',r[0],r[1]) for r in DOSEN]
        jurusan={'computer':'Teknik Komputer','electrical':'Teknik Elektro'}
        texts+=[ucapan_navigasi(name,jurusan[key]) for key,name,_,_ in DOSEN]
        ask=self._return_enabled()
        for r in DOSEN:  # meja dosen (titik sendiri) dan ruang dosen bersama (belum ada titik sendiri)
            for place in (f'meja {r[2]}',f'ruang dosen {JURUSAN[r[0]]}'):
                texts.append(arrival_text({'key':r[0],'target':r[2],'place':place},ask))
        texts.append(arrival_text({'key':'lobby','target':None,'place':'Lobi'},ask))
        texts+=self._unavailable_texts()
        from nav_controller import REASONS
        texts+=list(REASONS.values())+['Navigasi tidak menjawab. Silakan coba lagi.','Pengendali navigasi robot tidak tersedia. Silakan hubungi petugas.',
               'Perintah navigasi ditolak. Silakan coba lagi.','Robot sedang mengantar. Tunggu atau batalkan perjalanan lebih dulu.',
               'Peta navigasi berbeda dengan titik tujuan. Silakan hubungi petugas.',
               'Maaf, saya belum bisa mendengar dengan jelas. Silakan coba lagi atau pilih lewat layar ya.']
        try:
            from llm_robot import frasa_tetap
            texts+=frasa_tetap()
        except Exception:
            pass
        t=time.monotonic();baru=0
        for text in dict.fromkeys(texts):
            try:
                before=time.monotonic()
                if not supertonic_tts.is_cached(text):
                    if not (remote_voice.available() and remote_voice.tts(text,supertonic_tts.cache_path(text),steps=int(os.environ.get('SUPERTONIC_STEPS','24')),timeout=30)):
                        supertonic_tts.synthesize_to_file(text)
                baru+=time.monotonic()-before>0.2
            except Exception as exc:
                print(f'Cache suara dilewati: {exc!r}',flush=True)
        print(f'Suara siap: {len(set(texts))} kalimat ({baru} baru disintesis, {time.monotonic()-t:.1f} s).',flush=True)

    # ---------- robot berhenti saat pengguna tertinggal (kamera) ----------
    def hold_trip(self):
        """Pengguna yang dikunci hilang saat mengantar: batalkan goal Nav2 (robot berhenti) tetapi biarkan perjalanan 'hidup'
        (status tetap navigating + hold=True) agar bisa dilanjutkan bila pengguna kembali."""
        with self.lock:
            nav=self.navigation
            if not nav or nav['status']!='navigating' or nav.get('return') or nav.get('_hold') or not nav.get('goal_id'):return False
            goal_id=nav['goal_id']
            nav['_hold']={'since':time.monotonic(),'goal':goal_id};nav['hold']=True;nav['goal_id']=None  # nav_status tidak lagi memantau goal lama
        print('[PRESENCE] pengguna tertinggal: robot BERHENTI (goal dibatalkan, perjalanan ditahan)',flush=True)
        t0=time.monotonic()
        confirmed=self.controller.cancel(goal_id,wait=0.6)   # kirim batal segera; konfirmasi penuh dilanjutkan di latar belakang
        if self.controller.poll(goal_id)['state']=='succeeded':   # kebetulan sudah tiba: biarkan alur tiba yang biasa berjalan
            with self.lock:
                if self.navigation is nav and nav.get('_hold'):
                    nav['_hold']=None;nav['hold']=False;nav['goal_id']=goal_id
            return False
        self.announce(HOLD_TEXT,'hold')   # ucapan segera (tidak menunggu konfirmasi Nav2)
        if not confirmed:
            threading.Thread(target=self._confirm_stop,args=(goal_id,),daemon=True).start()
        else:
            print(f'[PRESENCE] berhenti terkonfirmasi Nav2 dalam {time.monotonic()-t0:.2f} dtk',flush=True)
        return True

    def _confirm_stop(self,goal_id):
        t0=time.monotonic();end=t0+30
        while time.monotonic()<end:
            if self.controller.poll(goal_id)['state'] in ('canceled','failed','rejected','succeeded'):
                print(f'[PRESENCE] berhenti terkonfirmasi Nav2 dalam {time.monotonic()-t0+0.6:.2f} dtk',flush=True)
                return
            time.sleep(0.2)
        print('[PRESENCE] PERINGATAN: robot belum terkonfirmasi berhenti setelah 30 dtk. Hentikan robot manual!',flush=True)

    def resume_trip(self):
        """Pengguna kembali: kirim ulang goal ke tujuan yang sama lewat jalur _retry (periksa jalur, bersihkan costmap, kirim)."""
        with self.lock:
            nav=self.navigation
            if not nav or nav['status']!='navigating' or not nav.get('_hold'):return False
            old=nav['_hold']['goal']
        if self.controller.poll(old)['state'] not in ('canceled','failed','rejected','succeeded'):
            return False   # goal lama belum benar-benar berhenti: jangan kirim goal baru dulu
        with self.lock:
            if self.navigation is not nav or not nav.get('_hold'):return False
            nav['_hold']=None;nav['hold']=False;nav['resumes']=nav.get('resumes',0)+1;nav['status']='starting'
        print('[PRESENCE] pengguna kembali: perjalanan dilanjutkan',flush=True)
        self.announce(RESUME_TEXT,'resume')
        threading.Thread(target=self._retry,args=(nav,False),daemon=True).start()
        return True

    def abandon_trip(self):
        """Pengguna tidak kembali: akhiri perjalanan (robot sudah diam) lalu pulang ke lobi bila fitur itu aktif."""
        with self.lock:
            nav=self.navigation
            if not nav or nav['status']!='navigating' or not nav.get('_hold'):return False
            nav['_hold']=None;nav['hold']=False;nav['status']='cancelled';nav['_announce_cancel']=False
        print('[PRESENCE] pengguna tidak kembali: perjalanan diakhiri',flush=True)
        if self._return_enabled():
            self.announce(ABANDON_TEXT,'abandon')
            try:
                self.navigate('lobby','Lobi',speak=False,home=True)
            except (NavFailed,ValueError) as exc:
                print(f'[PRESENCE] pulang ke lobi tidak bisa dimulai: {exc}',flush=True)
        return True

    # ---------- kehadiran pengguna (layanan kamera) ----------
    def _presence_init(self):
        """Kehadiran dari layanan kamera (opsional, PRESENCE_ENABLE=1). Gagal/mati -> robot berperilaku seperti tanpa kamera."""
        self.presence=self.presence_rx=self.presence_behavior=None
        self.ui_screen='';self.ui_seen=0.0;self.greet_id=0;self.go_idle_until=0.0;self._presence_seen={}
        self._presence_stop=threading.Event()
        if os.environ.get('PRESENCE_ENABLE','0')!='1':return
        try:
            from presence import Presence,Receiver,Behavior
            self.presence=Presence();self.presence_behavior=Behavior()
            self.presence_rx=Receiver(self.presence,log=lambda m:print(m,flush=True),busy_fn=self._robot_busy)
            self.presence_rx.start()   # gagal membuka port -> tetap jalan, hanya tanpa kehadiran
            threading.Thread(target=self._presence_loop,daemon=True).start()
        except Exception as exc:
            print(f'[PRESENCE] dimatikan: {exc!r}',flush=True);self.presence=None

    def _robot_busy(self):
        """Robot sedang DIPAKAI pengunjung? (sentuhan layar baru-baru ini, dialog suara, perjalanan/dialog tiba). Dilaporkan ke
        layanan kamera: kunci pengguna DIBUAT saat robot mulai dipakai dan dilepas bila tidak jadi/selesai dipakai. Ucapan robot
        sendiri (mis. sapaan) dan perjalanan pulang ke lobi tidak dihitung."""
        window=float(os.environ.get('PRESENCE_BUSY_TOUCH_S','10') or 10)
        with self.lock:
            nav=self.navigation;st=nav['status'] if nav else None;ret=bool(nav and nav.get('return'))
            # perjalanan PULANG ke lobi adalah tugas robot sendiri, bukan pemakaian oleh pengunjung
            nav_busy=bool(nav and not ret and (st in ACTIVE_NAV or (st=='arrived' and nav.get('key')!='lobby')))
            job=any(not j.get('done') for j in self.jobs.values())
            touched=bool(self.last_touch) and time.monotonic()-self.last_touch<window
        return bool(nav_busy or job or touched)

    def _presence_close(self):
        self._presence_stop.set()
        if self.presence_rx:
            try:self.presence_rx.stop()
            except Exception:pass

    def _presence_loop(self):
        tick=float(os.environ.get('PRESENCE_TICK_S','0.1') or 0.1)
        while not self._presence_stop.wait(tick):
            try:self._presence_tick()
            except Exception as exc:print(f'[PRESENCE] galat sesaat: {exc!r}',flush=True)

    @staticmethod
    def _flag(name):
        return os.environ.get(name,'1')!='0'

    def _presence_ctx(self,now):
        with self.lock:
            nav=self.navigation;st=nav['status'] if nav else None;ret=bool(nav and nav.get('return'))
            busy=bool(nav and (st in ACTIVE_NAV or (st=='arrived' and not ret and nav.get('key')!='lobby')))
            return {'nav_busy':busy,'nav_return':ret,'nav_navigating':st=='navigating','nav_id':id(nav) if nav else None,
                    'nav_status':st,'nav_hold':bool(nav and nav.get('_hold')),
                    'speaking':bool(self.announcement and self.announcement.get('status') in ('queued','speaking')),
                    'speaking_kind':(self.announcement or {}).get('kind') if (self.announcement and self.announcement.get('status') in ('queued','speaking')) else None,
                    'job_active':any(not j.get('done') for j in self.jobs.values()),
                    'touch_age':(now-self.last_touch) if self.last_touch else 1e9,
                    'ui_screen':self.ui_screen,'ui_age':(now-self.ui_seen) if self.ui_seen else 1e9}

    def _presence_tick(self):
        now=time.monotonic();v=self.presence.view(now)
        flags={'greet':self._flag('PRESENCE_GREET'),'follow':self._flag('PRESENCE_FOLLOW_HINT'),'idle':self._flag('PRESENCE_GO_IDLE'),
               'hold':self._flag('PRESENCE_HOLD')}
        act=self.presence_behavior.decide(v,self._presence_ctx(now),now,flags)
        seen=self._presence_seen
        if seen.get('available')!=v['available']:
            print(f"[PRESENCE] kamera {'tersambung' if v['available'] else 'TIDAK tersedia'} (sumber {v['source'] or '-'})",flush=True)
        if v['available'] and (seen.get('state'),seen.get('lock'))!=(v['state'],v['lock_id']):
            d=v['target_distance'];print(f"[PRESENCE] {v['state']} orang={v['people']} target={v['target']} lock={v['lock_id']}"
                                          +(f' jarak={d:.2f}m' if d is not None else '')+(' terverifikasi' if v['verified'] else ''),flush=True)
        seen.update(available=v['available'],state=v['state'],lock=v['lock_id'])
        if act['go_idle']:   # sinyal dikunci beberapa detik: layar hanya memeriksa tiap 0,5 dtk, jangan sampai terlewat
            with self.lock:self.go_idle_until=now+float(os.environ.get('PRESENCE_GO_IDLE_HOLD_S','3') or 3)
        if act['greet']:
            print('[PRESENCE] pengguna mendekat & menatap robot: menyapa',flush=True)
            with self.lock:self.greet_id+=1
            self.announce(self.manual_text('welcome'),'welcome')
        if act['abort_greet']:
            print('[PRESENCE] orang yang disapa sudah pergi: ucapan sapaan dihentikan',flush=True)
            self.stop_announcement()
        if act['hold']:self.hold_trip()
        if act['remind']:
            print('[PRESENCE] masih menunggu pengguna: mengingatkan',flush=True)
            self.announce(HOLD_REMIND_TEXT,'hold')
        if act['resume']:self.resume_trip()
        if act['abandon']:self.abandon_trip()
        if act['follow']:
            print('[PRESENCE] pengguna tidak terlihat saat mengantar: mengingatkan mengikuti',flush=True)
            self.announce(random.choice(FOLLOW_TEXTS),'follow')

    def presence_ui(self,screen=''):
        """Dipolling layar (/api/presence). screen = layar UI saat ini (agar sapaan hanya dari layar idle)."""
        now=time.monotonic()
        if isinstance(screen,str) and re.fullmatch(r'[a-z_]{1,20}',screen):
            with self.lock:self.ui_screen=screen;self.ui_seen=now
        v=self.presence.view(now) if self.presence else None
        with self.lock:
            if self.ui_screen=='idle':self.go_idle_until=0.0      # layar sudah di awal: sinyal selesai
            gid,gi=self.greet_id,now<self.go_idle_until
            hold=bool(self.navigation and self.navigation.get('_hold'))
        return {'enabled':self.presence is not None,'available':bool(v and v['available']),'hold':hold,
                'state':v['state'] if v else 'IDLE','people':v['people'] if v else 0,
                'greet_id':gid,'go_idle':bool(gi and v and v['available'])}

    def presence_health(self):
        if not self.presence:return {'enabled':False}
        v=self.presence.view()
        return {'enabled':True,'available':v['available'],'age':v['age'],'source':v['source'],'state':v['state'],
                'fps':v['fps'],'camera_ok':v['camera_ok'],'received':v['received'],'rejected':v['rejected']}

    def close(self):
        self._presence_close()
        self.controller.shutdown()  # membatalkan goal aktif (robot berhenti) sebelum keluar
        self.stop_announcement()
        with self.lock:
            for job in self.jobs.values():
                job['_cancel'].set();job['_stop'].set()
        # Beri pemutar kesempatan menerima pembatalan sebelum proses utama keluar.
        if self.audio_lock.acquire(timeout=3):self.audio_lock.release()
