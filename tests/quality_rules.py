"""No host networking or permanent files."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'gateway'), str(ROOT/'integrations/xianniu-router/src')]
import quality
import device_rules as rules
import entry

MAC = '020000001111'
IP = '192.168.50.31'


class Local(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for mod, name in [(rules,'FILE'), (rules,'ARP'), (quality,'LOG')]:
            change = patch.object(mod, name, Path(folder.name)/name)
            change.start()
            self.addCleanup(change.stop)
        self.neighbor(IP)

    def neighbor(self, ip, mac='02:00:00:00:11:11'):
        rules.ARP.write_text('header\n'+ip+' 0x1 0x2 '+mac+' * br-lan\n')

    def test_history_dedup_and_duration(self):
        with patch('quality.time.time', side_effect=[10,12,14,27]):
            quality.record('down', {'google':'timeout','youtube':'ok'})
            quality.record('down', {'google':'timeout','youtube':'ok'})
            quality.record('recovery')
            quality.record('online')
        events = quality.read()['events']
        self.assertEqual([e['event'] for e in events], ['online','recovery','down'])
        self.assertEqual(events[0]['seconds'], 17)

    def test_off_is_not_a_recovery(self):
        for event in ['down','checking','off','online']:
            quality.record(event)
        self.assertNotIn('seconds', quality.read()['events'][0])

    def test_bounded_sanitized_and_private(self):
        quality.LOG.write_text('{invalid')
        for i in range(105):
            quality.record('diagnosis', {'dns':'failed','url':'secret','google':'secret'})
        self.assertEqual(len(quality.read()['events']),100)
        self.assertEqual(quality.read()['events'][0]['checks'],{'dns':'failed'})
        self.assertEqual(quality.LOG.stat().st_mode & 0o777,0o600)
        self.assertNotIn('secret',quality.LOG.read_text())

    def test_new_ip_and_reassignment(self):
        self.assertTrue(rules.save(MAC, 'direct')['ok'])
        self.assertEqual(rules.FILE.stat().st_mode & 0o777,0o600)
        self.assertFalse(rules.permits(IP, 'game'))
        self.neighbor('192.168.50.40')
        self.assertFalse(rules.permits('192.168.50.40','socks'))
        self.neighbor(IP,'02:00:00:00:11:22')
        self.assertTrue(rules.permits(IP, 'game'))
        self.assertNotIn('address',rules.view([], {})[0])
        self.assertTrue(rules.save(MAC, 'follow')['ok'])
        self.assertEqual(rules.load(),{})

    def test_unseen_or_bad_mac(self):
        self.assertFalse(rules.save('020000003333','game')['ok'])
        for mac in ('010000001111','ffffffffffff','bad','000000000000',''):
            with self.assertRaises(ValueError):
                rules.save(mac, 'direct')
        with self.assertRaises(ValueError):
            rules.save(MAC, 'invalid')

    def test_rule_only_limits_active_route(self):
        for mode in rules.MODES:
            rules.save(MAC,mode)
            for route in rules.MODES:
                self.assertEqual(rules.permits(IP,route),route in ('direct',mode))
            self.assertTrue(rules.permits('127.0.0.1','starpass'))

    async def test_never_grants_game_or_paid_access(self):
        class State:
            def refresh(self):pass
        state=State()
        core=entry.SwitchingCore(state)
        core.set_client(IP)
        for route in ('game','socks','starpass'):
            rules.save(MAC,route)
            state.snapshot=(route,('127.0.0.1',12345),'','192.168.50.40')
            with patch('entry.option',return_value='192.168.50.40'):
                await core.acquire_for_request('example.com',443)
                self.assertEqual(core.selected.get()[0], 'starpass' if route=='starpass' else 'direct')
            rules.save(MAC,'direct')
            with patch('entry.option',return_value=IP):
                await core.acquire_for_request('example.com',443)
                self.assertEqual(core.selected.get()[0],'direct')

    def test_offline_named_device_without_ip(self):
        rules.ARP.unlink()
        names={MAC:'Console'}
        self.assertTrue(rules.save(MAC,'socks',names)['ok'])
        self.assertEqual(rules.view([],names),[{'mac':MAC,'mode':'socks','note':'Console'}])
        self.assertTrue(rules.permits(IP,'starpass'))
        self.neighbor(IP)
        self.assertFalse(rules.permits(IP,'starpass'))

    def test_conflicting_neighbors(self):
        with rules.ARP.open('a') as stream:
            stream.write(IP+' 0x1 0x2 02:00:00:00:22:22 * br-wifi\n')
        self.assertEqual(rules.neighbors(),{})


if __name__ == '__main__':
    unittest.main()
