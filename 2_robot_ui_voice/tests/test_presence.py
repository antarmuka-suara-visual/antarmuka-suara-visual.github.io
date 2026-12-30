"""Tes kehadiran pengguna (kamera): penyaringan, penerima HTTP, logika keputusan, integrasi Backend. Offline."""
import hashlib
import hmac
import http.client
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))
SECRET = 'rahasia-uji-123'
_tmp = tempfile.NamedTemporaryFile('w', delete=False, suffix='.secret')
_tmp.write(SECRET + '\n')
_tmp.close()
os.environ['ROBOT_PRESENCE_SECRET_FILE'] = _tmp.name
os.environ.setdefault('TESTING', '1')
os.environ.setdefault('TTS_DISABLED', '1')

import presence as P  # noqa: E402
from lecturer_registry import DOSEN  # noqa: E402

DOSEN_KEY, DOSEN_NAMA = DOSEN[0][0], DOSEN[0][1]


def state(**kw):
    s = {'state': 'IDLE', 'target': None, 'verified': False, 'lock_id': 0, 'target_distance': None,
         'target_looking': False, 'people': 0, 'nearest_m': None, 'camera_ok': True, 'healthy': True, 'fps': 12.0, 'rss_mb': 900,
         'engaged': False, 'visit_id': 0, 'engaged_distance': None, 'face_score': None, 'other_face_max': None}
    s.update(kw)
    return s


def locked(lock=1, dist=0.8, **kw):
    # terkunci DAN engaged (nomor kunjungan = nomor kunci agar tes sapaan lama tetap berlaku)
    base = dict(state='LOCKED', target=1, verified=True, lock_id=lock, target_distance=dist, target_looking=True, people=1,
                engaged=True, visit_id=lock, engaged_distance=dist)
    base.update(kw)
    return state(**base)


def payload(st, seq=1, session='s1', events=()):
    return {'v': 1, 'session': session, 'seq': seq, 'source': 'laptop', 'ts': time.time(), 'state': st, 'events': list(events)}


def ctx(**kw):
    c = {'nav_busy': False, 'nav_return': False, 'nav_navigating': False, 'nav_status': None, 'nav_hold': False,
         'nav_id': None, 'speaking': False, 'job_active': False, 'touch_age': 1e9, 'ui_screen': 'idle', 'ui_age': 0.1}
    c.update(kw)
    return c


FLAGS = {'greet': True, 'follow': True, 'idle': True, 'hold': False}   # hold dites terpisah (HoldTests)
HOLD = dict(FLAGS, hold=True)


class SanitizeTests(unittest.TestCase):
    def test_valid(self):
        s = P.clean_state(locked())
        self.assertEqual(s['state'], 'LOCKED')
        self.assertTrue(s['verified'])

    def test_rejects_garbage(self):
        for bad in (None, 5, 'x', [], {}, {'state': 'HACK'}, {'state': None}):
            self.assertIsNone(P.clean_state(bad))

    def test_types_and_ranges(self):
        s = P.clean_state(state(target_distance=float('nan'), nearest_m=1e12, people=10 ** 9, fps='cepat', verified='ya'))
        self.assertIsNone(s['target_distance'])
        self.assertEqual(s['nearest_m'], 50.0)
        self.assertEqual(s['people'], 50)
        self.assertEqual(s['fps'], 0.0)
        self.assertFalse(s['verified'])         # hanya True asli yang dihitung
        self.assertNotIn('extra', P.clean_state(dict(state(), extra=1)))

    def test_face_score_fields(self):
        s = P.clean_state(state(face_score=0.61, other_face_max=0.33))
        self.assertEqual((s['face_score'], s['other_face_max']), (0.61, 0.33))
        s = P.clean_state(state(face_score='tinggi', other_face_max=float('inf')))
        self.assertIsNone(s['face_score'])
        self.assertIsNone(s['other_face_max'])
        s = P.clean_state(state(face_score=7.0))
        self.assertEqual(s['face_score'], 1.0)

    def test_new_fields(self):
        s = P.clean_state(state(engaged=True, visit_id=7, engaged_distance=0.8))
        self.assertTrue(s['engaged'])
        self.assertEqual(s['visit_id'], 7)
        self.assertEqual(s['engaged_distance'], 0.8)
        s = P.clean_state(state(engaged='ya', visit_id=-5, engaged_distance=float('nan')))
        self.assertFalse(s['engaged'])
        self.assertEqual(s['visit_id'], 0)
        self.assertIsNone(s['engaged_distance'])

    def test_bool_is_not_number(self):
        s = P.clean_state(state(people=True, target_distance=True))
        self.assertEqual(s['people'], 0)
        self.assertIsNone(s['target_distance'])


class PresenceTests(unittest.TestCase):
    def test_update_and_replay(self):
        p = P.Presence()
        self.assertEqual(p.update(payload(locked(), seq=5), now=100)[0], True)
        ok, msg = p.update(payload(locked(), seq=5), now=100.1)
        self.assertFalse(ok)
        self.assertIn('lama', msg)
        self.assertFalse(p.update(payload(locked(), seq=4), now=100.2)[0])
        self.assertTrue(p.update(payload(locked(), seq=6), now=100.3)[0])
        self.assertTrue(p.update(payload(locked(), seq=1, session='s2'), now=100.4)[0])   # layanan restart: sesi baru

    def test_bad_payloads(self):
        p = P.Presence()
        for bad in (None, [], {'v': 2}, {'v': 1}, payload(state(), seq=True), payload('bukan dict'),
                    dict(payload(state()), session=''), dict(payload(state()), session='x' * 100)):
            self.assertFalse(p.update(bad)[0])
        self.assertEqual(p.count, 0)

    def test_stale_and_unhealthy(self):
        p = P.Presence()
        p.update(payload(locked()), now=100)
        v = p.view(now=101, stale_s=2.5)
        self.assertTrue(v['available'])
        self.assertEqual(v['state'], 'LOCKED')
        v = p.view(now=104, stale_s=2.5)
        self.assertFalse(v['available'])
        self.assertEqual(v['state'], 'IDLE')          # basi = seolah tidak ada orang
        self.assertEqual(v['people'], 0)
        p.update(payload(locked(healthy=False), seq=2), now=105)
        self.assertFalse(p.view(now=105.5)['available'])
        self.assertFalse(P.Presence().view()['available'])


