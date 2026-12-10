"""Build native OpenWrt IPK and APK packages for the architecture-independent app."""
import argparse
import gzip
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import time

NAME = 'luci-app-zju-connect'
DEPENDENCIES = ['luci-base', 'rpcd', 'python3', 'ip-full', 'nftables', 'kmod-tun', 'firewall4', 'conntrack']


def version(source):
    text = (source / 'Makefile').read_text(encoding='utf-8')
    number = re.search(r'^PKG_VERSION:=(\S+)$', text, re.M).group(1)
    release = re.search(r'^PKG_RELEASE:=(\S+)$', text, re.M).group(1)
    return number + '-r' + release


def payload(source, target):
    target.mkdir(parents=True)
    for folder, prefix in [('root', Path()), ('htdocs', Path('www'))]:
        for src in sorted((source / folder).rglob('*')):
            if not src.is_file() or '__pycache__' in src.parts:
                continue
            name = (prefix / src.relative_to(source / folder)).as_posix()
            dest = target / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            mode = (0o755 if name.startswith(('etc/init.d/', 'etc/uci-defaults/', 'usr/libexec/'))
                    else 0o600 if name == 'etc/config/zju-connect' else 0o644)
            os.chmod(dest, mode)
    license_file = target / 'usr/share/licenses' / NAME / 'LICENSE'
    license_file.parent.mkdir(parents=True)
    shutil.copyfile(source / 'LICENSE', license_file)
    os.chmod(license_file, 0o644)


def archive_tree(path, *, include=None):
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode='wb', mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode='w', format=tarfile.GNU_FORMAT) as tar:
            for item in sorted(path.rglob('*')):
                relative = item.relative_to(path).as_posix()
                if include is not None and not include(relative):
                    continue
                info = tar.gettarinfo(str(item), arcname='./' + relative)
                info.uid = info.gid = 0
                info.uname = info.gname = 'root'
                info.mtime = 0
                if item.is_file():
                    with item.open('rb') as stream:
                        tar.addfile(info, stream)
                else:
                    tar.addfile(info)
    return buffer.getvalue()


def write_control(directory, source, ver):
    directory.mkdir()
    text = (f'Package: {NAME}\nVersion: {ver}\nArchitecture: all\n'
            'Maintainer: Kenvix\nSection: luci\nLicense: MIT\n'
            'URL: https://github.com/kenvix/luci-app-zju-connect\n'
            'Depends: ' + ', '.join(DEPENDENCIES) + '\n'
            'Description: LuCI management for aTrust and EasyConnect using ZJU Connect\n')
    (directory / 'control').write_text(text, encoding='utf-8')
    (directory / 'conffiles').write_text('/etc/config/zju-connect\n', encoding='utf-8')
    for script in ('postinst', 'prerm'):
        shutil.copyfile(source / 'packaging' / script, directory / script)
        os.chmod(directory / script, 0o755)
    os.chmod(directory / 'control', 0o644)
    os.chmod(directory / 'conffiles', 0o644)


def build_ipk(source, output, workspace, ver):
    tree = workspace / 'ipk-root'
    payload(source, tree)
    write_control(tree / 'CONTROL', source, ver)
    members = {'debian-binary': b'2.0\n',
               'control.tar.gz': archive_tree(tree / 'CONTROL'),
               'data.tar.gz': archive_tree(tree, include=lambda name: name != 'CONTROL' and not name.startswith('CONTROL/'))}
    path = output / f'{NAME}_{ver}_all.ipk'
    with gzip.GzipFile(filename=str(path), mode='wb', mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode='w', format=tarfile.GNU_FORMAT) as tar:
            for name in ('debian-binary', 'data.tar.gz', 'control.tar.gz'):
                data = members[name]
                info = tarfile.TarInfo('./' + name)
                info.size, info.mode, info.mtime = len(data), 0o644, 0
                info.uid = info.gid = 0
                tar.addfile(info, io.BytesIO(data))
    return path


def build_apk(source, output, workspace, ver, apk_tool):
    tree = workspace / 'apk-root'
    payload(source, tree)
    metadata = tree / 'lib/apk/packages'
    metadata.mkdir(parents=True)
    files = sorted('/' + p.relative_to(tree).as_posix() for p in tree.rglob('*') if p.is_file())
    (metadata / (NAME + '.list')).write_text('\n'.join(files) + '\n', encoding='utf-8')
    (metadata / (NAME + '.conffiles')).write_text('/etc/config/zju-connect\n', encoding='utf-8')
    scripts = workspace / 'apk-scripts'
    scripts.mkdir()
    for name, original in [('post-install', 'postinst'), ('post-upgrade', 'postinst'), ('pre-deinstall', 'prerm')]:
        shutil.copyfile(source / 'packaging' / original, scripts / name)
        os.chmod(scripts / name, 0o755)
    path = output / f'{NAME}-{ver}.apk'
    values = {'name': NAME, 'version': ver, 'arch': 'noarch', 'license': 'MIT',
              'description': 'LuCI management for aTrust and EasyConnect using ZJU Connect',
              'url': 'https://github.com/kenvix/luci-app-zju-connect', 'maintainer': 'Kenvix',
              'origin': NAME, 'depends': ' '.join(DEPENDENCIES)}
    argv = [str(apk_tool), 'mkpkg']
    for key, value in values.items():
        argv.extend(['--info', key + ':' + value])
    for name in ('post-install', 'post-upgrade', 'pre-deinstall'):
        argv.extend(['--script', name + ':' + str(scripts / name)])
    argv.extend(['--files', str(tree), '--output', str(path)])
    subprocess.run(argv, check=True)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('dist'))
    parser.add_argument('--apk-tool', type=Path, help='Official apk-tools host executable with mkpkg support')
    parser.add_argument('--ipk-only', action='store_true')
    args = parser.parse_args()
    if not args.ipk_only and args.apk_tool is None:
        parser.error('--apk-tool is required unless --ipk-only is used')
    source = Path(__file__).resolve().parents[1]
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    workspace = output / ('package-build-' + str(time.time_ns()))
    workspace.mkdir()
    ver = version(source)
    print(build_ipk(source, output, workspace, ver))
    if not args.ipk_only:
        print(build_apk(source, output, workspace, ver, args.apk_tool.resolve()))


if __name__ == '__main__':
    main()
