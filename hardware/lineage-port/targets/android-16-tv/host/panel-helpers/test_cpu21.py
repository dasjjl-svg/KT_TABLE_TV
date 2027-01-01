"""Run only a synthetic board tree. Never contact an Android device."""
from pathlib import Path
import subprocess
import tempfile
import unittest

HERE=Path(__file__).resolve().parent
KERNEL='6.12.96-4k #51x1-ir4-lk3-cpu17ro SMP PREEMPT Wed Dec 30 19:08:00 KST 2026'
CPU23='6.12.96-4k #51x1-ir4-lk3-cpu23ro SMP PREEMPT Wed Dec 30 23:00:00 KST 2026'
CPU25='6.12.96-4k #51x1-ir4-lk3-cpu25ro SMP PREEMPT Thu Dec 31 00:08:00 KST 2026'
CPU26='6.12.96-4k #51x1-ir4-lk3-cpu26ro SMP PREEMPT Thu Dec 31 00:58:00 KST 2026'
P='sys/devices/system/cpu/cpufreq/policy0/'
RATE='sys/devices/system/cpu/cpufreq/schedutil/rate_limit_us'
MIN=P+'scaling_min_freq'
REG='sys/devices/platform/soc@f0000000/f8a23000.tsensor/ct1105-cpu-pwm-c01/regulator/regulator.2/'
Z='sys/class/thermal/thermal_zone0/'
D='sys/devices/platform/cpufreq-ct1105/'
OBS=D+'dvfs_observation'
STAB=D+'dvfs_adc_stability'
WIN=D+'dvfs_adc_window'
WINDOW='abi=cpu26ro writable=0 attempts=0 confirmed=0 rejected=0 shifted=0 settled=0 post=0 post_ok=0 last_seq=0 stage=none from_khz=0 to_khz=0 words=0 lanes=0 max_delta=0 first_mc=0 second_mc=0 bc_words=0 bc_lanes=0 bc_other=0 max_bc=0 max_ac=0 fresh_mc=0 extended=0 elapsed_ns=0 result=0'
STABLE='abi=cpu25ro writable=0 attempts=1 confirmed=1 rejected=0 last_seq=54 stage=prepare from_khz=600000 to_khz=1596000 words=2 lanes=8 max_delta=1 first_mc=62152 second_mc=62152 elapsed_ns=8400 result=1'
TEMP=D+'dvfs_thermal_events'
DIAG=D+'dvfs_sensor_diagnostics'
ZD='sys/devices/platform/soc@f0000000/f8a23000.tsensor/tsensor_diagnostics'
COM='abi=cpu23ro writable=0 source={} attempts=20 errors=1 last_error=3 reason=adc_changed channel=1 sensor_errno=-11 changed=1 last_change=3 words=2 lanes=4 other=0 max_delta=1 near_hot=0 hot=0 '
ROWS={DIAG:COM.format('cpufreq')+'pending_errors=0 resolved_errors=1 recovered_episodes=1',
      ZD:COM.format('zone')+'calls=19 arm_errors=0 retries=1 recovered=1 failed=0 last_errno=0'}
CPU='abi=cpu11ro writable=0 done=594 up=297 down=297 deferred=0 blocked=0 unavailable=0 phase=4 error=0 from_khz=400000 to_khz=1596000 nominal_uv=1150000 target_uv=1150000 readback_uv=1150000 temp_mc=61000 temp_valid=1 checked_khz=1596000 seen=63'
THERMAL='abi=cpu13ro writable=0 reads=2000 failures=0 deferred=0 before=0 after=0 hot_latched=0 needs_recheck=0 rechecks=0 recovered=0'
DEFAULT={MIN:'400000',RATE:'5000',P+'scaling_max_freq':'1596000',P+'scaling_governor':'schedutil',
         P+'scaling_driver':'hi3798cv200',P+'related_cpus':'0 1 2 3',P+'affected_cpus':'0 1 2 3',
         P+'scaling_available_frequencies':'400000 600000 800000 1200000 1350000 1596000 ',
         Z+'type':'soc-thermal',Z+'mode':'enabled',Z+'temp':'62000',Z+'trip_point_3_temp':'88000',
         OBS:CPU,TEMP:THERMAL,REG+'name':'ct1105-cpu-pwm',REG+'microvolts':'1150000',
         'proc/sys/kernel/random/boot_id':'testboot','dev/.ct1105_voice_boot_done':'',
         'ro.product.device':'ct1105_sb_android16','proc/device-tree/model':'Kaonmedia CT1105-SB (Hi3798CV200)','sys.boot_completed':'1','kernel':KERNEL}