class ReceiverTests(unittest.TestCase):
    def setUp(self):
        self.p = P.Presence()
        self.rx = P.Receiver(self.p, host='127.0.0.1', port=0, log=lambda m: None)
        self.assertTrue(self.rx.start())

    def tearDown(self):
        self.rx.stop()

    def post(self, body: bytes, sig=None, path='/presence', headers=None):
        c = http.client.HTTPConnection('127.0.0.1', self.rx.port, timeout=3)
        h = {'Content-Type': 'application/json'}
        if sig is not False:
            h['X-Presence-Sig'] = sig if sig is not None else hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
        h.update(headers or {})
        c.request('POST', path, body=body, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, json.loads(data or b'{}')

    def test_valid(self):
        code, d = self.post(json.dumps(payload(locked())).encode())
        self.assertEqual((code, d['ok']), (200, True))
        self.assertTrue(self.p.view()['available'])

    def test_wrong_or_missing_signature(self):
        body = json.dumps(payload(locked())).encode()
        self.assertEqual(self.post(body, sig='0' * 64)[0], 403)
        self.assertEqual(self.post(body, sig=False)[0], 403)
        bad = hmac.new(b'rahasia-lain', body, hashlib.sha256).hexdigest()
        self.assertEqual(self.post(body, sig=bad)[0], 403)
        self.assertEqual(self.p.count, 0)

    def test_tampered_body(self):
        body = json.dumps(payload(locked())).encode()
        sig = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
        self.assertEqual(self.post(body.replace(b'LOCKED', b'IDLE__'), sig=sig)[0], 403)

    def test_bad_json_and_size(self):
        body = b'{bukan json'
        self.assertEqual(self.post(body)[0], 400)
        big = b'{"v":1,"pad":"' + b'x' * (P.MAX_BODY + 10) + b'"}'
        self.assertEqual(self.post(big)[0], 413)
        self.assertEqual(self.post(b'')[0], 400)

    def test_duplicate_and_paths(self):
        body = json.dumps(payload(locked(), seq=3)).encode()
        self.assertEqual(self.post(body)[0], 200)
        self.assertEqual(self.post(body)[0], 409)
        self.assertEqual(self.post(body, path='/lain')[0], 404)
        c = http.client.HTTPConnection('127.0.0.1', self.rx.port, timeout=3)
        c.request('GET', '/presence/health')
        r = c.getresponse()
        self.assertEqual(r.status, 200)
        self.assertIn('available', json.loads(r.read()))
        c.close()

    def test_no_secret_refuses_to_start(self):
        old = os.environ['ROBOT_PRESENCE_SECRET_FILE']
        os.environ['ROBOT_PRESENCE_SECRET_FILE'] = '/tmp/tidak-ada-rahasia-ini'
        try:
            self.assertFalse(P.Receiver(P.Presence(), host='127.0.0.1', port=0, log=lambda m: None).start())
        finally:
            os.environ['ROBOT_PRESENCE_SECRET_FILE'] = old


def view(**kw):
    p = P.Presence()
    p.update(payload(kw.pop('st', locked())), now=100)
    return p.view(now=100.1)


class BehaviorTests(unittest.TestCase):
    def setUp(self):
        for k in list(os.environ):
            if k.startswith('PRESENCE_') and k not in ('PRESENCE_ENABLE',):
                del os.environ[k]
        self.b = P.Behavior()

    def test_greets_once_per_lock(self):
        v = view()
        self.assertTrue(self.b.decide(v, ctx(), 100, FLAGS)['greet'])
        self.assertFalse(self.b.decide(v, ctx(), 100.3, FLAGS)['greet'])          # lock sama: tidak lagi
        self.assertFalse(self.b.decide(v, ctx(), 200, FLAGS)['greet'])

    def test_new_lock_after_cooldown(self):
        self.b.decide(view(), ctx(), 100, FLAGS)
        self.assertFalse(self.b.decide(view(st=locked(lock=2)), ctx(), 110, FLAGS)['greet'])   # dalam cooldown 30 dtk
        self.assertTrue(self.b.decide(view(st=locked(lock=3)), ctx(), 140, FLAGS)['greet'])

    def test_service_restart_resets_greet_memory(self):
        """Layanan kamera restart -> lock_id mulai dari 1 lagi; orang pertama di sesi baru tetap harus disapa."""
        def v_in(session, lock):
            p = P.Presence()
            p.update(payload(locked(lock=lock), session=session), now=100)
            return p.view(now=100.1)
        self.assertTrue(self.b.decide(v_in('sesi-A', 1), ctx(), 100, FLAGS)['greet'])
        self.assertFalse(self.b.decide(v_in('sesi-A', 1), ctx(), 101, FLAGS)['greet'])
        self.assertTrue(self.b.decide(v_in('sesi-B', 1), ctx(), 200, FLAGS)['greet'], 'lock 1 di sesi baru = orang baru')
        self.assertFalse(self.b.decide(v_in('sesi-B', 1), ctx(), 201, FLAGS)['greet'])

    def test_far_not_engaged_or_unavailable(self):
        self.assertFalse(self.b.decide(view(st=locked(dist=3.0)), ctx(), 100, FLAGS)['greet'], 'terlalu jauh')
        self.assertFalse(self.b.decide(view(st=state(state='APPROACHING', people=1)), ctx(), 100, FLAGS)['greet'], 'belum engaged')
        self.assertFalse(self.b.decide(view(st=locked(healthy=False)), ctx(), 100, FLAGS)['greet'], 'kamera tidak sehat')
        b2 = P.Behavior()
        self.assertTrue(b2.decide(view(st=locked(verified=False)), ctx(), 100, FLAGS)['greet'], 'sapaan tidak bergantung pada verified')

    def test_greeting_does_not_need_a_lock(self):
        """Mendekat + menatap cukup untuk disapa; kunci baru dibuat saat robot dipakai."""
        v = view(st=state(engaged=True, visit_id=1, engaged_distance=0.9, people=1))     # engaged, state BUKAN LOCKED
        self.assertTrue(self.b.decide(v, ctx(), 100, FLAGS)['greet'])
        self.assertFalse(self.b.decide(v, ctx(), 101, FLAGS)['greet'], 'kunjungan sama: sekali saja')
        v2 = view(st=state(engaged=True, visit_id=2, engaged_distance=0.9, people=1))
        self.assertFalse(self.b.decide(v2, ctx(), 110, FLAGS)['greet'], 'kunjungan baru tetapi cooldown 30 dtk')
        self.assertTrue(self.b.decide(view(st=state(engaged=True, visit_id=3, engaged_distance=0.9, people=1)), ctx(), 140, FLAGS)['greet'])

    def test_returning_user_after_trip_is_greeted_again(self):
        """Kasus uji lapangan: setelah mengantar & pulang ke lobi, pengguna mendekat lagi harus disapa."""
        self.assertTrue(self.b.decide(view(st=locked(lock=1)), ctx(), 100, FLAGS)['greet'])
        later = view(st=state(engaged=True, visit_id=2, engaged_distance=0.8, people=1))   # kunjungan baru di lobi, tanpa kunci
        self.assertTrue(self.b.decide(later, ctx(nav_status='arrived', nav_return=True), 300, FLAGS)['greet'])

    def test_far_lock_expires_and_is_not_greeted_later(self):
        v = view(st=locked(dist=3.0))
        self.b.decide(v, ctx(), 100, FLAGS)
        self.b.decide(v, ctx(), 110, FLAGS)                                       # lewat jendela coba
        self.assertFalse(self.b.decide(view(st=locked(dist=0.8)), ctx(), 111, FLAGS)['greet'])

    def test_busy_robot_defers_greeting_instead_of_discarding(self):
        """Robot sibuk (mengantar/pulang): sapaan DITUNDA; orang yang masih berdiri disapa begitu robot siap."""
        v = view()
        self.assertFalse(self.b.decide(v, ctx(nav_busy=True), 100, FLAGS)['greet'])
        self.assertFalse(self.b.decide(v, ctx(nav_busy=True), 130, FLAGS)['greet'], 'masih sibuk')
        self.assertTrue(self.b.decide(v, ctx(), 140, FLAGS)['greet'], 'robot siap & orang masih berdiri: harus disapa')

    def test_greeting_deferred_until_screen_returns_to_start(self):
        """Layar masih di halaman 'tiba' beberapa detik setelah robot sampai: tunggu, jangan dibuang."""
        v = view()
        for t in (100, 104, 108):
            self.assertFalse(self.b.decide(v, ctx(ui_screen='arrived', touch_age=1e9), t, FLAGS)['greet'])
        self.assertTrue(self.b.decide(v, ctx(ui_screen='idle', touch_age=1e9), 111, FLAGS)['greet'])

    def test_screen_in_use_discards_visit(self):
        """Pengunjung yang baru menyentuh layar (sedang memakai): jangan disapa untuk kunjungan ini."""
        v = view()
        self.assertFalse(self.b.decide(v, ctx(ui_screen='home', touch_age=5), 100, FLAGS)['greet'])
        self.assertFalse(self.b.decide(v, ctx(ui_screen='idle', touch_age=1e9), 101, FLAGS)['greet'], 'kunjungan yang dipakai dibuang')
        self.assertFalse(self.b.decide(view(st=locked(lock=1)), ctx(ui_screen='talk', touch_age=2), 102, FLAGS)['greet'])

    def test_deferral_gives_up_after_wait_window(self):
        v = view()
        self.assertFalse(self.b.decide(v, ctx(nav_busy=True), 100, FLAGS)['greet'])
        self.assertFalse(self.b.decide(v, ctx(nav_busy=True), 230, FLAGS)['greet'], 'lewat 120 dtk: menyerah')
        self.assertFalse(self.b.decide(v, ctx(), 231, FLAGS)['greet'], 'kunjungan ini sudah dilewati')

    def test_visit_engaged_during_trip_is_greeted_at_the_lobby(self):
        """Kasus uji lapangan: orang engaged saat robot masih menuju lobi; sesudah tiba (layar kembali idle) harus disapa."""
        v = view(st=state(engaged=True, visit_id=2, engaged_distance=0.9, people=1))
        for t in (100, 110, 120):
            self.assertFalse(self.b.decide(v, ctx(nav_busy=True, nav_status='navigating', ui_screen='navigating'), t, FLAGS)['greet'])
        self.assertFalse(self.b.decide(v, ctx(nav_status='arrived', ui_screen='arrived', touch_age=1e9), 125, FLAGS)['greet'])
        self.assertTrue(self.b.decide(v, ctx(nav_status='arrived', ui_screen='idle', touch_age=1e9), 135, FLAGS)['greet'])

    def test_greets_only_people_who_are_close(self):
        """Jarak sapaan 1 m: yang dekat disapa, yang agak jauh tidak (walau menatap)."""
        self.assertTrue(P.Behavior().decide(view(st=state(engaged=True, visit_id=1, engaged_distance=1.0, people=1)), ctx(), 100, FLAGS)['greet'])
        self.assertFalse(P.Behavior().decide(view(st=state(engaged=True, visit_id=1, engaged_distance=1.5, people=1)), ctx(), 100, FLAGS)['greet'])
        self.assertFalse(P.Behavior().decide(view(st=state(engaged=True, visit_id=1, engaged_distance=2.6, people=1)), ctx(), 100, FLAGS)['greet'])

    def test_soft_block_retries_then_greets(self):
        v = view()
        self.assertFalse(self.b.decide(v, ctx(speaking=True), 100, FLAGS)['greet'])
        self.assertFalse(self.b.decide(v, ctx(job_active=True), 102, FLAGS)['greet'])
        self.assertTrue(self.b.decide(v, ctx(), 104, FLAGS)['greet'])             # selesai bicara dalam jendela coba

    def test_soft_block_gives_up(self):
        v = view()
        self.b.decide(v, ctx(speaking=True), 100, FLAGS)
        self.assertFalse(self.b.decide(v, ctx(speaking=True), 109, FLAGS)['greet'])
        self.assertFalse(self.b.decide(v, ctx(), 110, FLAGS)['greet'])

    def test_recent_touch_blocks(self):
        self.assertFalse(self.b.decide(view(), ctx(touch_age=0.5), 100, FLAGS)['greet'])
        self.assertTrue(self.b.decide(view(), ctx(touch_age=3), 101, FLAGS)['greet'])

    def test_ui_unknown_allows(self):
        self.assertTrue(P.Behavior().decide(view(), ctx(ui_screen='', ui_age=1e9), 100, FLAGS)['greet'])
        self.assertTrue(P.Behavior().decide(view(), ctx(ui_screen='home', ui_age=30), 100, FLAGS)['greet'])  # laporan UI sudah basi

    def test_flags_disable(self):
        self.assertFalse(self.b.decide(view(), ctx(), 100, dict(FLAGS, greet=False))['greet'])

    def test_unavailable_does_nothing(self):
        p = P.Presence()
        v = p.view()
        r = self.b.decide(v, ctx(nav_navigating=True, nav_id=1), 1000, FLAGS)
        self.assertFalse(any(r.values()))

    # --- pengingat mengikuti ---
    def nav(self, **kw):
        return ctx(nav_navigating=True, nav_id=7, ui_screen='navigating', **kw)

    def test_follow_hint_when_lost(self):
        lost = view(st=state(state='SEARCHING'))
        t = 100
        self.assertFalse(self.b.decide(locked_view(), self.nav(), t, FLAGS)['follow'])
        self.assertFalse(self.b.decide(lost, self.nav(), t + 5, FLAGS)['follow'])      # masa tenggang 10 dtk
        self.assertFalse(self.b.decide(lost, self.nav(), t + 12, FLAGS)['follow'])     # baru mulai hilang
        self.assertTrue(self.b.decide(lost, self.nav(), t + 19, FLAGS)['follow'])      # hilang > 6 dtk
        self.assertFalse(self.b.decide(lost, self.nav(), t + 22, FLAGS)['follow'])     # cooldown 25 dtk
        self.assertTrue(self.b.decide(lost, self.nav(), t + 45, FLAGS)['follow'])

    def test_follow_hint_max_per_trip_and_reset_per_trip(self):
        lost = view(st=state(state='IDLE'))
        t, n = 100, 0
        self.b.decide(lost, self.nav(), t, FLAGS)
        for i in range(1, 12):
            n += self.b.decide(lost, self.nav(), t + 12 + i * 30, FLAGS)['follow']
        self.assertEqual(n, 3)
        c2 = ctx(nav_navigating=True, nav_id=8, ui_screen='navigating')               # perjalanan baru
        self.b.decide(lost, c2, 1000, FLAGS)
        self.assertTrue(any(self.b.decide(lost, c2, 1011 + i, FLAGS)['follow'] for i in range(10)))

    def test_follow_no_hint_when_locked_or_return_or_not_navigating(self):
        lost = view(st=state(state='IDLE'))
        self.b.decide(lost, self.nav(), 100, FLAGS)
        self.assertFalse(self.b.decide(lost, self.nav(nav_return=True), 130, FLAGS)['follow'])
        self.assertFalse(self.b.decide(lost, ctx(nav_navigating=False), 131, FLAGS)['follow'])
        self.assertFalse(self.b.decide(locked_view(), self.nav(), 140, FLAGS)['follow'])

    def test_follow_not_while_speaking_or_camera_down(self):
        lost = view(st=state(state='IDLE'))
        self.b.decide(lost, self.nav(), 100, FLAGS)
        self.assertFalse(self.b.decide(lost, self.nav(speaking=True), 130, FLAGS)['follow'])
        down = view(st=state(state='IDLE', camera_ok=False))
        self.assertFalse(self.b.decide(down, self.nav(), 140, FLAGS)['follow'])

    def test_follow_timer_resets_when_presence_drops(self):
        lost = view(st=state(state='IDLE'))
        self.b.decide(lost, self.nav(), 100, FLAGS)
        self.b.decide(lost, self.nav(), 112, FLAGS)                                    # mulai hitung hilang
        self.b.decide(P.Presence().view(), self.nav(), 116, FLAGS)                     # presence mati
        self.assertFalse(self.b.decide(lost, self.nav(), 119, FLAGS)['follow'], 'hitungan harus mulai ulang')

    # --- kembali ke idle ---
    def test_go_idle_after_absence_and_quiet(self):
        empty = view(st=state())
        self.assertFalse(self.b.decide(empty, ctx(ui_screen='home', touch_age=100), 100, FLAGS)['go_idle'])
        self.assertFalse(self.b.decide(empty, ctx(ui_screen='home', touch_age=130), 130, FLAGS)['go_idle'])
        self.assertTrue(self.b.decide(empty, ctx(ui_screen='home', touch_age=150), 146, FLAGS)['go_idle'])

    def test_go_idle_blocked_by_activity(self):
        empty = view(st=state())
        self.b.decide(empty, ctx(touch_age=100), 100, FLAGS)
        self.assertFalse(self.b.decide(empty, ctx(touch_age=10), 150, FLAGS)['go_idle'])      # baru disentuh
        self.assertFalse(self.b.decide(empty, ctx(touch_age=100, nav_busy=True), 151, FLAGS)['go_idle'])
        self.assertFalse(self.b.decide(empty, ctx(touch_age=100, speaking=True), 152, FLAGS)['go_idle'])
        self.assertTrue(self.b.decide(empty, ctx(touch_age=100), 153, FLAGS)['go_idle'])

    def test_go_idle_resets_when_person_appears(self):
        empty = view(st=state())
        self.b.decide(empty, ctx(touch_age=100), 100, FLAGS)
        self.b.decide(view(st=state(state='DETECTED', people=1)), ctx(touch_age=100), 130, FLAGS)
        self.assertFalse(self.b.decide(empty, ctx(touch_age=100), 150, FLAGS)['go_idle'])     # hitungan mulai ulang
        self.assertTrue(self.b.decide(empty, ctx(touch_age=100), 196, FLAGS)['go_idle'])


def locked_view():
    return view(st=locked())


def lostv(st='SEARCHING', **kw):
    return view(st=state(state=st, **kw))


class HoldTests(unittest.TestCase):
    """Robot berhenti saat pengguna yang dikunci tertinggal; lanjut bila kembali; menyerah bila lama."""

    def setUp(self):
        for k in list(os.environ):
            if k.startswith('PRESENCE_') and k != 'PRESENCE_ENABLE':
                del os.environ[k]
        os.environ.update(PRESENCE_HOLD_AFTER_S='4', PRESENCE_HOLD_GRACE_S='6', PRESENCE_RESUME_STABLE_S='2',
                          PRESENCE_HOLD_REMIND_S='20', PRESENCE_HOLD_MAX_S='45')   # angka dikunci agar tes deterministik
        self.b = P.Behavior()

    def tearDown(self):
        for k in ('PRESENCE_HOLD_AFTER_S', 'PRESENCE_HOLD_GRACE_S', 'PRESENCE_RESUME_STABLE_S', 'PRESENCE_HOLD_REMIND_S', 'PRESENCE_HOLD_MAX_S'):
            os.environ.pop(k, None)

    def prep(self, lock=1, t=100):
        """Pengguna menekan tujuan: perjalanan 'preparing' dengan pengguna terkunci."""
        c = ctx(nav_id=7, nav_status='preparing', nav_busy=True)
        self.b.decide(view(st=locked(lock=lock)), c, t, HOLD)

    def move(self, t, v, **kw):
        return self.b.decide(v, ctx(nav_id=7, nav_navigating=True, nav_status='navigating', nav_busy=True, **kw), t, HOLD)

    def test_holds_when_follower_lost(self):
        self.prep()
        self.assertFalse(self.move(110, locked_view())['hold'])                 # mulai berjalan, pengguna terlihat
        self.assertFalse(self.move(112, lostv())['hold'], 'belum 4 dtk tak terlihat')
        self.assertFalse(self.move(114, lostv())['hold'])
        self.assertTrue(self.move(117, lostv())['hold'], 'tak terlihat >4 dtk dan sudah lewat masa tenggang')

    def test_no_hold_without_follower_at_start(self):
        self.b.decide(view(st=state()), ctx(nav_id=7, nav_status='preparing', nav_busy=True), 100, HOLD)   # tidak ada yang terkunci
        self.move(110, lostv('IDLE'))
        self.assertFalse(self.move(130, lostv('IDLE'))['hold'])

    def test_grace_after_moving_starts(self):
        self.prep()
        self.move(100, lostv())
        self.assertFalse(self.move(103, lostv())['hold'], 'masa tenggang 6 dtk sejak robot berjalan belum habis')
        self.assertTrue(self.move(107, lostv())['hold'])

    def test_flicker_does_not_hold(self):
        self.prep()
        self.move(110, locked_view())
        self.move(112, lostv()); self.move(114, lostv())
        self.move(115, locked_view())                                           # terlihat lagi: hitungan nol
        self.assertFalse(self.move(118, lostv())['hold'])

    def test_fail_safe_when_camera_or_presence_down(self):
        self.prep()
        self.move(110, locked_view())
        down = P.Presence().view()
        for t in range(112, 150, 3):
            self.assertFalse(self.move(t, down)['hold'], 'kamera/laptop mati: jangan berhenti karena itu')
        for t in range(150, 190, 3):
            self.assertFalse(self.move(t, lostv(camera_ok=False))['hold'])

    def test_not_for_return_trip_or_flag_off(self):
        self.prep()
        c = ctx(nav_id=7, nav_navigating=True, nav_status='navigating', nav_busy=True, nav_return=True)
        for t in (110, 120, 130):
            self.assertFalse(self.b.decide(lostv(), c, t, HOLD)['hold'])
        b2 = P.Behavior()
        b2.decide(view(st=locked()), ctx(nav_id=8, nav_status='preparing', nav_busy=True), 100, FLAGS)
        for t in (110, 120, 130):
            self.assertFalse(b2.decide(lostv(), ctx(nav_id=8, nav_navigating=True, nav_status='navigating'), t, FLAGS)['hold'])

    def test_hold_not_repeated_every_tick(self):
        self.prep()
        self.move(100, lostv())
        self.assertTrue(self.move(110, lostv())['hold'])
        self.assertFalse(self.move(111, lostv())['hold'], 'jeda 3 dtk antar percobaan berhenti')

    def holding(self, t0=200):
        self.prep(t=t0 - 60)
        self.move(t0 - 50, locked_view())
        self.move(t0 - 40, lostv())
        self.move(t0 - 30, lostv())
        self.assertTrue(self.move(t0 - 20, lostv())['hold'])
        return t0

    def hold_ctx(self, **kw):
        return ctx(nav_id=7, nav_navigating=True, nav_status='navigating', nav_busy=True, nav_hold=True, **kw)

    def test_resume_when_user_returns_stable(self):
        t = self.holding()
        self.assertFalse(self.b.decide(lostv(), self.hold_ctx(), t, HOLD)['resume'])
        back = locked_view()
        self.assertFalse(self.b.decide(back, self.hold_ctx(), t + 1, HOLD)['resume'], 'baru terlihat; tunggu stabil 2 dtk')
        self.assertTrue(self.b.decide(back, self.hold_ctx(), t + 3.5, HOLD)['resume'])

    def test_unverified_lock_does_not_count_as_follower(self):
        """LOCKED saja tidak cukup: teman yang mewarisi track/kunci (identitas tidak terverifikasi) = pengikut hilang -> robot berhenti."""
        self.prep()
        self.move(100, locked_view())                                           # robot mulai berjalan
        unverified = view(st=locked(verified=False))
        self.assertFalse(self.move(100.5, unverified)['hold'], 'baru mulai tak terverifikasi')
        self.assertFalse(self.move(102, unverified)['hold'], 'belum 4 dtk')
        self.assertFalse(self.move(104.5, unverified)['hold'], 'masa tenggang 6 dtk sejak berjalan belum habis')
        self.assertTrue(self.move(106.5, unverified)['hold'], 'LOCKED tetapi tidak terverifikasi >4 dtk & tenggang habis -> berhenti')

    def test_verified_lock_keeps_robot_going(self):
        self.prep()
        for t in range(100, 160, 3):
            self.assertFalse(self.move(t, locked_view())['hold'])

    def test_unverified_then_verified_again_cancels_hold_countdown(self):
        self.prep()
        self.move(100, locked_view())
        self.move(108, view(st=locked(verified=False)))
        self.move(110, view(st=locked(verified=False)))
        self.move(111, locked_view())                                           # terverifikasi lagi: hitungan nol
        self.assertFalse(self.move(114, view(st=locked(verified=False)))['hold'])

    def test_resume_requires_enough_face_score(self):
        t = self.holding()
        weak = view(st=locked(face_score=0.30))
        for dt in (1, 3, 5, 7):
            self.assertFalse(self.b.decide(weak, self.hold_ctx(), t + dt, HOLD)['resume'], 'wajah terlihat tapi skor rendah: bukan pengguna')
        strong = view(st=locked(face_score=0.60))
        self.b.decide(strong, self.hold_ctx(), t + 8, HOLD)
        self.assertTrue(self.b.decide(strong, self.hold_ctx(), t + 10.5, HOLD)['resume'])

    def test_resume_allowed_when_face_not_visible_but_verified(self):
        t = self.holding()
        noface = view(st=locked(face_score=None))
        self.b.decide(noface, self.hold_ctx(), t + 1, HOLD)
        self.assertTrue(self.b.decide(noface, self.hold_ctx(), t + 3.5, HOLD)['resume'])

    def test_no_resume_by_unverified_lookalike(self):
        """LOCKED hasil kemiripan tubuh saja (belum terverifikasi wajah) tidak boleh melanjutkan perjalanan."""
        t = self.holding()
        unverified = view(st=locked(verified=False))
        for dt in (1, 3, 5, 8):
            self.assertFalse(self.b.decide(unverified, self.hold_ctx(), t + dt, HOLD)['resume'])
        self.assertTrue(self.b.decide(locked_view(), self.hold_ctx(), t + 9, HOLD)['resume'] is False)   # baru terlihat
        self.assertTrue(self.b.decide(locked_view(), self.hold_ctx(), t + 12, HOLD)['resume'])

    def test_no_resume_when_far_or_flapping(self):
        t = self.holding()
        far = view(st=locked(dist=6.0))
        for dt in (1, 3, 5, 7):
            self.assertFalse(self.b.decide(far, self.hold_ctx(), t + dt, HOLD)['resume'])
        self.b.decide(locked_view(), self.hold_ctx(), t + 8, HOLD)
        self.b.decide(lostv(), self.hold_ctx(), t + 9, HOLD)                    # hilang lagi: hitungan stabil mulai ulang
        self.assertFalse(self.b.decide(locked_view(), self.hold_ctx(), t + 10, HOLD)['resume'])
        self.assertTrue(self.b.decide(locked_view(), self.hold_ctx(), t + 12.5, HOLD)['resume'])

    def test_remind_once_then_abandon(self):
        t = self.holding()
        self.b.decide(lostv(), self.hold_ctx(), t, HOLD)
        self.assertFalse(self.b.decide(lostv(), self.hold_ctx(), t + 10, HOLD)['remind'])
        self.assertTrue(self.b.decide(lostv(), self.hold_ctx(), t + 21, HOLD)['remind'])
        self.assertFalse(self.b.decide(lostv(), self.hold_ctx(), t + 30, HOLD)['remind'], 'pengingat hanya sekali')
        self.assertFalse(self.b.decide(lostv(), self.hold_ctx(), t + 40, HOLD)['abandon'])
        self.assertTrue(self.b.decide(lostv(), self.hold_ctx(), t + 46, HOLD)['abandon'])

    def test_abandon_even_if_presence_dies_while_holding(self):
        t = self.holding()
        self.b.decide(lostv(), self.hold_ctx(), t, HOLD)
        self.assertTrue(self.b.decide(P.Presence().view(), self.hold_ctx(), t + 50, HOLD)['abandon'])

    def test_no_back_to_back_actions(self):
        t = self.holding()
        self.b.decide(locked_view(), self.hold_ctx(), t, HOLD)
        self.assertTrue(self.b.decide(locked_view(), self.hold_ctx(), t + 3, HOLD)['resume'])
        self.assertFalse(self.b.decide(locked_view(), self.hold_ctx(), t + 3.5, HOLD)['resume'], 'beri waktu aksi selesai')

    def test_new_trip_forgets_old_follower(self):
        self.prep(lock=1)
        self.move(110, lostv())
        c2 = ctx(nav_id=9, nav_navigating=True, nav_status='navigating', nav_busy=True)    # perjalanan lain, tanpa pengikut
        self.b.decide(view(st=state()), ctx(nav_id=9, nav_status='preparing', nav_busy=True), 200, HOLD)
        self.assertFalse(self.b.decide(lostv(), c2, 230, HOLD)['hold'])


class IdleQuickTests(unittest.TestCase):
    """Aturan cepat dengan ANGKA PRODUKSI: disapa lalu tak jadi memakai layar -> kembali ke awal (5 dtk tanpa orang / 10 dtk tak menyentuh)."""

    def setUp(self):
        for k in list(os.environ):
            if k.startswith('PRESENCE_') and k != 'PRESENCE_ENABLE':
                del os.environ[k]
        self.b = P.Behavior()

    def greet(self, t=100.0, speaking_until=None):
        self.assertTrue(self.b.decide(locked_view(), ctx(), t, FLAGS)['greet'])

    def speak(self, t_from, t_to):
        """Simulasikan robot berbicara (sapaan) dari t_from sampai t_to."""
        self.b.decide(view(st=state(people=1)), ctx(speaking=True, ui_screen='home'), t_from, FLAGS)
        self.b.decide(view(st=state(people=1)), ctx(speaking=True, ui_screen='home'), t_to - 0.5, FLAGS)

    def test_production_defaults_are_sane(self):
        c = P.Behavior.cfg()
        self.assertEqual((c['idle_unused'], c['idle_notouch']), (3, 10))
        self.assertTrue(0.5 <= c['greet_abort'] <= 2.0)
        self.assertTrue(1.5 <= c['hold_after'] <= 3.5, 'berhenti: tidak terlalu cepat (salah berhenti) & tidak terlalu lambat')
        self.assertTrue(3 <= c['hold_grace'] <= 6)
        self.assertTrue(1 <= c['resume_stable'] <= 2.5)
        self.assertTrue(c['hold_learn'] >= 15)

    def test_greeted_person_left_returns_to_start_in_3s(self):
        self.greet()
        gone = view(st=state())
        c = ctx(ui_screen='home', touch_age=1e9)
        self.assertFalse(self.b.decide(gone, c, 102, FLAGS)['go_idle'])
        self.assertFalse(self.b.decide(gone, c, 104, FLAGS)['go_idle'], '2 dtk belum cukup')
        self.assertTrue(self.b.decide(gone, c, 105.2, FLAGS)['go_idle'])

    def test_standing_without_touch_returns_after_10s(self):
        self.greet()
        here = view(st=state(state='LOCKED', people=1, engaged=True, visit_id=1, engaged_distance=0.8))
        c = ctx(ui_screen='home', touch_age=1e9)
        self.assertFalse(self.b.decide(here, c, 105, FLAGS)['go_idle'])
        self.assertFalse(self.b.decide(here, c, 109, FLAGS)['go_idle'])
        self.assertTrue(self.b.decide(here, c, 110.5, FLAGS)['go_idle'], 'orang berdiri tapi tak menyentuh 10 dtk')

    def test_timer_counts_after_greeting_speech_ends(self):
        """Ucapan sapaan panjang (±12 dtk) tidak boleh menghabiskan waktunya."""
        self.greet(100.0)
        self.speak(100.5, 112.0)
        here = view(st=state(state='LOCKED', people=1, engaged=True, visit_id=1, engaged_distance=0.8))   # masih berdiri di dekat robot
        c = ctx(ui_screen='home', touch_age=1e9)
        self.assertFalse(self.b.decide(here, ctx(ui_screen='home', speaking=True, touch_age=1e9), 111.9, FLAGS)['go_idle'], 'masih bicara')
        self.assertFalse(self.b.decide(here, c, 112.0, FLAGS)['go_idle'], 'tick saat ucapan baru selesai')
        self.assertFalse(self.b.decide(here, c, 115, FLAGS)['go_idle'], '3 dtk sesudah ucapan selesai')
        self.assertFalse(self.b.decide(here, c, 120, FLAGS)['go_idle'], '8 dtk sesudah ucapan selesai')
        self.assertTrue(self.b.decide(here, c, 122.5, FLAGS)['go_idle'], '10 dtk sesudah ucapan selesai')

    def test_nobody_timer_counts_from_speech_end_too(self):
        self.greet(100.0)
        self.speak(100.5, 112.0)
        gone = view(st=state())
        c = ctx(ui_screen='home', touch_age=1e9)
        self.b.decide(gone, ctx(ui_screen='home', speaking=True, touch_age=1e9), 105, FLAGS)
        self.assertFalse(self.b.decide(gone, ctx(ui_screen='home', speaking=True, touch_age=1e9), 111.9, FLAGS)['go_idle'])
        self.assertFalse(self.b.decide(gone, c, 112.0, FLAGS)['go_idle'], 'tick saat ucapan baru selesai')
        self.assertFalse(self.b.decide(gone, c, 114, FLAGS)['go_idle'], '2 dtk sesudah ucapan selesai')
        self.assertTrue(self.b.decide(gone, c, 117.5, FLAGS)['go_idle'], '5 dtk sesudah ucapan selesai')

    def test_touch_cancels_quick_rule(self):
        """Begitu layar disentuh, pengunjung sedang MEMAKAI: tidak boleh dikembalikan cepat saat memilih."""
        self.greet()
        here = view(st=state(people=1))
        self.b.decide(here, ctx(ui_screen='home', touch_age=1e9), 105, FLAGS)
        c = ctx(ui_screen='destinations', touch_age=3)                       # menyentuh di detik ke-107
        for t in (110, 118, 130):
            self.assertFalse(self.b.decide(here, ctx(ui_screen='destinations', touch_age=t - 107), t, FLAGS)['go_idle'])
        gone = view(st=state())
        self.assertFalse(self.b.decide(gone, ctx(ui_screen='destinations', touch_age=20), 140, FLAGS)['go_idle'],
                         'sudah dipakai & pergi: tunggu aturan 45 dtk, bukan 5 dtk')

    def test_same_visit_not_woken_again_after_returning_to_start(self):
        self.greet()
        here = view(st=state(state='LOCKED', people=1, engaged=True, visit_id=1, engaged_distance=0.8))
        c = ctx(ui_screen='home', touch_age=1e9)
        self.assertTrue(self.b.decide(here, c, 111, FLAGS)['go_idle'])
        again = self.b.decide(here, ctx(ui_screen='idle', touch_age=1e9), 140, FLAGS)
        self.assertFalse(again['greet'], 'kunjungan yang sama tidak disapa ulang walau orangnya masih berdiri')
        self.assertFalse(again['go_idle'])

    def test_not_while_robot_busy_or_talking(self):
        self.greet()
        gone = view(st=state())
        self.b.decide(gone, ctx(ui_screen='home'), 103, FLAGS)
        for c in (ctx(ui_screen='home', nav_busy=True), ctx(ui_screen='home', job_active=True)):
            self.assertFalse(self.b.decide(gone, c, 130, FLAGS)['go_idle'])


class GreetAbortTests(unittest.TestCase):
    """Orang yang disapa PERGI saat robot masih bicara: ucapan dihentikan & layar kembali ke awal cepat (bukan menunggu ±12 dtk ucapan)."""

    def setUp(self):
        for k in list(os.environ):
            if k.startswith('PRESENCE_') and k != 'PRESENCE_ENABLE':
                del os.environ[k]
        self.b = P.Behavior()
        self.talk = lambda **kw: ctx(ui_screen='home', speaking=True, speaking_kind='welcome', touch_age=1e9, **kw)
        self.here = view(st=state(state='LOCKED', people=1, engaged=True, visit_id=1, engaged_distance=0.8))
        self.gone = view(st=state(people=0))
        self.crowd = view(st=state(people=3))                       # orang lain di bingkai, tetapi yang disapa sudah pergi

    def greet(self):
        self.assertTrue(self.b.decide(self.here, ctx(), 100, FLAGS)['greet'])

    def test_speech_aborted_one_second_after_person_leaves(self):
        self.greet()
        self.assertFalse(self.b.decide(self.here, self.talk(), 102, FLAGS)['abort_greet'], 'masih di dekat robot')
        self.assertFalse(self.b.decide(self.gone, self.talk(), 104, FLAGS)['abort_greet'], 'baru pergi')
        self.assertFalse(self.b.decide(self.gone, self.talk(), 104.6, FLAGS)['abort_greet'], '<1 dtk')
        self.assertTrue(self.b.decide(self.gone, self.talk(), 105.2, FLAGS)['abort_greet'])

    def test_full_timeline_with_12s_greeting(self):
        """Sapaan 12,4 dtk, orang pergi di detik ke-4: ucapan berhenti ±5, layar kembali ±8 (bukan ±17 / ±22)."""
        self.greet()
        self.b.decide(self.here, self.talk(), 101, FLAGS)
        self.b.decide(self.gone, self.talk(), 104, FLAGS)
        self.assertTrue(self.b.decide(self.gone, self.talk(), 105.2, FLAGS)['abort_greet'])
        quiet = ctx(ui_screen='home', touch_age=1e9)                                         # ucapan dihentikan -> tidak bicara lagi
        self.assertFalse(self.b.decide(self.gone, quiet, 105.4, FLAGS)['go_idle'])
        self.assertFalse(self.b.decide(self.gone, quiet, 107.5, FLAGS)['go_idle'], '2 dtk sesudah ucapan berhenti')
        self.assertTrue(self.b.decide(self.gone, quiet, 108.6, FLAGS)['go_idle'], '3 dtk sesudah ucapan berhenti')

    def test_crowd_does_not_delay_return(self):
        """Ada orang lain di bingkai (lobi ramai), tetapi orang yang disapa sudah pergi: tetap kembali ±3 dtk."""
        self.greet()
        self.b.decide(self.crowd, self.talk(), 104, FLAGS)
        self.assertTrue(self.b.decide(self.crowd, self.talk(), 105.2, FLAGS)['abort_greet'])
        quiet = ctx(ui_screen='home', touch_age=1e9)
        self.b.decide(self.crowd, quiet, 105.4, FLAGS)
        self.assertTrue(self.b.decide(self.crowd, quiet, 108.8, FLAGS)['go_idle'])

    def test_not_aborted_when_touched_or_other_speech_or_person_present(self):
        self.greet()
        self.assertFalse(self.b.decide(self.here, self.talk(), 106, FLAGS)['abort_greet'], 'orangnya masih di dekat robot')
        self.assertFalse(self.b.decide(self.gone, ctx(ui_screen='home', speaking=True, speaking_kind='navigation', touch_age=1e9), 106, FLAGS)['abort_greet'])
        self.assertFalse(self.b.decide(self.gone, ctx(ui_screen='destinations', speaking=True, speaking_kind='welcome', touch_age=2), 108, FLAGS)['abort_greet'],
                         'sudah menyentuh layar: pengunjung memakai, jangan potong ucapan')
        self.assertFalse(self.b.decide(P.Presence().view(), self.talk(), 109, FLAGS)['abort_greet'], 'kamera tidak tersedia: jangan memotong ucapan')

    def test_person_returning_within_a_second_does_not_abort(self):
        self.greet()
        self.b.decide(self.gone, self.talk(), 104, FLAGS)
        self.assertFalse(self.b.decide(self.here, self.talk(), 104.7, FLAGS)['abort_greet'])
        self.assertFalse(self.b.decide(self.here, self.talk(), 106, FLAGS)['abort_greet'])


class IdleReturnTests(unittest.TestCase):
    """Layar kembali ke posisi awal bila pengunjung pergi (aturan 'tidak ada orang'; aturan tak-menyentuh dimatikan di sini)."""

    def setUp(self):
        for k in list(os.environ):
            if k.startswith('PRESENCE_') and k != 'PRESENCE_ENABLE':
                del os.environ[k]
        os.environ.update(PRESENCE_IDLE_UNUSED_S='12', PRESENCE_IDLE_NOTOUCH_S='100000')
        self.b = P.Behavior()

    def tearDown(self):
        os.environ.pop('PRESENCE_IDLE_UNUSED_S', None)
        os.environ.pop('PRESENCE_IDLE_NOTOUCH_S', None)

    def greet(self, t=100):
        self.assertTrue(self.b.decide(locked_view(), ctx(), t, FLAGS)['greet'])

    def test_greeted_then_left_without_touch_returns_fast(self):
        self.greet()
        gone = view(st=state())
        c = ctx(ui_screen='home', touch_age=1e9)
        self.assertFalse(self.b.decide(gone, c, 105, FLAGS)['go_idle'])
        self.assertFalse(self.b.decide(gone, c, 115, FLAGS)['go_idle'], '10 dtk belum cukup (12 dtk)')
        self.assertTrue(self.b.decide(gone, c, 118, FLAGS)['go_idle'])

    def test_absence_counts_even_while_tracker_still_searching(self):
        self.greet()
        gone = lostv('SEARCHING')                                           # pelacak masih mencari, tetapi tidak ada orang
        c = ctx(ui_screen='home', touch_age=1e9)
        self.b.decide(gone, c, 105, FLAGS)
        self.assertTrue(self.b.decide(gone, c, 118, FLAGS)['go_idle'])

    def test_touched_screen_waits_longer(self):
        self.greet()
        gone = view(st=state())
        c = lambda ta: ctx(ui_screen='destinations', touch_age=ta)
        self.b.decide(gone, c(2), 105, FLAGS)
        self.assertFalse(self.b.decide(gone, c(14), 117, FLAGS)['go_idle'], 'sudah dipakai: jangan cepat-cepat idle')
        self.assertFalse(self.b.decide(gone, c(44), 147, FLAGS)['go_idle'])
        self.assertTrue(self.b.decide(gone, c(60), 151, FLAGS)['go_idle'])

    def test_person_returns_cancels_idle(self):
        self.greet()
        c = ctx(ui_screen='home', touch_age=1e9)
        self.b.decide(view(st=state()), c, 105, FLAGS)
        self.b.decide(view(st=state(state='LOCKED', people=1, engaged=True, visit_id=1, engaged_distance=0.9)), c, 112, FLAGS)   # menatap lagi
        self.assertFalse(self.b.decide(view(st=state()), c, 120, FLAGS)['go_idle'])
        self.assertTrue(self.b.decide(view(st=state()), c, 133, FLAGS)['go_idle'])

    def test_not_while_busy_or_speaking(self):
        self.greet()
        gone = view(st=state())
        self.b.decide(gone, ctx(ui_screen='home'), 105, FLAGS)
        for c in (ctx(ui_screen='home', nav_busy=True), ctx(ui_screen='home', speaking=True), ctx(ui_screen='home', job_active=True)):
            self.assertFalse(self.b.decide(gone, c, 130, FLAGS)['go_idle'])

    def test_unavailable_presence_never_idles(self):
        self.greet()
        down = P.Presence().view()
        for t in (120, 200, 400):
            self.assertFalse(self.b.decide(down, ctx(ui_screen='home'), t, FLAGS)['go_idle'])


class BackendIntegrationTests(unittest.TestCase):
    """Backend sungguhan (NAV_MODE=sim) + penerima HTTP sungguhan; suara dipalsukan."""

    @classmethod
    def setUpClass(cls):
        os.environ.update(PRESENCE_ENABLE='1', PRESENCE_PORT='0', PRESENCE_BIND='127.0.0.1', LLM_WARMUP='0',
                          SPEECH_PREWARM='0', NAV_MODE='sim', RETURN_TO_LOBBY='1', PRESENCE_GREET_COOLDOWN_S='0.2',
                          PRESENCE_GREET_QUIET_S='0.1', PRESENCE_FOLLOW_GRACE_S='0', PRESENCE_FOLLOW_LOST_S='0.6',
                          PRESENCE_FOLLOW_COOLDOWN_S='0.5', PRESENCE_IDLE_AFTER_S='1', PRESENCE_HOLD='0')
        from v8_backend import Backend
        cls.Backend = Backend

    def setUp(self):
        self.b = self.Backend()
        self.spoken = []
        self.b._speak_unlocked = lambda text, event: self.spoken.append(text)
        self.seq = 0
        self.session = 'sesi-%f' % time.time()

    def tearDown(self):
        self.b.close()

    def send(self, st):
        self.seq += 1
        body = json.dumps(payload(st, seq=self.seq, session=self.session)).encode()
        c = http.client.HTTPConnection('127.0.0.1', self.b.presence_rx.port, timeout=3)
        c.request('POST', '/presence', body=body, headers={
            'X-Presence-Sig': hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()})
        code = c.getresponse().status
        c.close()
        return code

    def pump(self, st, seconds, hz=10):
        end = time.time() + seconds
        while time.time() < end:
            self.assertEqual(self.send(st), 200)
            time.sleep(1 / hz)

    def welcomes(self):
        return [t for t in self.spoken if 'selamat datang' in t]

    def wait(self, cond, timeout=8.0, step=0.05):
        end = time.time() + timeout
        while time.time() < end:
            if cond():
                return True
            time.sleep(step)
        return cond()

    def test_disabled_by_default(self):
        os.environ['PRESENCE_ENABLE'] = '0'
        try:
            b = self.Backend()
            self.assertIsNone(b.presence)
            self.assertFalse(b.presence_ui('idle')['enabled'])
            self.assertEqual(b.presence_health(), {'enabled': False})
            b.close()
        finally:
            os.environ['PRESENCE_ENABLE'] = '1'

    def test_greets_once_and_ui_wakes(self):
        self.assertEqual(self.b.presence_ui('idle')['greet_id'], 0)
        self.pump(locked(lock=1), 1.5)
        self.assertEqual(len(self.welcomes()), 1, self.spoken)
        ui = self.b.presence_ui('idle')
        self.assertEqual(ui['greet_id'], 1)
        self.assertTrue(ui['available'])
        self.pump(locked(lock=1), 1.0)
        self.assertEqual(len(self.welcomes()), 1, 'lock yang sama tidak boleh disapa lagi')

    def test_no_greet_when_ui_not_idle(self):
        for _ in range(3):
            self.b.presence_ui('home')
            self.pump(locked(lock=1), 0.5)
        self.assertEqual(self.welcomes(), [])
        self.assertEqual(self.b.presence_ui('home')['greet_id'], 0)

    def test_no_greet_during_navigation(self):
        self.b.navigate(DOSEN_KEY, DOSEN_NAMA)
        self.pump(locked(lock=1), 1.5)
        self.assertEqual(self.welcomes(), [])

    def test_stale_presence_is_unavailable(self):
        self.pump(locked(lock=1), 0.5)
        time.sleep(3.0)
        ui = self.b.presence_ui('idle')
        self.assertFalse(ui['available'])
        self.assertEqual(ui['state'], 'IDLE')
        self.assertFalse(self.b.presence_health()['available'])

    def test_bad_signature_rejected_and_ignored(self):
        c = http.client.HTTPConnection('127.0.0.1', self.b.presence_rx.port, timeout=3)
        body = json.dumps(payload(locked(lock=9))).encode()
        c.request('POST', '/presence', body=body, headers={'X-Presence-Sig': 'salah'})
        self.assertEqual(c.getresponse().status, 403)
        time.sleep(0.6)
        self.assertEqual(self.welcomes(), [])
        self.assertFalse(self.b.presence_ui('idle')['available'])

    def test_screen_value_sanitized(self):
        self.b.presence_ui('idle')
        self.b.presence_ui('<script>alert(1)</script>')
        self.assertEqual(self.b.ui_screen, 'idle')

    def test_follow_hint_when_follower_lost_during_trip(self):
        self.b.navigate(DOSEN_KEY, DOSEN_NAMA)
        for _ in range(300):                                    # robot berangkat setelah ucapan selesai
            if self.b.nav_status()['status'] == 'navigating':
                break
            time.sleep(0.01)
        self.assertEqual(self.b.nav_status()['status'], 'navigating')
        self.pump(locked(lock=1), 0.5)
        self.assertFalse([t for t in self.spoken if 'ikuti saya ya' in t or 'yuk ikuti' in t.lower()][1:], 'masih terlihat: tidak mengingatkan')
        n0 = len(self.spoken)
        self.pump(state(state='IDLE'), 2.0)                     # pengguna hilang dari pandangan
        hints = [t for t in self.spoken[n0:] if 'ikuti saya' in t.lower()]
        self.assertGreaterEqual(len(hints), 1, self.spoken)

    def test_go_idle_signal(self):
        os.environ['PRESENCE_IDLE_AFTER_S'] = '1'
        self.b.last_touch = time.monotonic() - 100
        self.pump(state(), 2.5)
        self.assertTrue(self.b.presence_ui('home')['go_idle'])
        self.b.touch()
        time.sleep(0.5)
        self.assertFalse(self.b.presence_ui('home')['go_idle'])

    def test_greeting_speech_stops_and_screen_returns_when_greeted_person_leaves(self):
        """Sapaan panjang (±12 dtk) + orang yang disapa pergi: ucapan DIHENTIKAN & layar kembali ke awal, tidak menunggu ucapan habis."""
        import threading
        stopped = threading.Event()
        started = []

        def long_speech(text, event):                          # ucapan 'panjang': berjalan sampai dihentikan
            started.append(text)
            event.wait(30)
            if event.is_set():
                stopped.set()
        self.b._speak_unlocked = long_speech
        self.pump(locked(lock=1), 1.0)                          # mendekat & menatap -> disapa
        self.assertTrue(self.wait(lambda: len(started) >= 1, timeout=3), 'sapaan harus mulai')
        self.b.presence_ui('home')                              # layar sudah bangun
        t0 = time.time()
        end = t0 + 4.0
        while time.time() < end and not stopped.is_set():       # orang yang disapa pergi (tidak ada orang di bingkai)
            self.send(state())
            self.b.presence_ui('home')
            time.sleep(0.1)
        self.assertTrue(stopped.is_set(), 'ucapan sapaan harus dihentikan setelah orangnya pergi')
        dt = time.time() - t0
        print(f'\n[ukur] orang pergi -> ucapan sapaan dihentikan {dt:.2f} dtk', flush=True)
        self.assertGreaterEqual(dt, 0.8)
        self.assertLessEqual(dt, 3.0)
        end = time.time() + 8.0
        got = False
        while time.time() < end and not got:                    # lalu layar diminta kembali ke awal
            self.send(state())
            got = self.b.presence_ui('home')['go_idle']
            time.sleep(0.2)
        self.assertTrue(got, 'layar harus diperintah kembali ke awal sekitar 3 dtk setelah ucapan berhenti')
        print(f'[ukur] orang pergi -> perintah kembali ke awal {time.time() - t0:.2f} dtk', flush=True)

    def test_go_idle_signal_is_latched_for_slow_polling(self):
        """Layar memeriksa tiap 0,5 dtk; sinyal kembali-ke-awal tidak boleh hanya menyala 1 tick (0,1 dtk)."""
        os.environ['PRESENCE_IDLE_AFTER_S'] = '1'
        self.b.last_touch = time.monotonic() - 100
        end = time.time() + 3.0
        while time.time() < end:
            self.send(state())
            time.sleep(0.1)
        seen = []
        end = time.time() + 2.5
        while time.time() < end:                                # layar sungguhan: polling tiap 0,5 dtk
            self.send(state())
            seen.append(self.b.presence_ui('home')['go_idle'])
            time.sleep(0.5)
        self.assertTrue(any(seen), f'sinyal terlewat oleh polling 0,5 dtk: {seen}')
        self.assertFalse(self.b.presence_ui('idle')['go_idle'], 'layar sudah di awal: sinyal selesai')
        self.assertFalse(self.b.presence_ui('home')['go_idle'], 'dan tidak muncul lagi tanpa pemicu baru')

    def test_touch_cancels_pending_go_idle(self):
        os.environ['PRESENCE_IDLE_AFTER_S'] = '1'
        self.b.last_touch = time.monotonic() - 100
        end = time.time() + 3.5
        while time.time() < end and not self.b.presence_ui('home')['go_idle']:
            self.send(state())
            time.sleep(0.1)
        self.assertTrue(self.b.presence_ui('home')['go_idle'])
        self.b.touch()
        self.assertFalse(self.b.presence_ui('home')['go_idle'], 'disentuh: pengunjung masih ada')

    def test_health_in_api(self):
        self.pump(locked(lock=1), 0.5)
        h = self.b.presence_health()
        self.assertTrue(h['enabled'])
        self.assertTrue(h['available'])
        self.assertEqual(h['source'], 'laptop')


class BusySignalTests(unittest.TestCase):
    """Robot melaporkan 'sedang dipakai' agar layanan kamera melepas kunci bila tidak jadi dipakai."""

    def post(self, rx, st, seq):
        body = json.dumps(payload(st, seq=seq, session='busy-%f' % time.time())).encode()
        c = http.client.HTTPConnection('127.0.0.1', rx.port, timeout=3)
        c.request('POST', '/presence', body=body, headers={'X-Presence-Sig': hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()})
        r = c.getresponse()
        data = json.loads(r.read())
        c.close()
        return data

    def test_reply_includes_busy(self):
        for val in (True, False):
            rx = P.Receiver(P.Presence(), host='127.0.0.1', port=0, log=lambda m: None, busy_fn=lambda v=val: v)
            self.assertTrue(rx.start())
            try:
                self.assertEqual(self.post(rx, locked(), 1).get('busy'), val)
            finally:
                rx.stop()

    def test_no_busy_when_unknown_or_failing(self):
        def boom():
            raise RuntimeError('x')
        for fn in (None, boom):
            rx = P.Receiver(P.Presence(), host='127.0.0.1', port=0, log=lambda m: None, busy_fn=fn)
            self.assertTrue(rx.start())
            try:
                self.assertNotIn('busy', self.post(rx, locked(), 1))
            finally:
                rx.stop()

    def test_busy_not_reported_on_rejected_packet(self):
        rx = P.Receiver(P.Presence(), host='127.0.0.1', port=0, log=lambda m: None, busy_fn=lambda: True)
        self.assertTrue(rx.start())
        try:
            body = json.dumps({'v': 1, 'session': 's', 'seq': 1, 'state': {'state': 'HACK'}}).encode()
            c = http.client.HTTPConnection('127.0.0.1', rx.port, timeout=3)
            c.request('POST', '/presence', body=body, headers={'X-Presence-Sig': hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()})
            r = c.getresponse()
            self.assertEqual(r.status, 400)
            self.assertNotIn('busy', json.loads(r.read()))
        finally:
            rx.stop()


class BackendBusyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._saved = {k: os.environ.get(k) for k in ('PRESENCE_BUSY_TOUCH_S', 'PRESENCE_HOLD', 'PRESENCE_GREET', 'PRESENCE_GO_IDLE')}
        os.environ.update(PRESENCE_ENABLE='1', PRESENCE_PORT='0', PRESENCE_BIND='127.0.0.1', LLM_WARMUP='0', SPEECH_PREWARM='0',
                          NAV_MODE='sim', RETURN_TO_LOBBY='1', PRESENCE_BUSY_TOUCH_S='0.6', PRESENCE_HOLD='0',
                          PRESENCE_GREET='0', PRESENCE_GO_IDLE='0')
        from v8_backend import Backend
        cls.Backend = Backend

    @classmethod
    def tearDownClass(cls):
        for k, v in cls._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def setUp(self):
        self.b = self.Backend()
        self.b._speak_unlocked = lambda text, event: None

    def tearDown(self):
        self.b.close()

    def test_idle_is_not_busy(self):
        self.assertFalse(self.b._robot_busy())

    def test_touch_counts_then_expires(self):
        self.b.touch()
        self.assertTrue(self.b._robot_busy())
        time.sleep(0.9)
        self.assertFalse(self.b._robot_busy())

    def test_robot_own_speech_is_not_use(self):
        """Sapaan robot sendiri tidak boleh dihitung sebagai 'dipakai' (kalau tidak, kunci tidak akan pernah lepas)."""
        self.b.announce('Halo', 'welcome')
        self.b.announcement['status'] = 'speaking'
        self.assertFalse(self.b._robot_busy())

    def test_voice_job_counts(self):
        import threading
        self.b.jobs['x'] = {'done': False, '_cancel': threading.Event(), '_stop': threading.Event()}
        self.assertTrue(self.b._robot_busy())
        self.b.jobs['x']['done'] = True
        self.assertFalse(self.b._robot_busy())

    def test_trip_counts_until_finished(self):
        self.b.navigate(DOSEN_KEY, DOSEN_NAMA)
        self.assertTrue(self.b._robot_busy())
        self.b.cancel_nav()
        time.sleep(0.3)
        self.assertFalse(self.b._robot_busy())

    def test_arrival_dialog_counts_but_lobby_return_does_not(self):
        self.b.navigate(DOSEN_KEY, DOSEN_NAMA)
        for _ in range(300):
            if self.b.navigation['status'] == 'navigating':
                break
            time.sleep(0.01)
        self.b.controller.goals[self.b.navigation['goal_id']]['t'] -= 10
        for _ in range(100):
            if self.b.nav_status()['status'] == 'arrived':
                break
            time.sleep(0.02)
        self.assertTrue(self.b._robot_busy(), 'dialog "sudah jelas?" masih menunggu pengunjung')
        self.b.navigation['return'] = True                      # perjalanan pulang yang sudah tiba di lobi
        self.b.navigation['key'] = 'lobby'
        self.assertFalse(self.b._robot_busy())

    def test_return_trip_to_lobby_is_not_use(self):
        """Robot pulang ke lobi sendiri: orang yang lewat tidak boleh dianggap pemakai (kunci tidak dibuat)."""
        self.b.navigate('lobby', 'Lobi', speak=False, home=True)
        for _ in range(300):
            if self.b.navigation and self.b.navigation['status'] == 'navigating':
                break
            time.sleep(0.01)
        self.assertTrue(self.b.navigation['return'])
        self.assertFalse(self.b._robot_busy())
        self.b.touch()
        self.assertTrue(self.b._robot_busy(), 'tetapi sentuhan layar tetap dihitung dipakai')

    def test_http_reply_carries_busy(self):
        body = json.dumps(payload(locked(), seq=1, session='bb-%f' % time.time())).encode()

        def ask():
            c = http.client.HTTPConnection('127.0.0.1', self.b.presence_rx.port, timeout=3)
            body2 = json.dumps(payload(locked(), seq=ask.n, session=ask.sess)).encode()
            ask.n += 1
            c.request('POST', '/presence', body=body2, headers={'X-Presence-Sig': hmac.new(SECRET.encode(), body2, hashlib.sha256).hexdigest()})
            d = json.loads(c.getresponse().read())
            c.close()
            return d['busy']
        ask.n, ask.sess = 1, 'bb-%f' % time.time()
        self.assertFalse(ask())
        self.b.touch()
        self.assertTrue(ask())


class HoldIntegrationTests(unittest.TestCase):
    """Backend sungguhan + SimController: robot berhenti, lanjut, menyerah, batal."""

    @classmethod
    def tearDownClass(cls):
        for k, v in cls._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    @classmethod
    def setUpClass(cls):
        keys = ['PRESENCE_HOLD', 'PRESENCE_HOLD_AFTER_S', 'PRESENCE_HOLD_GRACE_S', 'PRESENCE_HOLD_MAX_S', 'PRESENCE_HOLD_REMIND_S',
                'PRESENCE_RESUME_STABLE_S', 'NAV_RETRY_DELAY', 'NAV_CLEAR_SETTLE', 'NAV_DEPART_PAUSE', 'PRESENCE_GREET',
                'PRESENCE_GO_IDLE', 'PRESENCE_FOLLOW_HINT']
        cls._saved = {k: os.environ.get(k) for k in keys}
        os.environ.update(PRESENCE_ENABLE='1', PRESENCE_PORT='0', PRESENCE_BIND='127.0.0.1', LLM_WARMUP='0', SPEECH_PREWARM='0',
                          NAV_MODE='sim', RETURN_TO_LOBBY='1', PRESENCE_HOLD='1', PRESENCE_HOLD_AFTER_S='0.6',
                          PRESENCE_HOLD_GRACE_S='0.2', PRESENCE_HOLD_MAX_S='4', PRESENCE_HOLD_REMIND_S='2',
                          PRESENCE_RESUME_STABLE_S='0.4', NAV_RETRY_DELAY='0.1', NAV_CLEAR_SETTLE='0.1', NAV_DEPART_PAUSE='0.05',
                          PRESENCE_GREET='0', PRESENCE_GO_IDLE='0', PRESENCE_FOLLOW_HINT='0')
        from v8_backend import Backend
        cls.Backend = Backend

    def setUp(self):
        self.b = self.Backend()
        self.spoken = []
        self.b._speak_unlocked = lambda text, event: self.spoken.append(text)
        self.seq, self.session = 0, 'sesi-%f' % time.time()
        self.cur = locked(lock=1)
        import threading
        self.stop = threading.Event()
        self.th = threading.Thread(target=self._pump, daemon=True)
        self.th.start()

    def tearDown(self):
        self.stop.set()
        self.th.join(timeout=2)
        self.b.close()

    def _pump(self):
        while not self.stop.is_set():
            if self.cur is not None:
                self.seq += 1
                body = json.dumps(payload(self.cur, seq=self.seq, session=self.session)).encode()
                try:
                    c = http.client.HTTPConnection('127.0.0.1', self.b.presence_rx.port, timeout=2)
                    c.request('POST', '/presence', body=body, headers={
                        'X-Presence-Sig': hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()})
                    c.getresponse().read()
                    c.close()
                except Exception:
                    pass
            time.sleep(0.1)

    def wait(self, cond, timeout=8.0, step=0.05):
        end = time.time() + timeout
        while time.time() < end:
            if cond():
                return True
            time.sleep(step)
        return cond()

    def start_trip(self):
        time.sleep(0.4)                                          # pengguna sudah terkunci sebelum menekan tujuan
        self.b.navigate(DOSEN_KEY, DOSEN_NAMA)
        self.assertTrue(self.wait(lambda: self.b.navigation and self.b.navigation['status'] == 'navigating'))
        self.goal0 = self.b.navigation['goal_id']
        time.sleep(0.4)

    def lose_user(self):
        self.cur = state(state='SEARCHING')

    def test_stops_when_follower_lost_and_resumes_when_back(self):
        self.start_trip()
        self.lose_user()
        self.assertTrue(self.wait(lambda: self.b.presence_ui('navigating')['hold']), 'robot harus berhenti')
        self.assertTrue(self.wait(lambda: self.b.controller.goals[self.goal0]['cancelled'], timeout=3),
                        'goal Nav2 harus dibatalkan (robot berhenti)')
        self.assertEqual(self.b.nav_status()['status'], 'navigating', 'perjalanan tetap hidup, bukan batal')
        self.assertTrue(self.wait(lambda: any('tertinggal' in t for t in self.spoken), timeout=3), self.spoken)
        time.sleep(1.0)
        self.assertEqual(self.b.nav_status()['status'], 'navigating')       # tidak menganggap goal lama 'dibatalkan'
        # pengguna kembali
        self.cur = locked(lock=1)
        self.assertTrue(self.wait(lambda: not self.b.presence_ui('navigating')['hold'] and self.b.navigation['status'] == 'navigating'
                                  and self.b.navigation['goal_id'] not in (None, self.goal0), timeout=10))
        self.assertTrue(self.b.navigation['goal_id'].endswith('-jeda1'))
        self.assertTrue(self.wait(lambda: any('lanjut' in t for t in self.spoken), timeout=3), self.spoken)
        self.b.controller.goals[self.b.navigation['goal_id']]['t'] -= 10    # simulasi 9 dtk berlalu
        self.assertTrue(self.wait(lambda: self.b.nav_status()['status'] == 'arrived'), 'setelah lanjut, harus bisa tiba')

    def test_stop_latency_with_production_numbers(self):
        """Ukur dari pengguna HILANG sampai goal Nav2 dibatalkan & robot berucap, dengan angka produksi (berhenti setelah 2 dtk).
        Tidak boleh terlalu cepat (salah berhenti saat tertutup sesaat) dan tidak boleh terlalu lambat."""
        saved = os.environ.get('PRESENCE_HOLD_AFTER_S')
        os.environ['PRESENCE_HOLD_AFTER_S'] = '2'
        try:
            self.start_trip()
            t0 = time.time()
            self.lose_user()
            self.assertTrue(self.wait(lambda: self.b.controller.goals[self.goal0]['cancelled'], timeout=8))
            dt_cancel = time.time() - t0
            self.assertTrue(self.wait(lambda: any('tertinggal' in x for x in self.spoken), timeout=3))
            dt_say = time.time() - t0
            print(f'\n[ukur] pengguna hilang -> goal dibatalkan {dt_cancel:.2f} dtk, ucapan {dt_say:.2f} dtk', flush=True)
            self.assertGreaterEqual(dt_cancel, 1.7, 'terlalu cepat: berisiko salah berhenti')
            self.assertLessEqual(dt_cancel, 3.2, 'terlalu lambat')
            self.assertLessEqual(dt_say - dt_cancel, 1.0, 'ucapan tidak boleh menunggu konfirmasi Nav2')
        finally:
            if saved is None:
                os.environ.pop('PRESENCE_HOLD_AFTER_S', None)
            else:
                os.environ['PRESENCE_HOLD_AFTER_S'] = saved

    def test_short_occlusion_does_not_stop(self):
        """Pengguna tertutup sesaat (<1,2 dtk) saat mengantar TIDAK boleh membuat robot berhenti."""
        saved = os.environ.get('PRESENCE_HOLD_AFTER_S')
        os.environ['PRESENCE_HOLD_AFTER_S'] = '2'
        try:
            self.start_trip()
            for _ in range(3):
                self.lose_user()
                time.sleep(1.2)
                self.cur = locked(lock=1)
                time.sleep(1.0)
            self.assertFalse(self.b.presence_ui('navigating')['hold'])
            self.assertFalse(self.b.controller.goals[self.goal0]['cancelled'])
        finally:
            if saved is None:
                os.environ.pop('PRESENCE_HOLD_AFTER_S', None)
            else:
                os.environ['PRESENCE_HOLD_AFTER_S'] = saved

    def test_friend_inherits_lock_robot_stops_and_resumes_only_for_real_user(self):
        """Kasus uji lapangan: pengguna hilang, teman menggantikan (status tetap LOCKED tapi identitas tidak terverifikasi).
        Robot HARUS berhenti; hanya pengguna asli (terverifikasi, skor wajah tinggi) yang boleh melanjutkan."""
        self.start_trip()
        self.cur = locked(lock=1, verified=False)                  # teman mewarisi kunci
        self.assertTrue(self.wait(lambda: self.b.presence_ui('navigating')['hold'], timeout=8), 'robot harus berhenti walau status LOCKED')
        self.assertTrue(self.wait(lambda: self.b.controller.goals[self.goal0]['cancelled'], timeout=3))
        time.sleep(1.5)
        self.assertTrue(self.b.presence_ui('navigating')['hold'], 'teman (tidak terverifikasi) tidak boleh melanjutkan')
        self.cur = locked(lock=1, face_score=0.30)                 # terverifikasi tetapi wajah terlihat skor rendah
        time.sleep(1.5)
        self.assertTrue(self.b.presence_ui('navigating')['hold'], 'skor wajah rendah: bukan pengguna')
        self.cur = locked(lock=1, face_score=0.62)                 # pengguna asli kembali
        self.assertTrue(self.wait(lambda: not self.b.presence_ui('navigating')['hold'], timeout=10), 'pengguna asli boleh melanjutkan')

    def test_gives_up_and_returns_to_lobby(self):
        self.start_trip()
        self.lose_user()
        self.assertTrue(self.wait(lambda: self.b.presence_ui('navigating')['hold']))
        self.assertTrue(self.wait(lambda: self.b.navigation and self.b.navigation.get('key') == 'lobby'
                                  and self.b.navigation.get('return'), timeout=12), 'menyerah -> pulang ke lobi')
        self.assertTrue(self.wait(lambda: any('kembali ke lobi' in t for t in self.spoken), timeout=3), self.spoken)
        self.assertFalse(self.b.presence_ui('navigating')['hold'])

    def test_cancel_button_while_holding(self):
        self.start_trip()
        self.lose_user()
        self.assertTrue(self.wait(lambda: self.b.presence_ui('navigating')['hold']))
        r = self.b.cancel_nav()
        self.assertEqual(r['status'], 'cancelled', 'Batalkan saat berhenti tidak boleh macet di cancelling')
        self.assertFalse(self.b.presence_ui('navigating')['hold'])
        self.assertTrue(self.wait(lambda: any('batalkan' in t for t in self.spoken), timeout=3))
        self.cur = locked(lock=1)
        time.sleep(1.0)
        self.assertEqual(self.b.nav_status()['status'], 'cancelled', 'tidak boleh dilanjutkan setelah dibatalkan')

    def test_no_stop_without_follower_or_without_camera(self):
        self.cur = state()                                       # tidak ada yang terkunci saat berangkat
        self.start_trip()
        time.sleep(2.0)
        self.assertFalse(self.b.presence_ui('navigating')['hold'])
        self.assertEqual(self.b.nav_status()['status'], 'navigating')

    def test_presence_dies_during_trip_does_not_stop(self):
        self.start_trip()
        self.cur = None                                          # laptop mati: tidak ada heartbeat lagi
        time.sleep(4.5)
        self.assertFalse(self.b.presence_ui('navigating')['hold'], 'laptop mati: robot tetap berjalan')
        self.assertEqual(self.b.nav_status()['status'], 'navigating')
        self.assertFalse(self.b.controller.goals[self.goal0]['cancelled'])

    def test_arrival_still_works_when_user_follows(self):
        self.start_trip()
        self.b.controller.goals[self.goal0]['t'] -= 10
        self.assertTrue(self.wait(lambda: self.b.nav_status()['status'] == 'arrived'))
        self.assertFalse(self.b.presence_ui('arrived')['hold'])


if __name__ == '__main__':
    unittest.main()
