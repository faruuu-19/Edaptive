"""Download the original authors' checkpoint; verify the exact tested bytes."""
import hashlib
import json
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent / 'gaze-evaluation' / 'authors'
manifest = json.loads((ROOT / 'model_manifest.json').read_text())
target = ROOT / 'face_patch.caffemodel'


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


if target.exists() and digest(target) == manifest['model_sha256']:
    print('Authors checkpoint already verified.')
else:
    print('Downloading original authors checkpoint (large download)...', flush=True)
    with tempfile.TemporaryDirectory() as directory:
        archive = Path(directory) / 'model.zip'
        urllib.request.urlretrieve(manifest['url'], archive)
        with zipfile.ZipFile(archive) as bundle:
            matches = [n for n in bundle.namelist() if Path(n).name == target.name]
            if len(matches) != 1:
                raise RuntimeError('Expected exactly one face_patch.caffemodel')
            candidate = Path(directory) / target.name
            with bundle.open(matches[0]) as source, candidate.open('wb') as dest:
                import shutil
                shutil.copyfileobj(source, dest)
        if digest(candidate) != manifest['model_sha256']:
            raise RuntimeError('Checkpoint checksum mismatch; not installed')
        import shutil
        shutil.copyfile(candidate, target)
    print('Authors checkpoint verified and installed.')
