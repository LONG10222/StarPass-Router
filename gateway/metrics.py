"""Count explicit-entry bytes only. No packet capture, probes or core wake-up."""
import time
import contextvars
from starpass_http.proxy import ProxyServer

class Meter:
    def __init__(self):
        self.started=time.monotonic();self.previous=self.started
        self.bytes={k:{'upload':0,'download':0} for k in ('local','external')}
        self.devices={}
        self.last={k:dict(v) for k,v in self.bytes.items()}
        self.rates={k:{'upload':0,'download':0} for k in self.bytes}
    def add(self,kind,direction,size):
        if kind in self.bytes:self.bytes[kind][direction]+=size
    def device(self,address,route,direction,size):
        if not size or not address:return
        key=(address,route)
        if key not in self.devices:
            if len(self.devices)>=128:
                del self.devices[min(self.devices,key=lambda k:self.devices[k]['at'])]
            self.devices[key]={'address':address,'route':route,'upload':0,'download':0,'errors':0}
        row=self.devices[key]
        row[direction]+=size
        row['at']=int(time.time())
        if direction=='download':row['last_reply']=row['at']
        if direction=='errors':row['last_error']=row['at']

    def sample(self):
        now=time.monotonic();elapsed=now-self.previous
        if elapsed>=.5:
            self.rates={k:{d:max(0,(v-self.last[k][d])/elapsed) for d,v in row.items()} for k,row in self.bytes.items()}
            self.last={k:dict(v) for k,v in self.bytes.items()};self.previous=now
        return {'session':self.started,'uptime':max(0,now-self.started),
                'bytes':{k:dict(v) for k,v in self.bytes.items()},'speed':self.rates,
                'devices':sorted(self.devices.values(),key=lambda x:-x['at'])[:32]}

class Reader:
    def __init__(self,raw,record):self.raw=raw;self.record=record
    def __getattr__(self,key):return getattr(self.raw,key)
    async def read(self,*args):
        data=await self.raw.read(*args);self.record(len(data));return data
    async def readuntil(self,*args):
        data=await self.raw.readuntil(*args);self.record(len(data));return data
    async def readexactly(self,*args):
        data=await self.raw.readexactly(*args);self.record(len(data));return data
class Writer:
    def __init__(self,raw,record):self.raw=raw;self.record=record;self.forwarding=False
    def __getattr__(self,key):return getattr(self.raw,key)
    def write(self,data):
        self.raw.write(data)
        if self.forwarding:self.record(len(data))

class MeteredProxy(ProxyServer):
    def __init__(self,config,core):
        super().__init__(config,core);self.meter=Meter()
    async def _pump(self,reader,writer,state=None):
        # Only the upstream-to-client pump carries remote data. The proxy
        # itself writes CONNECT, Continue and error responses outside it.
        if isinstance(writer,Writer):writer.forwarding=True
        try:await super()._pump(reader,writer,state)
        finally:
            if isinstance(writer,Writer):writer.forwarding=False

    async def _error(self,writer,status):
        row=_bucket.get(None)
        if row and row['kind'] and not row['router']:
            if row['kind']=='external' and row['route']=='local':
                row['route']='unknown'
            row['flush']()
            self.meter.device(row['address'],row['route'],'errors',1)
        await super()._error(writer,status)

    async def _handle(self,reader,writer):
        # Context is scoped to one request, including both spawned pump tasks.
        peer=writer.get_extra_info('peername')
        local=writer.get_extra_info('sockname')
        address=peer[0] if peer else None
        router=bool(local and address==local[0] and not address.startswith('127.'))
        bucket={'kind':None,'pending':0,'route':'local','address':address,'router':router}
        route_context=_bucket.set(bucket)
        def upload(size):
            if bucket['kind'] is None:bucket['pending']+=size
            else:record('upload',size)
        def flush():
            if bucket['pending'] and bucket['kind']=='external':
                self.meter.device(address,'router' if router else bucket['route'],'upload',bucket['pending'])
                bucket['pending']=0
        bucket['flush']=flush
        def record(direction,size):
            kind=bucket['kind']
            if not kind:return
            if not bucket['router']:self.meter.add(kind,direction,size)
            flush()
            self.meter.device(address,'router' if router else bucket['route'],direction,size)
        def download(size):record('download',size)
        try:await super()._handle(Reader(reader,upload),Writer(writer,download))
        finally:
            bucket.pop('flush')
            _bucket.reset(route_context)
    def set_destination(self,kind):
        row=_bucket.get();row['kind']=kind
        if not row['router']:self.meter.add(kind,'upload',row['pending'])
        if kind=='local':self.meter.device(row['address'],'local','upload',row['pending'])

def select_route(route):
    row=_bucket.get(None)
    if row is not None:
        row['route']=route
        row['flush']()

_bucket=contextvars.ContextVar('entry_meter_bucket')
