"""Titik berhenti lapang di depan meja (tanpa ROS)."""
import math,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'src'))
from nav_approach import Grid, approach_pose

def grid(w=60,h=60,fill=0):
    return Grid(w,h,0.05,0.0,0.0,[fill]*(w*h))
def put(g,c,r,v):g.data[r*g.w+c]=v

class Approach(unittest.TestCase):
    def test_free_goal_unchanged(self):
        g=grid();self.assertEqual(approach_pose(g,None,1.0,1.0,0.7),(1.0,1.0,0.7,0.0))
    def test_desk_goal_moves_to_nearest_free_and_faces_desk(self):
        g=grid()
        for c in range(14,27):
            for r in range(14,27):put(g,c,r,100 if abs(c-20)<=2 and abs(r-20)<=2 else 99 if abs(c-20)<=4 and abs(r-20)<=4 else 80)
        x,y,yaw,d=approach_pose(g,None,1.025,1.025,0.0)
        self.assertLessEqual(g.value(*g.cell(x,y)),60)
        self.assertTrue(0.3<d<=1.5)
        self.assertAlmostEqual(yaw,math.atan2(1.025-y,1.025-x),5)
    def test_wall_between_is_not_used(self):
        g=grid();s=grid()
        for r in range(60):
            for c in range(60):put(g,c,r,100 if c<=31 else 0)      # semua di kiri (termasuk tujuan) terisi
        for r in range(60):put(s,30,r,100)                           # dinding statis di antara
        self.assertIsNone(approach_pose(g,s,1.0,1.5,0.0))           # sisi kanan hanya terjangkau menembus dinding
        self.assertIsNotNone(approach_pose(g,None,1.0,1.5,0.0))     # tanpa dinding: boleh
    def test_nothing_free_within_radius(self):
        self.assertIsNone(approach_pose(grid(fill=100),None,1.5,1.5,0.0))
    def test_unknown_goal_cell_adjusted(self):
        g=grid();put(g,*g.cell(1.0,1.0),-1)
        x,y,_,d=approach_pose(g,None,1.0,1.0,0.0);self.assertGreater(d,0)

if __name__=='__main__':unittest.main(verbosity=2)
