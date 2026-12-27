"""Measure warm series with stable row identities and a single changed interval."""
import copy, hashlib, os, sys, tempfile, time, statistics
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
tmp = tempfile.TemporaryDirectory()
os.environ["ABLATE_SCI_ROOT"]=tmp.name
from laicp.session import Session
s=Session.demo()
def run():
    return s.analysis.batch("series_results",0,None,0)[0]
initial=run()
times=[]
for _ in range(12):
    start=time.perf_counter()
    assert run()==initial
    times.append(time.perf_counter()-start)
print("warm ms",1000*statistics.median(times))
times=[]
for step in range(1,9):
    settings=copy.deepcopy(s.analysis.settings)
    settings["items"][1]["signal"][1]-=1
    s.edit(settings)
    start=time.perf_counter()
    result=run()
    times.append(time.perf_counter()-start)
    assert s.analysis.graph.executed==(1,)
    print(hashlib.sha256(result).hexdigest())
print("edit ms",1000*statistics.median(times))
