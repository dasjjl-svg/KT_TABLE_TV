import copy
import unittest

import resource_probe


class ProbeTests(unittest.TestCase):
    def sample(self):
        return {'container_id':'id','monotonic_seconds':10,'clock_ticks_per_second':100,
                'memory_current':500,'swap_current':100,
                'memory_pressure':'some avg10=0 total=0\nfull avg10=0 total=10',
                'io_pressure':'some avg10=0 total=0\nfull avg10=0 total=20',
                'graph_processes':[{'pid':12,'elf_machine':183,'cpu_ticks':100,'major_faults':5,
                                    'read_bytes':1024,'rss_bytes':50,'swap_bytes':10,'environment':{}}]}

    def test_rates_and_deltas(self):
        a=self.sample();b=copy.deepcopy(a);b['monotonic_seconds']=12
        b['graph_processes'][0].update(cpu_ticks=500,major_faults=8,read_bytes=2048)
        b['memory_pressure']='full avg10=0 total=1000010'
        r=resource_probe.compare(a,b)
        self.assertEqual(r['cpu_cores_used'],2)
        self.assertEqual(r['major_faults'],3)
        self.assertEqual(r['actual_read_bytes'],1024)
        self.assertEqual(r['memory_full_stall_fraction'],0.5)

    def test_changed_graph_not_compared(self):
        a=self.sample();b=copy.deepcopy(a);b['monotonic_seconds']=11
        b['graph_processes'][0]['pid']=13
        self.assertFalse(resource_probe.compare(a,b)['graph_comparable'])

    def test_no_graph_not_compared(self):
        a=self.sample();b=copy.deepcopy(a);b['monotonic_seconds']=11;b['graph_processes']=[]
        self.assertFalse(resource_probe.compare(a,b)['graph_comparable'])

    def test_changed_container_rejected(self):
        a=self.sample();b=copy.deepcopy(a);b['monotonic_seconds']=11;b['container_id']='other'
        with self.assertRaises(ValueError): resource_probe.compare(a,b)

    def test_invalid_interval_rejected(self):
        with self.assertRaises(ValueError): resource_probe.compare(self.sample(),self.sample())


if __name__ == '__main__':
    unittest.main()
