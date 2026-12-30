"""Titik meja dosen (FIX_JOS) dengan jembatan palsu: koordinat benar, cadangan jurusan, penolakan ramah, peta harus cocok."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.update(NAV_HEARTBEAT_TIMEOUT='1.5', NAV_ACCEPT_TIMEOUT='2', LLM_WARMUP='0', TTS_DISABLED='1', NAV_DEPART_PAUSE='0.05')
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'src'))
from v8_backend import Backend, NavFailed  # noqa: E402
from nav_controller import RosController  # noqa: E402
from lecturer_registry import DOSEN  # noqa: E402

FULL = {row[2]: (row[0], row[1]) for row in DOSEN}
TMP = Path(tempfile.mkdtemp())
(TMP / 'FIX_JOS.pgm').write_bytes(b'P5\n271 233\n255\n' + b'\xfe' * (271 * 233))
(TMP / 'FIX_JOS.yaml').write_text('image: FIX_JOS.pgm\nresolution: 0.05\norigin: [-7.092, -7.919, 0]\n')


def waypoints(**extra):
    data = {'peta': 'FIX_JOS', 'waypoints': {'wp_lobi': {'x': 0.0, 'y': 0.0, 'yaw': 0.0},
                                             'wp_komputer': {'x': None, 'y': None, 'yaw': None},
                                             'wp_elektro': {'x': None, 'y': None, 'yaw': None}},
            'dosen': {'Pak Yani': {'x': 0.5886, 'y': -3.5276, 'yaw': 0.0}, 'Pak Pang': {'x': 2.3634, 'y': -3.1393, 'yaw': 0.0}}}
    data.update(extra)
    path = TMP / f'wp_{time.time()}.json'
    path.write_text(json.dumps(data))
    return path


class TitikDosen(unittest.TestCase):
    def make(self, wp=None, map_yaml=None):
        os.environ.update(FAKE_MODE='ok', FAKE_AFTER='30', FAKE_LOG=str(TMP / f'log_{time.time()}.txt'))
        b = Backend()
        b.controller.shutdown()
        b.controller = RosController([sys.executable, str(HERE / 'fake_nav_bridge.py')], wp or waypoints(),
                                     str(map_yaml or TMP / 'FIX_JOS.yaml'))
        b.spoken = []
        def announce(text, kind='manual', on_done=None):  # ucapan selesai seketika -> robot berangkat
            b.spoken.append((kind, text))
            if on_done:
                on_done()
        b.announce = announce
        end = time.time() + 5
        while not b.controller.health()['bridge'] and time.time() < end:
            time.sleep(0.05)
        self.b = b
        return b

    def tearDown(self):
        self.b.controller.shutdown()

    def goals(self, expect=1):
        """Goal yang diterima jembatan palsu (log ditulis sesaat setelah 'accepted', jadi tunggu sebentar)."""
        log = Path(os.environ['FAKE_LOG'])
        end = time.time() + 1.0
        while time.time() < end:
            lines = log.read_text().splitlines() if log.exists() else []
            if len(lines) >= expect:
                break
            time.sleep(0.02)
        return [json.loads(line) for line in lines]

    def test_yani_and_pang_use_desk_points(self):
        b = self.make()
        for i, (nick, xy) in enumerate((('Pak Yani', (0.5886, -3.5276)), ('Pak Pang', (2.3634, -3.1393)))):
            key, name = FULL[nick]
            r = b.navigate(key, name)
            self.assertEqual(r['status'], 'preparing')  # bicara dulu, lalu berangkat
            g = self.goals(i + 1)[-1]
            self.assertEqual((g['x'], g['y']), xy)
            self.assertEqual(r['place'], f'meja {nick}')
            b.cancel_nav()

    def test_lecturer_without_point_refused_and_spoken(self):
        b = self.make()
        key, name = FULL['Pak Sus']
        with self.assertRaises(NavFailed) as ctx:
            b.navigate(key, name)
        msg = str(ctx.exception)
        self.assertIn('Pak Sus', msg)
        self.assertIn('Pak Yani', msg)
        self.assertIn('Pak Pang', msg)
        self.assertEqual(b.spoken[-1], ('failure', msg))
        self.assertEqual(self.goals(expect=99), [])
        self.assertIsNone(b.navigation)

    def test_department_point_used_as_fallback(self):
        wp = waypoints(waypoints={'wp_lobi': {'x': 0.0, 'y': 0.0, 'yaw': 0.0},
                                  'wp_komputer': {'x': 1.0, 'y': -1.0, 'yaw': 0.5}})
        b = self.make(wp)
        key, name = FULL['Pak Sus']
        r = b.navigate(key, name)
        self.assertEqual((self.goals()[-1]['x'], self.goals()[-1]['y']), (1.0, -1.0))
        self.assertEqual(r['place'], 'ruang dosen Teknik Komputer')

    def test_lobby_is_start_point(self):
        b = self.make()
        b.navigate('lobby', 'Lobi')
        g = self.goals()[-1]
        self.assertEqual((g['x'], g['y'], g['yaw']), (0.0, 0.0, 0.0))

    def test_points_from_other_map_refused(self):
        b = self.make(waypoints(peta='labrosdalam'))
        key, name = FULL['Pak Yani']
        with self.assertRaises(NavFailed):
            b.navigate(key, name)
        self.assertEqual(self.goals(expect=99), [])

    def test_voice_request_unavailable_speaks_reason(self):
        b = self.make()
        key, name = FULL['Bu Orin']
        res = {'intent': 'navigate', 'reply': 'Oke, saya antar', 'target_name': name,
               'destination': {'target_name': name, 'waypoint': 'wp_komputer'}}
        out = b._start_voice_navigation(res)
        self.assertEqual(out['intent'], 'nav_failed')
        self.assertIn('Bu Orin', out['reply'])
        self.assertNotIn('ikuti saya', out['reply'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
