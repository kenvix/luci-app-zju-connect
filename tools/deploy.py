"""Install this source tree on an OpenWrt router over SSH without a build SDK."""
import argparse
import io
import json
from pathlib import Path
import subprocess
import tarfile
import time
import urllib.request
import zipfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', required=True)
    parser.add_argument('--port', type=int, default=22)
    parser.add_argument('--binary-version', help='Install an official linux-amd64 release, for example v1.3.1')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    stamp = time.strftime('%Y%m%d-%H%M%S')
    dist = root / 'dist'
    dist.mkdir(exist_ok=True)
    archive = dist / ('luci-app-zju-connect-' + stamp + '.tar.gz')
    with tarfile.open(archive, 'w:gz') as tar:
        for folder, target in [('root', ''), ('htdocs', 'www')]:
            for path in sorted((root / folder).rglob('*')):
                if not path.is_file() or '__pycache__' in path.parts:
                    continue
                name = (Path(target) / path.relative_to(root / folder)).as_posix()
                data = path.read_bytes()
                info = tarfile.TarInfo(name)
                info.size = len(data)
                info.mode = (0o755 if name.startswith(('usr/libexec/', 'etc/init.d/', 'etc/uci-defaults/')) else
                             0o600 if name == 'etc/config/zju-connect' else 0o644)
                tar.addfile(info, io.BytesIO(data))
        if args.binary_version:
            version = args.binary_version
            if not version.startswith('v') or any(c not in 'v0123456789.-' for c in version):
                raise ValueError('Invalid release version')
            url = f'https://github.com/Mythologyli/zju-connect/releases/download/{version}/zju-connect-linux-amd64.zip'
            print('Downloading', url, flush=True)
            data = urllib.request.urlopen(url, timeout=120).read()
            with zipfile.ZipFile(io.BytesIO(data)) as package:
                candidates = [n for n in package.namelist() if Path(n).name == 'zju-connect' and not n.endswith('/')]
                if len(candidates) != 1:
                    raise ValueError('Release must contain exactly one zju-connect executable')
                binary = package.read(candidates[0])
            info = tarfile.TarInfo('usr/bin/zju-connect')
            info.mode, info.size = 0o755, len(binary)
            tar.addfile(info, io.BytesIO(binary))
    destination = args.host
    remote = '/tmp/' + archive.name
    subprocess.run(['scp', '-O', '-o', 'BatchMode=yes', '-P', str(args.port), str(archive), destination + ':' + remote], check=True)
    # A literal Python program travels through stdin; no shell interpolation of data.
    script = (root / 'tools/install.py').read_text(encoding='utf-8')
    result = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-p', str(args.port), destination, 'python3 - ' + remote],
                            input=script, text=True, capture_output=True, check=True)
    print(result.stdout)
    if result.stderr:
        print(result.stderr)


if __name__ == '__main__':
    main()
