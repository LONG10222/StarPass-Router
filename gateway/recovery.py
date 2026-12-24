"""Local-only recovery packages for opkg, including installed hotfixes."""
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import time

INFO=Path('/usr/lib/opkg/info')
ENTRIES=Path('/tmp/portalproxy')


def archive(members):
    buf=io.BytesIO()
    with tarfile.open(fileobj=buf,mode='w:gz',format=tarfile.GNU_FORMAT) as tar:
        for name,(data,mode) in members.items():
            header=tarfile.TarInfo('./'+name)
            header.mode=mode
            header.size=len(data)
            tar.addfile(header,io.BytesIO(data))
    return buf.getvalue()


def snapshot(folder,package,version,validate):
    """Refuse an incomplete archive before touching any running service."""
    def read(path):
        if not path.is_file() or path.is_symlink():
            raise ValueError('Missing installed file')
        return path.read_bytes(),path.stat().st_mode & 0o777
    controls={}
    for part in ('control','conffiles','preinst','postinst','prerm','postrm'):
        path=INFO/(package+'.'+part)
        if path.exists():
            controls[part]=read(path)
    data={}
    for name in (INFO/(package+'.list')).read_text().splitlines():
        path=Path(name)
        if not path.is_absolute() or '..' in path.parts:
            raise ValueError('Invalid local package list')
        # One-shot UCI defaults disappear after installation.
        if name=='/etc/uci-defaults/90-xianniu-router' and not path.exists():
            continue
        data[name.lstrip('/')]=read(path)
    # Early router snapshots shipped with locally installed health/entry files.
    if package=='luci-app-starpass':
        for name in ('etc/init.d/portalproxy-health','usr/libexec/portalproxy/gateway/node_route.py',
                     'usr/libexec/portalproxy/gateway/vpn_health.py',
                     'www/luci-static/resources/starpass/dashboard_v9.js'):
            path=Path('/')/name
            if path.is_file() and name not in data:data[name]=read(path)
    if not data:
        raise ValueError('Missing payload')
    ipk=archive({'debian-binary':(b'2.0\n',0o644),
                 'control.tar.gz':(archive(controls),0o644),
                 'data.tar.gz':(archive(data),0o644)})
    dest=Path(folder)/(package+'_'+version+'_all.ipk')
    with dest.open('xb') as f:
        os.fchmod(f.fileno(),0o600)
        f.write(ipk)
    validate(dest.read_bytes(),package,version)
    return str(dest)


def expected_mode():
    from entry import option
    if option('portalproxy','main.gateway_enabled')!='1':
        return None
    if option('portalproxy','main.starpass_enabled')=='1':
        return 'starpass'
    return 'game' if option('portalproxy','main.enabled')=='1' else 'direct'


def check_ready(mode):
    if not mode:
        return
    import vpn_health
    from entry import service_running
    for _ in range(20):
        try:
            shared,accel=[json.loads((ENTRIES/('entry-'+k+'.json')).read_text())
                          for k in ('shared','accelerator')]
            if (shared['route']==mode and accel['route']=='direct'
                    and all(abs(time.time()-e['updated_at'])<=5 for e in (shared,accel))
                    and service_running('portalproxy-gateway') and service_running('portalproxy-health')):
                if mode!='starpass':
                    return
                if vpn_health.verify(vpn_health.proxy_address())==dict.fromkeys(vpn_health.TARGETS,'ok'):
                    return
                if _>=2:break
        except (ValueError,KeyError,OSError,TypeError):
            pass
        time.sleep(1)
    raise RuntimeError('Post-install verification failed')


def replace(paths,targets,folder,installed,validate):
    mode=expected_mode()
    previous={name:installed(name) for name in targets}
    rollback=[snapshot(folder,k,v,validate) for k,v in previous.items()]
    def run(arguments,versions):
        subprocess.run(['opkg']+arguments,check=True,capture_output=True,timeout=180)
        if any(installed(name)!=v for name,v in versions.items()):
            raise ValueError('Version mismatch')
        check_ready(mode)
    try:
        run(['install']+paths,targets)
    except Exception:
        run(['--force-downgrade','--force-reinstall','install']+rollback,previous)
        return False
    return True
