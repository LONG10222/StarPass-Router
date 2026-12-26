"""Opt in one pinned private AP subnet. No changes to network UCI or firewall."""
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import tempfile

PIN=Path('/etc/portalproxy/wifi-access.json')
PRIVATE=tuple(map(ipaddress.ip_network,('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')))


def read_bus(name,method):
    p=subprocess.run(['ubus','-t','2','call',name,method],timeout=3,check=True,
                     capture_output=True,text=True)
    return json.loads(p.stdout)


def candidate(info,radios):
    rows=[i for i in info['interface'] if i.get('interface')=='wifi']
    if len(rows)!=1:return None
    iface=rows[0]
    addresses=iface.get('ipv4-address',[])
    if not iface.get('up') or iface.get('proto')!='static' or len(addresses)!=1:return None
    if any(str(route.get('mask'))=='0' for route in iface.get('route',[])):return None
    address=addresses[0]
    net=ipaddress.IPv4Network((address['address'],address['mask']),strict=False)
    if not 24<=net.prefixlen<=30 or not any(net.subnet_of(p) for p in PRIVATE):return None
    for other in info['interface']:
        if other is iface or not other.get('up'):continue
        for addr in other.get('ipv4-address',[]):
            if net.overlaps(ipaddress.IPv4Network((addr['address'],addr['mask']),strict=False)):return None
    found=False
    for radio in radios.values():
        if not radio.get('up'):continue
        for item in radio.get('interfaces',[]):
            c=item.get('config',{})
            networks=c.get('network',[])
            if isinstance(networks,str):networks=networks.split()
            if not isinstance(networks,list):return None
            if 'wifi' not in networks:continue
            if (networks!=['wifi'] or c.get('mode')!='ap' or
                    c.get('encryption','').split('+')[0] not in ('psk2','sae','sae-mixed','wpa2','wpa3','wpa3-mixed')):
                return None
            found=True
    return net if found else None


def pinned():
    try:return json.loads(PIN.read_text())['network']
    except (OSError,ValueError,KeyError,TypeError):return None


def inspect():
    try:
        info=read_bus('network.interface','dump')
        value=candidate(info,read_bus('network.wireless','status'))
        return info,value
    except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError,subprocess.SubprocessError):
        return {},None


def toggle(enable):
    if not enable:
        PIN.unlink(missing_ok=True)
        return {'ok':True}
    _,net=inspect()
    if net is None:return {'ok':False,'error':'无法确认受保护的独立 Wi-Fi 网段，未放行。'}
    with tempfile.NamedTemporaryFile(dir=PIN.parent,mode='w',delete=False) as f:
        json.dump({'network':str(net)},f)
    os.replace(f.name,PIN)
    return {'ok':True}
