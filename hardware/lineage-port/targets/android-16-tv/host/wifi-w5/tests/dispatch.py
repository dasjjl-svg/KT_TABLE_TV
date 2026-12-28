"""Follow the real branches of three methods from the merged, re-read DEX.
Only these opcodes are implemented. Android services and the Java policy are
mocked here; W5Test runs the policy separately. This is not an ART emulator.
"""
from pathlib import Path
import re,sys
p=Path(sys.argv[1])/'com/android/server/wifi'
def method(file, name):
    s=(p/('WifiConnectivityManager'+file+'.smali')).read_text()
    body=re.search(r'^\.method [^\n]+ '+re.escape(name)+r'\(.*?\n\.end method',s,re.M|re.S)[0]
    return [x.strip() for x in body.splitlines() if x.strip() and not x.strip().startswith(('.','#'))]
dis=method('','ct1105Disconnected')
res=method('$AllSingleScanListener','lambda$onResults$0')
fail=method('$SingleScanListener','onFailure')
for dispatcher in (dis,res,fail):
    assert not any('->connectToNetwork(' in s for s in dispatcher)
class Model:
    def __init__(self):
        self.f=dict(mInitialScanState=2,mRunning=1,mScreenOn=1,mWifiEnabled=1,mAutoJoinEnabled=1,
            mAutoJoinEnabledExternal=1,mTrustedConnectionAllowed=1,mWaitForFullBandScanResults=0,
            mSpecificNetworkRequestInProgress=0,mP2pGroupStarted=0,mPnoScanStarted=0,
            mDelayedCarrierPartialScanScheduled=0,mFailedInitialPartialScan=0,
            mConfigManager=4,mWifiBlocklistMonitor=5,mWifiPermissionsUtil=6,mContext=7,
            mInitialPartialScanChannelCount=1,mWifiMetrics=8,mWifiGlobals=9,mSingleScanRestartCount=0,
            **{'this$0':100,'mIsFullBandScan':0})
        self.answer=dict(waiting=1,begin=1,getPrimaryClientModeManager=101,getBoolean=1,
                         hasMultiInternetConnection=0,getResources=8,isConnectedMacRandomizationEnabled=1,getInstance=10,getDppManager=11,isSessionInProgress=0,failed=1,finish=1)
        self.trace=[]
    def call(self,n,a):
        n=n.replace('-$$Nest$','')
        if n.startswith('fget'):return self.f[n[4:]]
        if n.startswith('fput'):self.f[n[4:]]=a[1];return
        if n in ('msetInitialScanState','setInitialScanState'):
            self.f['mInitialScanState']=a[1];return
        if n in ('mstartConnectivityScan','startConnectivityScan'):
            assert a==[100,1]
            self.trace.append(self.f['mInitialScanState'])
            return
        if n=='mscheduleDelayedSingleScan':self.trace.append(('delayed',a[1]));return
        if n=='begin':assert a==[100,101,4,5,6]
        if n=='getBoolean':assert a[1]==0x7f020027
        if n in self.answer:return self.answer[n]
        if n in ('<init>','append','toString','mlocalLog','localLog','i','reportInitialPartialScan','cancelPending'):return 0
        raise ValueError(n)
    def execute(self,code,*params):
        pc=0
        r={f'p{i}':v for i,v in enumerate(params)}
        for _ in range(220):
            s=code[pc];pc+=1
            if s.startswith(':'):continue
            op,*fields=s.split(' ',1)
            a=fields[0].split(', ') if fields else []
            if op=='return-void':return
            if op.startswith('invoke-'):
                regs=s.split('{')[1].split('}')[0]
                out=self.call(s.split('->')[1].split('(')[0],[r[z] for z in regs.split(', ')] if regs else [])
            elif op.startswith('move-result'):r[a[0]]=out
            elif op.startswith('iget'):r[a[0]]=self.f[a[2].split('->')[1].split(':')[0]]
            elif op in ('const-string','new-instance'):r[a[0]]=99
            elif op.startswith('const'):r[a[0]]=int(a[1],0)
            elif op=='add-int/lit8':r[a[0]]=r[a[1]]+int(a[2],0)
            elif op=='or-int/2addr':r[a[0]]|=r[a[1]]
            elif op.startswith('if-'):
                x=r[a[0]];y=r[a[1]] if len(a)>2 else 0
                if {'if-eqz':x==0,'if-nez':x!=0,'if-ne':x!=y,'if-ge':x>=y}[op]:pc=code.index(a[-1])
            elif op=='goto':pc=code.index(a[0])
            else:raise ValueError(s)
        raise AssertionError("unexpected loop")
m=Model();m.execute(dis,100,101);assert m.trace==[0]
m=Model();m.answer['finish']=0;m.execute(dis,100,101)
assert m.trace==[0] and m.f['mInitialScanState']==2
for f in list(Model().f)[1:13]:
    m=Model();m.f[f]^=1;m.execute(dis,100,101);assert m.trace==[2],f
for f in ['waiting','begin','getPrimaryClientModeManager','getBoolean','hasMultiInternetConnection','isSessionInProgress']:
    m=Model();m.answer[f]^=1;m.execute(dis,100,101);assert m.trace==[2],f
for i in [0,1]:
    m=Model();m.f['mInitialScanState']=i;m.execute(dis,100,101);assert m.trace==[i]
print('PASS 22 dispatch branches, including disabled policies, ordinary scans and scheduler deferral')
for attempted in [0,1]:
    m=Model();m.f['mInitialScanState']=1;m.execute(res,50,attempted,0)
    assert m.f['mInitialScanState']==2 and m.trace==([2] if not attempted else [])
    m.execute(res,50,0,0);assert m.trace==([2] if not attempted else [])
print('PASS partial hit -> no extra scan; miss -> one full request; second miss -> no loop')
for special in [0,1]:
    for first in [0,1]:
        for screen in [0,1]:
            for retries in range(7):
                m=Model();m.answer['failed']=special
                m.f.update(mInitialScanState=1,mIsFullBandScan=first,mScreenOn=screen,mSingleScanRestartCount=retries)
                m.execute(fail,50,-7,0)
                assert m.f['mInitialScanState']==1+special
                assert m.trace==([('delayed',special|first)] if screen and retries<5 else [])
print('PASS 56 error branches: W5-only promotion, ordinary flags, screen gate and retry cap')
