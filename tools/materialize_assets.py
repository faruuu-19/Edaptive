from pathlib import Path, PurePosixPath
import argparse, hashlib, json, os, tempfile, zipfile

def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for data in iter(lambda: f.read(1024 * 1024), b''):
            h.update(data)
    return h.hexdigest()

def main():
    p = argparse.ArgumentParser(description='Verify and restore the unchanged curriculum binary assets from unit archives.')
    p.add_argument('--grade', type=int)
    p.add_argument('--unit', type=int)
    p.add_argument('--verify-only', action='store_true', help='Verify archives and member hashes without writing assets.')
    a = p.parse_args()
    if a.unit is not None and a.grade is None:
        p.error('--unit requires --grade')
    root = Path(__file__).resolve().parents[1]
    entries = json.loads((root / 'curriculum_assets/manifest.json').read_text(encoding='utf-8'))
    selected = [e for e in entries if (a.grade is None or e['target'].split('/')[-2] == f'grade{a.grade}') and (a.unit is None or e['target'].split('/')[-1] == f'unit{a.unit}')]
    if not selected:
        p.error('No matching units')
    for entry in selected:
        archive = (root / entry['archive']).resolve()
        target = (root / entry['target']).resolve()
        if not archive.is_relative_to(root) or not target.is_relative_to(root / 'science_output_v2'):
            raise ValueError('Unsafe manifest destination')
        if archive.stat().st_size != entry['bytes'] or digest(archive) != entry['sha256']:
            raise ValueError(f'Archive integrity failed: {archive}. Run git lfs pull for this archive.')
        expected = {row['path']: row for row in entry['files']}
        with zipfile.ZipFile(archive) as z:
            if len(z.namelist()) != len(expected) or set(z.namelist()) != set(expected):
                raise ValueError('Archive member list differs from manifest')
            for name in z.namelist():
                rel = PurePosixPath(name)
                out = (target / name).resolve()
                if rel.is_absolute() or '..' in rel.parts or '\\' in name or ':' in name or not out.is_relative_to(target):
                    raise ValueError('Unsafe archive member')
                row = expected[name]
                h = hashlib.sha256(); size = 0; temp = None
                try:
                    if not a.verify_only:
                        out.parent.mkdir(parents=True, exist_ok=True)
                        fd, temp = tempfile.mkstemp(prefix='.materialize-', dir=out.parent)
                        writer = os.fdopen(fd, 'wb')
                    else:
                        writer = None
                    try:
                        with z.open(name) as source:
                            for data in iter(lambda: source.read(1024 * 1024), b''):
                                h.update(data); size += len(data)
                                if writer is not None:
                                    writer.write(data)
                    finally:
                        if writer is not None:
                            writer.close()
                    if size != row['bytes'] or h.hexdigest() != row['sha256']:
                        raise ValueError(f'Asset integrity failed: {name}')
                    if temp is not None:
                        os.replace(temp, out); temp = None
                finally:
                    if temp is not None:
                        Path(temp).unlink(missing_ok=True)
        print(('Verified ' if a.verify_only else 'Restored ') + entry['target'], flush=True)
if __name__ == '__main__':
    main()
