import unittest
from unittest.mock import patch, Mock
from xianniu_router.dns import router_dns


class RouterDNS(unittest.TestCase):
    def test_saved_resolver_wins(self):
        with patch('subprocess.run') as run:
            self.assertEqual(router_dns({'dns_server':'192.168.50.1'}),'192.168.50.1')
            run.assert_not_called()

    def test_new_install_reads_starpass_first(self):
        with patch('subprocess.run',return_value=Mock(stdout='10.42.0.1\n')) as run:
            self.assertEqual(router_dns({}),'10.42.0.1')
            self.assertEqual(run.call_args.args[0][-1],'portalproxy.main.local_dns')

    def test_skip_invalid_addresses(self):
        with patch('subprocess.run',side_effect=[Mock(stdout='0.0.0.0'), Mock(stdout='::1 10.0.0.1')]):
            self.assertEqual(router_dns({}),'10.0.0.1')
        with patch('subprocess.run',side_effect=FileNotFoundError):
            self.assertEqual(router_dns({}),'127.0.0.1')
