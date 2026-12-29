"""Data peta untuk layar 'Sedang Mengantar': PNG valid, pemetaan koordinat konsisten, objek & titik ikut terbawa."""
import base64,json,os,struct,sys,tempfile,unittest,zlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'src'))
import numpy as np
import nav_map as nm

TMP=Path(tempfile.mkdtemp())
def make_map():
    g=np.full((40,60),205,np.uint8);g[5:35,5:55]=254;g[5,5:55]=0;g[34,5:55]=0;g[5:35,5]=0;g[5:35,54]=0;g[20,30]=0   # kotak 3x2,5 m + satu bintik
    (TMP/'uji.pgm').write_bytes(b'P5\n60 40\n255\n'+g.tobytes())
    (TMP/'uji.yaml').write_text('image: uji.pgm\nresolution: 0.05\norigin: [-1.0, -1.0, 0.0]\nnegate: 0\n')
make_map()
(TMP/'sem.json').write_text(json.dumps({'objects':[{'c':'chair','o':[0.5,0.5],'s':[0.4,0.4],'a':30,'p':1},{'c':'bad'}]}))
(TMP/'wp.json').write_text(json.dumps({'waypoints':{'wp_lobi':{'x':0,'y':0,'yaw':0},'wp_komputer':{'x':None,'y':None,'yaw':None}},
                                       'dosen':{'Pak Yani':{'x':1.0,'y':0.5,'yaw':0},'Pak Sus':{'x':None,'y':None,'yaw':None}}}))

class NavMapTests(unittest.TestCase):
    def test_png_is_valid_and_sized(self):
        b=nm.build_bundle(TMP/'uji.yaml',TMP/'sem.json',TMP/'wp.json')
        png=base64.b64decode(b['image'].split(',',1)[1]);self.assertEqual(png[:8],b'\x89PNG\r\n\x1a\n')
        w,h=struct.unpack('>II',png[16:24]);self.assertEqual([w,h],b['size'])
        i=png.index(b'IDAT');n=struct.unpack('>I',png[i-4:i])[0];raw=zlib.decompress(png[i+4:i+4+n]);self.assertEqual(len(raw),h*(1+w*4))
    def test_bounds_match_pixels(self):
        b=nm.build_bundle(TMP/'uji.yaml',TMP/'sem.json',TMP/'wp.json');x0,y0,x1,y1=b['bounds']
        self.assertAlmostEqual((x1-x0)/b['resolution']*nm.SCALE,b['size'][0],delta=1);self.assertAlmostEqual((y1-y0)/b['resolution']*nm.SCALE,b['size'][1],delta=1)
        self.assertLessEqual(x0,-0.75+0.01);self.assertGreaterEqual(x1,1.75-0.01)             # area terpeta (-0.75..1.75) tercakup
    def test_objects_and_points(self):
        b=nm.build_bundle(TMP/'uji.yaml',TMP/'sem.json',TMP/'wp.json')
        self.assertEqual(len(b['objects']),1);self.assertEqual(b['objects'][0]['c'],'chair')       # objek rusak dibuang
        self.assertEqual([p['n'] for p in b['points']],['Lobi','Pak Yani'])                       # titik kosong tidak tampil
    def test_pixels_inside_floor_opaque_outside_clear(self):
        b=nm.build_bundle(TMP/'uji.yaml',TMP/'sem.json',TMP/'wp.json')
        png=base64.b64decode(b['image'].split(',',1)[1]);w,h=b['size']
        i=png.index(b'IDAT');n=struct.unpack('>I',png[i-4:i])[0];raw=zlib.decompress(png[i+4:i+4+n])
        px=lambda x,y:raw[y*(1+w*4)+1+x*4:y*(1+w*4)+1+x*4+4]
        cx,cy=w//2,h//2+10;self.assertGreater(px(cx,cy)[3],240)                                    # lantai terisi
        self.assertEqual(px(0,0)[3],0)                                                              # sudut luar transparan
    def test_missing_semantic_still_works(self):
        b=nm.build_bundle(TMP/'uji.yaml',TMP/'tidak_ada.json',TMP/'wp.json');self.assertEqual(b['objects'],[])

if __name__=='__main__':unittest.main(verbosity=2)
