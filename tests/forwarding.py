"""Real loopback proxy traffic and deterministic route measurements."""
import asyncio
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'gateway'),str(ROOT/'integrations/xianniu-router/src')]
import metrics,node_route
from starpass_http.policy import Route


class Forwarding(unittest.IsolatedAsyncioTestCase):
    async def request(self, payload=None, fail=False):
        async def reply(reader, writer):
            if payload:
                writer.write(payload)
                await writer.drain()
            writer.close()
            await writer.wait_closed()
        backend=await asyncio.start_server(reply,'127.0.0.1',0)
        target=backend.sockets[0].getsockname()
        class Core:
            async def acquire_for_request(self,*args):
                metrics.select_route('starpass')
                return target
            async def open_connection(self,*args):
                if fail:
                    raise OSError('test error')
                return await asyncio.open_connection(*target)
            async def release(self): pass
        async def resolve(*args):
            proxy.set_destination('external')
            return Route('external')
        proxy=metrics.MeteredProxy({'listen_host':'127.0.0.1','listen_port':0,
            'allowed_clients':['127.0.0.1'],'destination_resolver':resolve},Core())
        await proxy.start()
        try:
            r,w=await asyncio.open_connection(*proxy.bound_addresses[0][:2])
            req=b'CONNECT example.com:443 HTTP/1.1\r\nHost: example.com:443\r\n\r\n'
            w.write(req)
            await w.drain()
            data=await asyncio.wait_for(r.read(),3)
            w.close()
            await w.wait_closed()
            self.assertTrue(data.startswith(b'HTTP/1.1 502' if fail else b'HTTP/1.1 200'))
            snapshot=proxy.meter.sample()
            row=snapshot['devices'][0]
            self.assertEqual(row['route'],'starpass')
            self.assertEqual(row['upload'],len(req))
            self.assertEqual(row['download'],snapshot['bytes']['external']['download'])
            return row
        finally:
            await proxy.close()
            backend.close()
            await backend.wait_closed()

    async def test_handshake_no_payload(self):
        row=await self.request()
        self.assertEqual(row['download'],0)
        self.assertNotIn('last_reply',row)
        self.assertEqual(row['errors'],0)

    async def test_generated_error(self):
        row=await self.request(fail=True)
        self.assertEqual(row['download'],0)
        self.assertNotIn('last_reply',row)
        self.assertEqual(row['errors'],1)
        self.assertGreater(row['last_error'],0)

    async def test_upstream_payload_only(self):
        row=await self.request(b'abc'*1024)
        self.assertEqual(row['download'],3072)
        self.assertGreater(row['last_reply'],0)


class Probes(unittest.TestCase):
    def test_expired_and_invalid_samples(self):
        rows=[{'delay':0,'time':'2020-01-01T00:00:00Z'}, {'delay':0},
              {'delay':0,'time':'invalid'},None,{'delay':0}]
        self.assertEqual(node_route.measurements({'history':rows},''),('unstable',None))
        rows=[{'delay':999,'time':'2020-01-01T00:00:00Z'}, {'delay':30}]
        self.assertEqual(node_route.measurements({'history':rows},''),('ok',30))

    def test_invalid_probe_container(self):
        for value in ({'extra':{'probe':None}},{'extra':['broken']},{'history':'bad'}):
            self.assertEqual(node_route.measurements(value,'probe'),('unknown',None))

    def test_outage_walks_candidates_even_when_early_cooldown_ends(self):
        tracker=node_route.Tracker()
        names=list('abcdef')
        self.assertEqual(tracker.recovery_batch(names,2,1),list('ab'))
        tracker.penalty={'a':121,'b':121}
        self.assertEqual(tracker.recovery_batch(names,2,122),list('cd'))
        self.assertEqual(tracker.recovery_batch(names,2,123),list('ef'))
        self.assertEqual(tracker.recovery_batch(names,2,124),list('ab'))

    def test_cooling_candidates_are_not_preferred(self):
        tracker=node_route.Tracker()
        tracker.penalty={'a':110,'b':120,'c':115}
        self.assertEqual(tracker.recovery_batch(list('abcd'),2,1),['d'])
        self.assertEqual(tracker.recovery_batch(list('abc'),2,1),['a','c'])


if __name__=='__main__':
    unittest.main()
