"""Package a tested API JAR, runtime image and versioned migrations; never run Maven."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]
PAYLOADS = {'image.tar', 'oficina-api.jar', 'oficina-migrations.tar.gz'}


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def run(args):
    process = subprocess.run(args, cwd=ROOT, capture_output=True, text=True)
    if process.returncode:
        raise RuntimeError('Release command failed: ' + args[0])
    return process.stdout.strip()


def snapshot_revision():
    files = []
    for name in ['src', 'scripts', 'k8s', 'database', '.mvn']:
        files.extend((ROOT / name).rglob('*'))
    files.extend(ROOT / name for name in ['pom.xml', 'Dockerfile', 'Dockerfile.runtime',
                 'Dockerfile.runtime.dockerignore', '.dockerignore', 'mvnw', 'mvnw.cmd'])
    result = hashlib.sha256()
    for path in sorted(set(files)):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(ROOT)
        if any(part in {'__pycache__', '.generated', 'target', '.terraform'} for part in relative.parts):
            continue
        if '.env' in path.name or path.suffix.lower() in {'.pem', '.key', '.pyc', '.p12', '.jks'}:
            continue
        result.update(relative.as_posix().encode() + b'\0' + bytes.fromhex(digest(path)))
    return result.hexdigest()


def migrations(destination, source):
    paths = sorted((ROOT / 'src/main/resources/db/migration').glob('V*.sql')) + [ROOT / 'database/migrate.sh']
    content = {p.name: p.read_bytes().replace(b'\r\n', b'\n') for p in paths}
    if len(content) < 2:
        raise ValueError('Versioned migrations are required')
    content['manifest.json'] = (json.dumps({'source_sha': source['git_sha'],
        'files': {n: hashlib.sha256(data).hexdigest() for n, data in content.items()}}, sort_keys=True) + '\n').encode()
    with destination.open('wb') as raw, gzip.GzipFile(filename='', fileobj=raw, mode='wb', mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode='w') as archive:
            for name, data in sorted(content.items()):
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(data), 0o755 if name.endswith('.sh') else 0o644
                archive.addfile(info, io.BytesIO(data))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--commit', '--source-sha')
    parser.add_argument('--local-snapshot', action='store_true')
    parser.add_argument('--image')
    parser.add_argument('--build-image', action='store_true')
    parser.add_argument('--output', type=Path, default=ROOT / 'target/release')
    args = parser.parse_args()
    if args.local_snapshot:
        if args.commit:
            raise ValueError('Snapshot and Git commit are mutually exclusive')
        source = {'kind': 'snapshot', 'git_sha': None, 'revision': snapshot_revision()}
    else:
        if not args.commit or not re.fullmatch('[0-9a-f]{40}', args.commit):
            raise ValueError('A verified 40-character Git commit is required')
        if run(['git', 'rev-parse', 'HEAD']) != args.commit:
            raise ValueError('Checkout HEAD differs from requested commit')
        source = {'kind': 'git', 'git_sha': args.commit, 'revision': args.commit}
    tag = 'oficina-api:' + ('sha-' + source['revision'] if source['kind'] == 'git' else 'local-' + source['revision'][:12])
    if args.image and args.image != tag:
        raise ValueError('Image tag must match source revision: ' + tag)
    jars = list((ROOT / 'target').glob('*.jar'))
    if len(jars) != 1:
        raise ValueError('Exactly one previously tested target JAR is required')
    marker = source['revision'] if source['kind'] == 'git' else 'snapshot:' + source['revision']
    if args.build_image:
        run(['docker', 'build', '-f', 'Dockerfile.runtime', '--build-arg', 'APP_COMMIT_SHA=' + marker, '-t', tag, '.'])
    image_id = run(['docker', 'image', 'inspect', tag, '--format', '{{.Id}}'])
    env = json.loads(run(['docker', 'image', 'inspect', tag, '--format', '{{json .Config.Env}}']))
    if 'APP_COMMIT_SHA=' + marker not in env or not re.fullmatch('sha256:[0-9a-f]{64}', image_id):
        raise ValueError('Runtime image provenance differs from requested source')
    if any(re.search(r'(PASSWORD|SECRET|TOKEN|PRIVATE_KEY)=', value, re.I) for value in env):
        raise ValueError('Runtime image contains credential environment variables')
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(p.name not in PAYLOADS | {'manifest.json', 'checksums.sha256'} or p.is_symlink() for p in output.iterdir()):
        raise ValueError('Release output contains unrelated files')
    shutil.copyfile(jars[0], output / 'oficina-api.jar')
    migrations(output / 'oficina-migrations.tar.gz', source)
    run(['docker', 'image', 'save', '--output', str(output / 'image.tar'), tag])
    manifest = {'schema_version': 1, 'component': 'oficina-api', 'source': source,
                'image': {'tag': tag, 'id': image_id}, 'files': {name: digest(output / name) for name in sorted(PAYLOADS)}}
    (output / 'manifest.json').write_text(json.dumps(manifest, sort_keys=True, indent=2) + '\n', encoding='utf-8')
    (output / 'checksums.sha256').write_text(''.join(digest(output / name) + '  ' + name + '\n'
        for name in sorted(PAYLOADS | {'manifest.json'})), encoding='utf-8')
    print('Release prepared: ' + str(output) + ' (' + source['kind'] + ':' + source['revision'] + ')')


if __name__ == '__main__':
    main()
