"""Kapan robot bilang permisi / terima kasih / cari jalan lain (tanpa ROS)."""
import math,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'src'))
from nav_guard import GoalWatch, person_ahead, is_reset_pose

def run(w,seq):
    out=[]
    for t,speed,person,dist in seq:out+= [(t,e) for e in w.update(t,speed,person,dist)]
    return out

def run5(w,seq):
    out=[]
    for t,speed,person,dist,goal in seq:out+=[(t,e) for e in w.update(t,speed,person,dist,goal)]
    return out

class Guard(unittest.TestCase):
    def test_person_ahead_only_in_front(self):
        self.assertAlmostEqual(person_ahead([(1.0,0.0)]),1.0)
        self.assertIsNone(person_ahead([(0.0,1.0)]))      # di samping
        self.assertIsNone(person_ahead([(-1.0,0.0)]))     # di belakang
        self.assertIsNone(person_ahead([(2.0,0.0)]))      # jauh
        self.assertAlmostEqual(person_ahead([(1.2,0.1),(0.8,-0.2)]),math.hypot(0.8,0.2))
    def test_permisi_then_thanks(self):
        w=GoalWatch(0);seq=[(t/4,0.3,None,5-t*0.05) for t in range(8)]
        seq+=[(2+t/4,0.0,1.1,4.6) for t in range(8)]              # orang 1,1 m, robot berhenti
        seq+=[(4+t/4,0.25,None,4.6-t*0.06) for t in range(8)]     # orang pergi, robot jalan lagi
        ev=run(w,seq);names=[e for _,e in ev]
        self.assertEqual(names,['person_blocking','resumed'])
        self.assertGreaterEqual(ev[0][0],3.0)                     # setelah ~1 dtk berhenti, bukan seketika
    def test_close_person_immediate_and_repeat_every_8s(self):
        w=GoalWatch(0);ev=run(w,[(t/4,0.2,0.7,3.0) for t in range(80)])   # 20 dtk orang sangat dekat
        times=[t for t,e in ev if e=='person_blocking']
        self.assertEqual(times[0],0.0);self.assertEqual(len(times),3)       # 0, 8, 16 dtk
        self.assertNotIn('stuck',[e for _,e in ev])                         # menunggu orang bukan macet
    def test_stuck_without_progress(self):
        w=GoalWatch(0);ev=run(w,[(t/4,0.0,None,3.0) for t in range(4*45)])
        self.assertEqual([t for t,e in ev if e=='stuck'],[20.0])            # sekali, lalu jeda 30 dtk
    def test_progress_is_not_stuck(self):
        w=GoalWatch(0);ev=run(w,[(t/4,0.2,None,10-t*0.05) for t in range(4*40)])
        self.assertEqual(ev,[])
    def test_arrived_near_after_overshoot(self):
        w=GoalWatch(0)
        seq=[(t/4,0.25,None,3.0-t*0.06,3.0-t*0.06) for t in range(40)]           # mendekat
        seq+=[(10+t/4,0.0,None,0.23,0.23) for t in range(12)]                     # kelewatan 23 cm, berhenti
        ev=run5(w,seq);self.assertEqual([e for _,e in ev],['arrived_near']);self.assertGreaterEqual(ev[0][0],11.5)
    def test_no_permisi_and_no_stuck_at_destination(self):
        w=GoalWatch(0);ev=run5(w,[(t/4,0.0,0.6,0.3,0.3) for t in range(4*60)])    # orang (dosen) di depan, di tujuan
        self.assertEqual([e for _,e in ev],['arrived_near'])
    def test_far_from_goal_never_arrives(self):
        w=GoalWatch(0);ev=run5(w,[(t/4,0.0,None,2.0,2.0) for t in range(4*25)])
        self.assertNotIn('arrived_near',[e for _,e in ev])
    def test_reset_pose(self):
        self.assertTrue(is_reset_pose(-2.0,1.3,(-2.0,1.3)));self.assertFalse(is_reset_pose(4.3,0.8,(-2.0,1.3)))
        self.assertFalse(is_reset_pose(-2.0,1.3,None))

if __name__=='__main__':unittest.main(verbosity=2)
