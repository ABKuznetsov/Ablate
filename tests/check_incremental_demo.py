import os,sys,tempfile,copy
sys.path.insert(0,os.getcwd())
os.environ['ABLATE_SCI_ROOT']=tempfile.mkdtemp()
from laicp.session import Session
from laicp import CORE_VERSION
s=Session.demo()
def calc(s):
 return s.analysis.batch("series_results",0,None,0)[0]
before=calc(s)
assert before==calc(s)
g=s.analysis.graph
print(CORE_VERSION,g.executed,g.reused)
settings=copy.deepcopy(s.analysis.settings)
i=next(i for i,row in enumerate(s.analysis.items) if i not in s.analysis.references and row.get('signal'))
settings['items'][i]['signal'][1]-=1
s.edit(settings)
after=calc(s)
print(i,g.executed,g.reused)
cold=Session.demo();cold.edit(settings)
assert after==calc(cold) and before!=after
assert g.executed==(i,)
from laicp.display.series import curve
x=list(range(10000))
y=[1.0]*len(x)
y[4123],y[4321],y[9000]=300,None,-42
for log in (True,False):
    preview=curve(x,y,0,len(x),100,log)
    assert None in preview and any(p and p[0]==4123 for p in preview)
    assert ((9000,-42) in preview)==(not log)
    assert len(preview)<len(x)
