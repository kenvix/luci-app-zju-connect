#!/usr/bin/python3
"""Install a LuCI ZJU Connect filesystem archive on OpenWrt."""
import argparse
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tarfile
import time


def allowed(name):
    exact = {
        'etc/config/zju-connect', 'etc/init.d/zju-connect', 'etc/init.d/zju-connect-policy',
        'etc/uci-defaults/90-zju-connect', 'usr/libexec/zju-connect-manager',
        'usr/libexec/rpcd/zju-connect', 'usr/bin/zju-connect',
        'usr/share/luci/menu.d/luci-app-zju-connect.json',
        'usr/share/rpcd/acl.d/luci-app-zju-connect.json',
        'usr/share/nftables.d/chain-pre/forward/40-zju-connect.nft',
    }
    return name in exact or name.startswith((
        'usr/share/zju-connect/', 'www/luci-static/resources/zju-connect/',
        'www/luci-static/resources/view/zju-connect/'))


def install_archive(archive, target_root=Path('/'), finalize=True):
    target_root = Path(target_root).resolve()
    if finalize:
        if target_root != Path('/') or os.geteuid() != 0:
            raise ValueError('Run this installer as root on the OpenWrt router')
        missing = [name for name in ('uci', 'ubus', 'ip', 'nft', 'conntrack') if not shutil.which(name)]
        if missing:
            raise ValueError('Missing commands: ' + ', '.join(missing))
        if not Path('/sbin/fw4').exists() and not shutil.which('fw4'):
            raise ValueError('firewall4 is required')
    backup = target_root / 'root/.local/share/Trash/files' / ('luci-zju-connect-' + str(time.time_ns()))
    with tarfile.open(archive) as tar:
        members = tar.getmembers()
        names = set()
        for item in members:
            path = PurePosixPath(item.name)
            if (path.is_absolute() or '..' in path.parts or not item.isfile()
                    or not allowed(item.name) or item.name in names):
                raise ValueError('Unsafe archive member: ' + item.name)
            names.add(item.name)
            dest = target_root / item.name
            if dest.is_symlink() or target_root not in dest.resolve().parents:
                raise ValueError('Unsafe destination: ' + item.name)
        required = {'etc/config/zju-connect', 'usr/libexec/zju-connect-manager', 'etc/init.d/zju-connect'}
        if not required.issubset(names) or sum(x.size for x in members) > 128 * 1024 * 1024:
            raise ValueError('Incomplete or oversized application archive')
        backup.mkdir(parents=True, mode=0o700)
        os.chmod(backup, 0o700)
        for item in members:
            dest = target_root / item.name
            if item.name == 'etc/config/zju-connect' and dest.exists():
                continue
            if dest.exists():
                saved = backup / item.name
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dest, saved)
            dest.parent.mkdir(parents=True, exist_ok=True)
            temp = dest.with_name(dest.name + '.install-new')
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_NOFOLLOW', 0), 0o600)
            with tar.extractfile(item) as source, os.fdopen(fd, 'wb') as output:
                shutil.copyfileobj(source, output)
            mode = (0o755 if item.name.startswith(('usr/libexec/', 'usr/bin/', 'etc/init.d/', 'etc/uci-defaults/'))
                    else 0o600 if item.name == 'etc/config/zju-connect' else 0o644)
            os.chmod(temp, mode)
            os.replace(temp, dest)
    os.chmod(target_root / 'etc/config/zju-connect', 0o600)
    session_dir = target_root / 'etc/zju-connect'
    session_dir.mkdir(exist_ok=True, mode=0o700)
    os.chmod(session_dir, 0o700)
    if finalize:
        for service in ['zju-connect', 'zju-connect-policy']:
            subprocess.run(['/etc/init.d/' + service, 'enable'], check=True)
        enabled = subprocess.run(['uci', '-q', 'get', 'zju-connect.main.enabled'], capture_output=True, text=True).stdout.strip()
        if enabled != '1':
            subprocess.run(['/etc/init.d/zju-connect', 'start'], check=True)
        subprocess.run(['/etc/init.d/rpcd', 'restart'], check=True)
    return {'installed': True, 'backup': str(backup), 'client_started': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    args = parser.parse_args()
    print(json.dumps(install_archive(args.archive)))


if __name__ == '__main__':
    main()
