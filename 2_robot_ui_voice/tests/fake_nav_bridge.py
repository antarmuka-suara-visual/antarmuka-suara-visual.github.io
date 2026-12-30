"""Jembatan palsu (tanpa ROS) dengan protokol sama seperti src/nav_bridge.py. Perilaku via FAKE_MODE."""
import json,os,sys,threading,time
mode=os.environ.get('FAKE_MODE','ok')
lock=threading.Lock()
def emit(**e):
    with lock:print(json.dumps(e),flush=True)
def hb():
    t0=time.time()
    while True:
        if mode=='stall_hb' and time.time()-t0>1.0:time.sleep(.2);continue
        emit(ev='hb',nav2=mode!='no_nav2',tf=mode!='not_localized');time.sleep(.3)
emit(ev='ready');threading.Thread(target=hb,daemon=True).start()
active={}
goals_seen=[0]
cleared=[False]
checks_after_fail=[0]
def trip(gid):  # orang menghalangi lalu menyingkir
    time.sleep(.2);emit(ev='person_blocking',id=gid);time.sleep(.6);emit(ev='resumed',id=gid)
def finish(gid,after,status):
    t=time.time()
    while time.time()-t<after:
        if active.get(gid)=='cancel':return
        time.sleep(.02)
    if mode=='stall_hb' or mode=='crash_after':
        return
    emit(ev='result',id=gid,status=status);active.pop(gid,None)
for line in sys.stdin:
    c=json.loads(line)
    if c['cmd']=='goal':
        gid=c['id']
        if mode=='no_nav2':emit(ev='rejected',id=gid,reason='nav2_unavailable');continue
        if mode=='not_localized':emit(ev='rejected',id=gid,reason='not_localized');continue
        if mode=='nav_refuse':emit(ev='rejected',id=gid,reason='ditolak Nav2');continue
        if mode=='silent':continue
        active[gid]='run';emit(ev='accepted',id=gid);emit(ev='pose',x=1.0,y=2.0,yaw=0.5);emit(ev='path',id=gid,pts=[[0,0],[1,1],[2,2]])
        open(os.environ['FAKE_LOG'],'a').write(json.dumps(c)+'\n')
        if mode=='crash':os._exit(1)
        goals_seen[0]+=1
        if mode=='block_then_go':threading.Thread(target=trip,args=(gid,),daemon=True).start()
        if mode in ('fail_once','fail_once_blocked','fail_once_never_open','gng_fail_nav2_ok') and goals_seen[0]==1:  # gagal di tengah jalan sekali
            threading.Thread(target=finish,args=(gid,0.2,'failed'),daemon=True).start();continue
        threading.Thread(target=finish,args=(gid,float(os.environ.get('FAKE_AFTER','0.6')),os.environ.get('FAKE_RESULT','succeeded')),daemon=True).start()
    elif c['cmd']=='check':  # pemeriksaan tanpa gerak (sebelum robot berkata 'saya antar')
        if mode=='silent':continue
        if mode=='no_nav2':emit(ev='rejected',id=c['id'],reason='nav2_unavailable');continue
        if mode=='not_localized':emit(ev='rejected',id=c['id'],reason='not_localized');continue
        if mode=='blocked':emit(ev='rejected',id=c['id'],reason='goal_blocked');continue
        if mode=='no_path':emit(ev='rejected',id=c['id'],reason='no_path');continue
        if mode=='stale_costmap' and not cleared[0]:emit(ev='rejected',id=c['id'],reason='no_path');continue  # tanda lama sampai dibersihkan
        if mode=='gng_blocked_nav2_ok' and c.get('planner')!='nav2':emit(ev='rejected',id=c['id'],reason='no_path');continue
        if goals_seen[0]==1 and mode=='gng_fail_nav2_ok' and c.get('planner')!='nav2':  # graf DBL-GNG terputus sampai perjalanan cadangan
            emit(ev='rejected',id=c['id'],reason='no_path');continue
        if goals_seen[0]>=1 and mode in ('fail_once_blocked','fail_once_never_open'):  # setelah gagal: jalan tertutup orang
            checks_after_fail[0]+=1
            if mode=='fail_once_never_open' or checks_after_fail[0]<=2:emit(ev='rejected',id=c['id'],reason='no_path');continue
        emit(ev='checked',id=c['id'],x=c['x'],y=c['y'],moved=0.0)
    elif c['cmd']=='cancel':
        if mode=='ignore_cancel':continue
        active[c['id']]='cancel';emit(ev='result',id=c['id'],status='canceled')
    elif c['cmd']=='clear_costmaps':
        cleared[0]=True
        open(os.environ['FAKE_LOG'],'a').write('clear_costmaps\n')
    elif c['cmd']=='cancel_all':
        open(os.environ['FAKE_LOG'],'a').write('cancel_all\n')
