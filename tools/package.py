"""Create the portable application filesystem archive."""
import argparse
import io
from pathlib import Path
import tarfile


def build(root, output):
    root, output = Path(root), Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(output, 'w:gz') as tar:
        for folder, target in [('root', ''), ('htdocs', 'www')]:
            for path in sorted((root / folder).rglob('*')):
                if not path.is_file() or '__pycache__' in path.parts:
                    continue
                name = (Path(target) / path.relative_to(root / folder)).as_posix()
                data = path.read_bytes()
                item = tarfile.TarInfo(name)
                item.size = len(data)
                item.mode = (0o755 if name.startswith(('usr/libexec/', 'usr/bin/', 'etc/init.d/', 'etc/uci-defaults/'))
                             else 0o600 if name == 'etc/config/zju-connect' else 0o644)
                tar.addfile(item, io.BytesIO(data))
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(build(Path(__file__).resolve().parents[1], args.output))
