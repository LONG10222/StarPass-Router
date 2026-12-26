"""Real module contracts with local fixtures only."""
from pathlib import Path
import ipaddress,sys,tempfile,unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'gateway'),str(ROOT/'integrations/xianniu-router/src')]
import diagnostics,entry,wifi_access,node_route


class Admission(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pin=Path(tmp.name)/'pin'
        p=patch.object(wifi_access,'PIN',self.pin)
        p.start();self.addCleanup(p.stop)
        self.net=ipaddress.ip_network('192.168.60.0/24')
        self.base=(ipaddress.ip_network('192.168.50.0/24'),)
        self.config={'mode':'ap','network':['wifi'],'encryption':'psk2'}
        self.radios={'r':{'interfaces':[{'config':self.config}],'up':True}}
        self.iface={'interface':'wifi','proto':'static','up':True,'ipv4-address':[{'address':'192.168.60.1','mask':24}]}
        self.interfaces={'interface':[self.iface]}
    def test_pin_and_revoke(self):
        with patch('wifi_access.inspect',return_value=(self.interfaces,self.net)):
            self.assertEqual(entry.admission(self.base)[0],self.base)
            self.assertTrue(wifi_access.toggle(True)['ok'])
            self.assertEqual(self.pin.stat().st_mode&0o777,0o600)
            allowed,view=entry.admission(self.base)
            self.assertEqual(allowed,self.base+(self.net,))
            self.assertEqual(view['paths']['wifi'],'allowed')
            wifi_access.toggle(False)
            self.assertEqual(entry.admission(self.base)[0],self.base)
    def test_different_or_missing_prefix_never_admitted(self):
        with patch('wifi_access.inspect',return_value=(self.interfaces,self.net)):
            wifi_access.toggle(True)
        for value in (None,ipaddress.ip_network('192.168.70.0/24')):
            with patch('wifi_access.inspect',return_value=(self.interfaces,value)):
                self.assertEqual(entry.admission(self.base)[0],self.base)
        with patch('wifi_access.read_bus',side_effect=OSError):
            self.assertEqual(entry.admission(self.base)[0],self.base)
            self.assertFalse(wifi_access.toggle(True)['ok'])
    def test_only_static_protected_ap(self):
        self.assertEqual(wifi_access.candidate(self.interfaces,self.radios),self.net)
        for key,value in [('mode','sta'),('network',['wan']),('network',['wifi','lan']),('encryption','none')]:
            with patch.dict(self.config,{key:value}):
                self.assertIsNone(wifi_access.candidate(self.interfaces,self.radios))
        for change in [{'up':False},{'proto':'dhcp'},{'route':[{'mask':0}]},
                       {'ipv4-address':[{'address':'8.8.8.8','mask':24}]},
                       {'ipv4-address':[{'address':'192.168.60.1','mask':16}]}]:
            with patch.dict(self.iface,change):
                self.assertIsNone(wifi_access.candidate(self.interfaces,self.radios))
        self.interfaces['interface'].append(dict(self.iface,interface='wan'))
        self.assertIsNone(wifi_access.candidate(self.interfaces,self.radios))


class Diagnose(unittest.TestCase):
    def run_check(self,enabled,proxy):
        with tempfile.TemporaryDirectory() as d, patch('diagnostics.ROOT',Path(d)), \
             patch('diagnostics.option',return_value='192.168.50.2'),patch('diagnostics.service_running',return_value=True), \
             patch('diagnostics.vpn_health.configured',return_value=enabled),patch('diagnostics.vpn_health.proxy_address',return_value=proxy), \
             patch('diagnostics.route_test',return_value='ok'),patch('diagnostics.dns_test',return_value='ok'), \
             patch('diagnostics.listener',return_value='ok'),patch('diagnostics.sony',return_value='ok') as sony, \
             patch('diagnostics.vpn_health.probe',return_value='ok') as probe:
            reply=diagnostics.run()
            self.assertTrue(reply['ok'])
            return reply['checks'],sony,probe
    def test_direct_does_not_start_proxy_or_check_google(self):
        data,sony,probe=self.run_check(False,None)
        self.assertEqual(data['core'],'off')
        self.assertEqual(data['youtube'],'skipped')
        sony.assert_called_once_with(None);probe.assert_not_called()
    def test_offline_proxy_does_not_send_direct_site_checks(self):
        data,sony,probe=self.run_check(True,None)
        self.assertEqual(data['sony'],'skipped')
        sony.assert_not_called();probe.assert_not_called()
    def test_ready_proxy_checks_fixed_sites(self):
        proxy='http://192.168.50.2:10081'
        data,sony,probe=self.run_check(True,proxy)
        self.assertEqual(data['google'],'ok')
        sony.assert_called_once_with(proxy);self.assertEqual(probe.call_count,2)
    def test_recovery_prefers_recent_reliable_candidates(self):
        tracker=node_route.Tracker()
        tracker.rank=lambda name: name
        tracker.record('A',False);tracker.record('B',True)
        self.assertLess(tracker.recovery_rank('B'),tracker.recovery_rank('A'))
        tracker.last_good=('A',node_route.time.monotonic())
        self.assertLess(tracker.recovery_rank('A'),tracker.recovery_rank('B'))
        tracker.last_good=('A',node_route.time.monotonic()-1900)
        self.assertLess(tracker.recovery_rank('B'),tracker.recovery_rank('A'))

if __name__=='__main__':unittest.main()
