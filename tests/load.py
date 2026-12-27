"""One isolated process per synthetic workload. Run from repository root."""
import sys,os,time,resource,json,hashlib,statistics,tempfile,copy,importlib
from pathlib import Path
sys.path.insert(0,os.getcwd())
tmp=tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name,QT_QPA_PLATFORM='offscreen')
from laicp.session import Session
from laicp.history import History
from laicp.file_io import write_file
n,c=map(int,sys.argv[1:3])
def record(stage,ms,**kw):
 print(json.dumps(dict(n=n,c=c,experimental=False,stage=stage,ms=round(ms,2),peakMiB=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,1),**kw)),flush=True)
def measure(stage,f):
 start=time.perf_counter();v=f();record(stage,1000*(time.perf_counter()-start));return v
def make():
 a=Session.demo().analysis
 items=[];traces=[]
 for i in range(n):
  name=f'S-{i:05}'
  items.append(dict(a.items[1],name=name,trace=i,bg=[0,9],signal=[12,43],auto=False))
  traces.append(dict(name=name,source=name+'.csv',time=list(range(48)),channels={k:[(10 if j<12 else 1000+h*100+i%37)+(i*7+j*3+h)%17 for j in range(48)] for h,k in enumerate(list(a.trace(1)['channels'])[:c])}))
 return Session(History(dict(demo=False,traces=traces),dict(a.settings,items=items,cal=dict(standard=None,internal='',ppm={}))))
s=measure('create',make)
f=Path(tmp.name)/'series.acf'
measure('save',lambda:s.save_project(f,write_file))
del s
import gc
gc.collect()
s=Session()
measure('load',lambda:s.load_path(f))
import cProfile
prof = cProfile.Profile() if 'profile' in sys.argv else None
if 'gui' in sys.argv:
 from laicp import qt_plugin as q
 ep=q.entry_point(q.bundled_pin());qt=ep.application()
 W=importlib.import_module(ep.__package__.rsplit('.',1)[0]+'.ui.window').Workbench
 w=W();w.show();qt.processEvents()
 def show():
  w.session=w.contract.use_project(s);w.shell=w.contract.shell;w.changed_series(f);qt.processEvents();w.plot.repaint()
 measure('display',show)
 if prof: prof.enable()
 times=[]
 for i in [1,n//2,n-1,2,1,n//2,n-1,2]:
  t=time.perf_counter();w.index=i;w.refresh();qt.processEvents();w.plot.repaint();times.append(1000*(time.perf_counter()-t))
 record('refresh',statistics.median(times),worst=round(max(times),2))
else:
 def run(stage):
  t=time.perf_counter();data=s.analysis.batch('series_results',0,None,0)[0];g=s.analysis.graph
  record(stage,1000*(time.perf_counter()-t),executed=len(g.executed),digest=hashlib.sha256(data).hexdigest())
 run('cold')
 if prof: prof.enable()
 run('warm')
 if prof: prof.disable()
 settings=copy.deepcopy(s.analysis.settings);settings['items'][1]['signal'][1]-=1
 measure('edit',lambda:s.edit(settings));run('recalc')

if prof:
 prof.disable()
 prof.dump_stats(sys.argv[-1])