class CPU21(unittest.TestCase):
    def put(self,path,val):
        f=self.root/path
        f.parent.mkdir(exist_ok=True,parents=True)
        f.write_text(val+'\n')
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        for k,v in DEFAULT.items():self.put(k,v)
        src=(HERE/'ct1105_cpu21.sh').read_text()
        self.assertEqual({s.split('> ')[1] for s in src.splitlines() if "printf '" in s and '> ' in s},
                         {'"$interval"','"$minimum"','"$interval" || rc=82','"$minimum" || rc=81'})
        src=src.replace('PATH=/system/bin:/system/xbin:/vendor/bin','PATH="/bin:/usr/bin"')
        src=src.replace('/sys/devices/','./sys/devices/').replace('/sys/class/','./sys/class/')
        src=src.replace('/proc/device-tree/','./proc/device-tree/')
        src=src.replace('/proc/sys/','./proc/sys/').replace('/dev/.ct','./dev/.ct')
        self.assertIn(' < ./proc/sys/kernel/random/boot_id',src)
        self.assertIn('policy=./sys/devices/',src)
        self.assertIn('interval=./sys/devices/',src)
        self.assertIn('minimum=$policy/scaling_min_freq',src)
        self.src="""id() { echo 0; }
getprop() { cat "$1"; }
uname() { cat kernel; }
log() { echo "$*"; }
"""+src
    def invoke(self,*args,ok=False,src=None):
        r=subprocess.run(['sh','-c',src or self.src,'policy',*args],cwd=self.root,capture_output=True,text=True,timeout=4)
        self.assertEqual(r.returncode==0,ok,(r.stdout,r.stderr))
        return r.stdout
    def values(self):
        return tuple((self.root/k).read_text().strip() for k in [MIN,RATE])
    def test_success_and_restart(self):
        self.invoke('--check',ok=True)
        self.assertEqual(self.values(),('400000','5000'))
        self.assertIn('applied boot=testboot',self.invoke(ok=True))
        self.assertEqual(self.values(),('600000','10000'))
        times=[(self.root/k).stat().st_mtime_ns for k in DEFAULT]
        self.assertIn('unchanged',self.invoke(ok=True))
        self.assertEqual(times,[(self.root/k).stat().st_mtime_ns for k in DEFAULT])
    def test_cpu23_boot_and_idempotence(self):
        self.put('kernel',CPU23)
        for k,v in ROWS.items(): self.put(k,v)
        self.test_success_and_restart()
    def test_cpu25_boot_and_idempotence(self):
        self.put('kernel',CPU25)
        for k,v in ROWS.items(): self.put(k,v)
        self.put(STAB,STABLE)
        self.test_success_and_restart()
    def test_cpu25_recovered_inspection(self):
        self.put('kernel',CPU25)
        for k,v in ROWS.items():self.put(k,v)
        self.put(STAB,STABLE.replace('rejected=0','rejected=1').replace('attempts=1','attempts=2'))
        self.invoke('--check')
        self.invoke()
        self.assertEqual(self.values(),('400000','5000'))
        self.put(MIN,'600000')
        self.put(RATE,'10000')
        self.invoke('--check',ok=True)
        self.invoke()
        self.put(DIAG,ROWS[DIAG].replace('pending_errors=0','pending_errors=1'))
        self.invoke('--check')
    def test_cpu26_boot_and_idempotence(self):
        self.put('kernel',CPU26)
        for k,v in ROWS.items(): self.put(k,v)
        self.put(STAB,STABLE)
        self.put(WIN,WINDOW)
        self.test_success_and_restart()
    def test_lp6_locked_first_boot(self):
        banner = '6.12.96-4k #51x1-lp6-cpu26ro SMP PREEMPT Thu Dec 31 02:30:00 KST 2026'
        self.assertLessEqual(len(banner.split(' ', 1)[1]), 64)
        for k, v in ROWS.items():
            self.put(k, v)
        self.put(STAB, STABLE)
        self.put('kernel', banner)
        self.put(WIN, WINDOW.replace('writable=0', 'writable=1'))
        self.invoke()
        self.assertEqual(self.values(), ('400000','5000'))
        self.put(WIN, WINDOW)
        self.test_success_and_restart()

    def test_lw_shared_product(self):
        (self.root/'proc/device-tree/model').write_bytes(b'Kaonmedia CT1105-LW (Hi3798CV200)\0')
        self.test_cpu26_boot_and_idempotence()

    def test_legacy_shared_product(self):
        (self.root/'proc/device-tree/model').write_bytes(b'Kaonmedia CT1105 (Hi3798CV200)\0')
        self.test_lp6_locked_first_boot()

    def test_model_guard(self):
        self.put('kernel',CPU26)
        for k,v in ROWS.items(): self.put(k,v)
        self.put(STAB,STABLE)
        self.put(WIN,WINDOW)
        for bad in ('CT1105','Kaonmedia CT1105 (Hi3798MV200)','Kaonmedia CT1105-LW2 (Hi3798CV200)','Kaonmedia CT1105-SB (Hi3798MV200)'):
            self.put('proc/device-tree/model',bad)
            self.invoke()
            self.assertEqual(self.values(),('400000','5000'))
        self.put('proc/device-tree/model','Kaonmedia CT1105-LW (Hi3798CV200)')
        self.put('ro.product.device','other')
        self.invoke()
        self.assertEqual(self.values(),('400000','5000'))

    def test_cpu26_guard(self):
        self.put('kernel',CPU26)
        for k,v in ROWS.items(): self.put(k,v)
        self.put(STAB,STABLE)
        self.invoke()
        for a,b in [('writable=0','writable=1'),('rejected=0','rejected=1'),('result=0','result=2'),('cpu26ro','cpu25ro')]:
            self.put(WIN,WINDOW.replace(a,b))
            self.invoke()
        self.put(WIN,WINDOW)
        self.put(STAB,STABLE.replace('writable=0','writable=1'))
        self.invoke()
        self.put(STAB,STABLE)
        self.put('kernel',CPU26.replace('00:58:00','00:58:01'))
        self.invoke()
        self.assertEqual(self.values(),('400000','5000'))
    def test_cpu25_guard(self):
        self.put('kernel',CPU25)
        for k,v in ROWS.items(): self.put(k,v)
        self.invoke()
        for a,b in [('writable=0','writable=1'),('rejected=0','rejected=1'),('result=1','result=2'),('cpu25ro','cpu23ro')]:
            self.put(STAB,STABLE.replace(a,b))
            self.invoke()
        self.put(STAB,STABLE)
        for k in ROWS:
            self.put(k,ROWS[k].replace('writable=0','writable=1'))
            self.invoke()
            self.put(k,ROWS[k])
        self.put('kernel',CPU25.replace('00:08:00','00:08:01'))
        self.invoke()
        self.assertEqual(self.values(),('400000','5000'))
    def test_cpu23_guard(self):
        self.put('kernel',CPU23)
        self.invoke()
        self.put(DIAG,ROWS[DIAG])
        self.invoke()
        self.put(ZD,ROWS[ZD])
        for k,field in [(DIAG,'pending_errors=0'),(ZD,'arm_errors=0'),(ZD,'failed=0'),(ZD,'last_errno=0')]:
            self.put(k,ROWS[k].replace(field,field[:-1]+'1'))
            self.invoke()
            self.put(k,ROWS[k])
        for k in ROWS:
            for a,b in [('writable=0','writable=1'),('cpu23ro','cpu17ro'),('source=','source=x'),('attempts=20','attempts=0')]:
                self.put(k,ROWS[k].replace(a,b))
                self.invoke()
            self.put(k,ROWS[k])
        self.put('kernel',CPU23.replace('23:00:00','23:00:01'))
        self.invoke()
        self.assertEqual(self.values(),('400000','5000'))
    def test_cpu23_partial_failure(self):
        self.put('kernel',CPU23)
        for k,v in ROWS.items(): self.put(k,v)
        for value in ('10000','600000'):
            line=next(x for x in self.src.splitlines() if x.startswith("printf '"+value))
            self.invoke(src=self.src.replace(line,line+'\necho invalid > "$obs/dvfs_sensor_diagnostics"'))
            self.assertEqual(self.values(),('400000','5000'))
            self.put(DIAG,ROWS[DIAG])
    def test_panel_continues_when_profile_is_held(self):
        entry=(HERE/'start.sh').read_text()
        hook=entry[entry.index('cpu21='):entry.index('home_uid=')]
        self.assertEqual(hook.count('/system/bin/sh "$cpu21"'),1)
        stub="""set -eu
dir=.
stat() { echo 0:0:755; }
log() { echo "$*"; }
"""
        script=stub+hook.replace('/system/bin/sh','/bin/sh')+'echo panel-ready\n'
        self.assertEqual(self.invoke(src=script,ok=True),'panel-ready\n')
        self.put('ct1105_cpu21.sh','exit 71')
        self.assertEqual(self.invoke(src=script,ok=True),'-t CT1105CPU21 profile skipped rc=71\npanel-ready\n')
        file=self.root/'ct1105_cpu21.sh'
        file.rename(self.root/'other')
        file.symlink_to('other')
        self.assertEqual(self.invoke(src=script,ok=True),'panel-ready\n')
    def test_not_ready(self):
        for key in ('dev/.ct1105_voice_boot_done',RATE,TEMP,REG+'microvolts'):
            with self.subTest(missing=key):
                (self.root/key).unlink()
                self.invoke()
                self.assertFalse((self.root/key).exists())
                self.put(key,DEFAULT[key])
                self.assertEqual(self.values(),('400000','5000'))
    def test_guard(self):
        faults=[('kernel',KERNEL.replace('17ro','13ro')),('proc/device-tree/model','Kaonmedia CT1105-BW (Hi3798CV200)'),('sys.boot_completed','0'),
                (Z+'temp','78000'),(Z+'mode','disabled'),(REG+'microvolts','1000000'),
                (REG+'name','gpu'),(P+'scaling_governor','performance'),(P+'scaling_max_freq','1350000'),
                (TEMP,THERMAL.replace('needs_recheck=0','needs_recheck=1')),(TEMP,THERMAL.replace('writable=0','writable=1'))]
        for field,new in [('writable=0','writable=1'),('temp_valid=1','temp_valid=0'),('blocked=0','blocked=1'),
                          ('phase=4','phase=3'),('error=0','error=-11'),('readback_uv=1150000','readback_uv=0'),
                          ('target_uv=1150000','target_uv=1000000'),('temp_mc=61000','temp_mc=90000')]:
            faults.append((OBS,CPU.replace(field,new)))
        for k,v in faults:
            with self.subTest(field=k,value=v):
                self.put(k,v)
                self.invoke()
                self.assertEqual(self.values(),('400000','5000'))
                self.put(k,DEFAULT[k])
        self.put(RATE,'7500')
        self.invoke()
        self.assertEqual(self.values(),('400000','7500'))
    def test_partial_failure(self):
        for item in ['10000','600000']:
            k=next(x for x in self.src.splitlines() if x.startswith("printf '"+item))
            for action in ['exit 91','echo 90000 > "$zone/temp"','kill -TERM "$$"']:
                with self.subTest(step=item,fault=action):
                    self.put(Z+'temp','61000')
                    self.invoke(src=self.src.replace(k,k+'\n'+action))
                    self.assertEqual(self.values(),('400000','5000'))
        self.put(Z+'temp','61000')
        self.invoke(src=self.src.replace(k,k+'\necho 7500 > "$interval"'))
        self.assertEqual(self.values(),('400000','7500'))

if __name__=='__main__':unittest.main(verbosity=2)
