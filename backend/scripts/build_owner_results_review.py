"""Build a pinned #69/#73/#78 snapshot under backend/.venv; no network or DB."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import zipfile

PINS = {
    '69': '20784bd344d46006bcb9ae10705a7fec22dda477',
    '73': 'bee583818d85f98b797f25ac251560b66de83238',
    '78': '8b122d2aecdb21ca97ce6c002c1945ec789254eb',
}

def git(repo, *args):
    return subprocess.check_output(['git', '-C', str(repo), *args])

def sha(data):
    return hashlib.sha256(data).hexdigest()

def blob(repo, commit, path):
    return git(repo, 'show', f'{commit}:{path}')

def normalized(data):
    return data.replace(b'\r\n', b'\n')

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--output', type=Path, required=True, help='New directory under the repository backend/.venv')
    args = parser.parse_args(argv)
    if sys.version_info[:2] != (3, 12) or sys.flags.optimize:
        parser.error('Use Python 3.12 without -O; verification assertions must remain enabled')
    repo = args.repo.resolve()
    HERE = args.output.resolve()
    allowed = (repo / 'backend/.venv').resolve()
    if HERE == allowed or not HERE.is_relative_to(allowed):
        parser.error('--output must be a new descendant of this repository backend/.venv')
    if HERE.exists():
        parser.error('Output already exists; refusing to overwrite prior evidence')
    for pin in PINS.values():
        git(repo, 'cat-file', '-e', pin+'^{commit}')
    DEST = HERE / 'snapshot'
    HERE.mkdir(parents=True)
    DEST.mkdir()
    pin = PINS['69']
    with zipfile.ZipFile(io.BytesIO(git(repo, 'archive', '--format=zip', pin, 'backend', 'supabase'))) as archive:
        archive.extractall(DEST)
    evidence = {'pins': PINS, 'merges': [], 'original_sql': [],
        'builder_sha256': sha(Path(__file__).read_bytes())}
    for number, base in [('73', '53b135380516cc189d1fd99022b558459050ead7'),
                         ('78', '2db2e58139926a7d5afd0a6d985d22fcc15f940b')]:
        pin = PINS[number]
        changes = git(repo, 'diff', '--no-renames', '--name-status', base, pin, '--', 'backend', 'supabase').decode().splitlines()
        for line in changes:
            status, name = line.split('\t')
            target = (DEST / name).resolve()
            assert target.is_relative_to(DEST.resolve())
            if status == 'D':
                if target.exists():
                    assert normalized(target.read_bytes()) == normalized(blob(repo, base, name)), name
                    target.unlink()
                continue
            incoming = blob(repo, pin, name)
            if not target.exists() or normalized(target.read_bytes()) == normalized(incoming):
                result = incoming
            else:
                original = blob(repo, base, name)
                ours = target.read_bytes()
                if normalized(ours) == normalized(original):
                    result = incoming
                else:
                    paths = [HERE / f'merge-{part}.txt' for part in ('ours', 'base', 'theirs')]
                    for path, data in zip(paths, (ours, original, incoming)):
                        path.write_bytes(normalized(data))
                    merged = subprocess.run(['git', 'merge-file', '-p', *map(str, paths)], capture_output=True)
                    if merged.returncode:
                        raise RuntimeError(f'Unresolved snapshot merge: {name}')
                    result = merged.stdout
                    evidence['merges'].append({'path': name, 'ours_sha256': sha(ours),
                        'base_sha256': sha(original), 'theirs_sha256': sha(incoming), 'result_sha256': sha(result),
                        'method': 'git merge-file; LF normalized; no manual resolution'})
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(result)
    for number, pin in PINS.items():
        for path in git(repo, 'ls-tree', '-r', '--name-only', pin, '--', 'supabase/migrations').decode().splitlines():
            if path.endswith('.sql'):
                evidence['original_sql'].append({'pr': number, 'commit': pin, 'path': path,
                    'sha256': sha(blob(repo, pin, path))})
    evidence['snapshot_sql'] = [{'path': str(p.relative_to(DEST)).replace('\\', '/'), 'sha256': sha(p.read_bytes())}
        for p in sorted((DEST / 'supabase/migrations').glob('*.sql'))]
    names = [p.name.split('_')[0] for p in (DEST / 'supabase/migrations').glob('*.sql')]
    assert len(names) == len(set(names)), 'Duplicate migration versions'
    evidence['snapshot_files'] = [{'path': p.relative_to(DEST).as_posix(), 'sha256': sha(p.read_bytes())}
        for p in sorted(DEST.rglob('*')) if p.is_file()]
    (HERE / 'source-proof.json').write_text(json.dumps(evidence, indent=2) + '\n', encoding='utf-8', newline='\n')
    print('Pinned snapshot built; SQL versions unique; source-proof.json saved')
    print('Automatic three-way merges:', [item['path'] for item in evidence['merges']])

if __name__ == '__main__':
    main()
