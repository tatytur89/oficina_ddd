"""Validate a release offline, then deploy it only with explicit private machine configuration."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
from package_release import ROOT, PAYLOADS, digest


def verify_oci_identity(archive, image_id, tag, config_digest):
    """Bind a containerd image/index ID to the Docker record's config through hashed OCI JSON."""
    def read_json(name):
        member = archive.getmember(name)
        if not member.isfile() or member.size > 1024 * 1024:
            raise ValueError('Invalid OCI JSON member')
        data = archive.extractfile(member).read()
        return data, json.loads(data)

    _, index = read_json('index.json')
    candidates = [entry for entry in index.get('manifests', []) if entry.get('digest') == image_id]
    if len(candidates) != 1:
        raise ValueError('OCI index does not uniquely identify the image')
    descriptor = candidates[0]
    annotations = descriptor.get('annotations', {})
    image_name = annotations.get('io.containerd.image.name')
    reference = annotations.get('org.opencontainers.image.ref.name')
    if image_name not in {tag, 'docker.io/library/' + tag} and reference != tag:
        raise ValueError('OCI descriptor is not bound to the expected tag')
    if reference is not None and reference not in {tag, tag.split(':', 1)[1]}:
        raise ValueError('OCI descriptor tag annotation mismatch')
    seen = set()

    def visit(entry, depth):
        checksum = entry.get('digest', '')
        if depth > 4 or not re.fullmatch('sha256:[0-9a-f]{64}', checksum):
            raise ValueError('Unsafe OCI descriptor graph')
        if checksum in seen:
            raise ValueError('Repeated OCI graph descriptor')
        seen.add(checksum)
        if len(seen) > 16:
            raise ValueError('OCI descriptor graph is too large')
        data, document = read_json('blobs/sha256/' + checksum[7:])
        if hashlib.sha256(data).hexdigest() != checksum[7:] or entry.get('size') != len(data):
            raise ValueError('OCI descriptor content digest/size mismatch')
        if checksum == config_digest:
            return True
        media_type = document.get('mediaType', entry.get('mediaType'))
        if media_type in {'application/vnd.oci.image.index.v1+json', 'application/vnd.docker.distribution.manifest.list.v2+json'}:
            children = document.get('manifests', [])
        elif media_type in {'application/vnd.oci.image.manifest.v1+json', 'application/vnd.docker.distribution.manifest.v2+json'}:
            children = [document.get('config', {})]
        elif media_type in {'application/vnd.oci.image.config.v1+json', 'application/vnd.docker.container.image.v1+json'}:
            return False
        else:
            raise ValueError('Unsupported OCI graph document')
        if not children or len(children) > 16:
            raise ValueError('Invalid OCI graph children')
        results = [visit(child, depth + 1) for child in children]
        return any(results)

    if not visit(descriptor, 0):
        raise ValueError('OCI image graph does not reach the Docker configuration')


def validate(directory, expected_commit=None, allow_snapshot=False):
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError('Release directory must be a regular directory')
    allowed = PAYLOADS | {'manifest.json', 'checksums.sha256'}
    if any(p.name not in allowed or p.is_symlink() or not p.is_file() for p in directory.iterdir()):
        raise ValueError('Unexpected release file or link')
    manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
    if manifest.get('schema_version') != 1 or manifest.get('component') != 'oficina-api':
        raise ValueError('Unsupported release identity')
    source = manifest['source']
    revision = source['revision']
    if source['kind'] == 'git':
        if not re.fullmatch('[0-9a-f]{40}', revision) or source['git_sha'] != revision or expected_commit != revision:
            raise ValueError('Release does not match expected CI commit')
        tag = 'oficina-api:sha-' + revision
    elif source['kind'] == 'snapshot' and allow_snapshot and not expected_commit:
        if source['git_sha'] is not None or not re.fullmatch('[0-9a-f]{64}', revision):
            raise ValueError('Invalid local snapshot identity')
        tag = 'oficina-api:local-' + revision[:12]
    else:
        raise ValueError('Local snapshot requires explicit permission; CI requires Git provenance')
    image = manifest['image']
    if image['tag'] != tag or not re.fullmatch('sha256:[0-9a-f]{64}', image['id']):
        raise ValueError('Image identity does not match source')
    if set(manifest['files']) != PAYLOADS:
        raise ValueError('Missing or unexpected release payload')
    for name, checksum in manifest['files'].items():
        if not re.fullmatch('[0-9a-f]{64}', checksum) or digest(directory / name) != checksum:
            raise ValueError('Release payload checksum mismatch: ' + name)
    contents = {}
    with tarfile.open(directory / 'oficina-migrations.tar.gz', 'r:gz') as archive:
        members = archive.getmembers()
        if len(members) > 100:
            raise ValueError('Too many migrations')
        for member in members:
            if not member.isfile() or member.size > 1024 * 1024 or not re.fullmatch(r'(manifest\.json|migrate\.sh|V[0-9]+__[A-Za-z0-9_]+\.sql)', member.name):
                raise ValueError('Unsafe migration archive member')
            if member.name in contents:
                raise ValueError('Duplicate migration archive member')
            contents[member.name] = archive.extractfile(member).read()
    migration_manifest = json.loads(contents['manifest.json'])
    if migration_manifest['source_sha'] != source['git_sha'] or set(migration_manifest['files']) != set(contents) - {'manifest.json'} or 'migrate.sh' not in contents:
        raise ValueError('Migration provenance or file set mismatch')
    for name, checksum in migration_manifest['files'].items():
        if hashlib.sha256(contents[name]).hexdigest() != checksum:
            raise ValueError('Migration checksum mismatch')
    # Docker save manifests bind the tag to the exact configuration digest before loading.
    with tarfile.open(directory / 'image.tar', 'r:') as archive:
        info = archive.getmember('manifest.json')
        if not info.isfile() or info.size > 65536:
            raise ValueError('Invalid image archive manifest')
        records = json.load(archive.extractfile(info))
        if len(records) != 1 or records[0].get('RepoTags') != [tag]:
            raise ValueError('Image archive tag mismatch')
        config_name = records[0]['Config']
        if not re.fullmatch(r'([a-f0-9]{64}\.json|blobs/sha256/[a-f0-9]{64})', config_name):
            raise ValueError('Unsafe image configuration path')
        config_info = archive.getmember(config_name)
        if not config_info.isfile() or config_info.size > 1024 * 1024:
            raise ValueError('Invalid image configuration')
        config_bytes = archive.extractfile(config_info).read()
        config_digest = 'sha256:' + hashlib.sha256(config_bytes).hexdigest()
        if config_name.split('/')[-1].removesuffix('.json') != config_digest[7:]:
            raise ValueError('Image configuration filename digest mismatch')
        if config_digest != image['id']:
            verify_oci_identity(archive, image['id'], tag, config_digest)
        env = json.loads(config_bytes).get('config', {}).get('Env', [])
        marker = revision if source['kind'] == 'git' else 'snapshot:' + revision
        if 'APP_COMMIT_SHA=' + marker not in env or any(re.search(r'(PASSWORD|SECRET|TOKEN|PRIVATE_KEY)=', item, re.I) for item in env):
            raise ValueError('Image runtime provenance or credential policy mismatch')
    return manifest, contents


def command(args):
    result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError('Deployment command failed: ' + Path(args[0]).name)
    return result.stdout.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release-dir', type=Path, required=True)
    parser.add_argument('--expected-commit')
    parser.add_argument('--allow-local-snapshot', action='store_true')
    parser.add_argument('--validate-only', action='store_true')
    parser.add_argument('--migrations-only', action='store_true',
                        help='Apply the validated migration package without rolling out the API')
    args = parser.parse_args()
    directory = args.release_dir.absolute()
    manifest, migrations = validate(directory, args.expected_commit, args.allow_local_snapshot)
    if args.validate_only:
        print('Release checksums, image identity and migration provenance validated; no deployment performed.')
        return
    config_path = Path(os.environ.get('OFICINA_LOCAL_API_CONFIG', ''))
    if not config_path.is_absolute() or not config_path.is_file():
        raise ValueError('OFICINA_LOCAL_API_CONFIG must name a private absolute JSON file')
    config = json.loads(config_path.read_text(encoding='utf-8-sig'))
    if set(config) != {'kubeconfig', 'context', 'database_outputs', 'api_env_file'} or config['context'] != 'kind-oficina-local-fase3':
        raise ValueError('Unexpected local machine configuration')
    for name in ['kubeconfig', 'database_outputs', 'api_env_file']:
        if not Path(config[name]).is_absolute() or not Path(config[name]).is_file():
            raise ValueError('Machine configuration paths must be explicit existing absolute files')
    command(['docker', 'load', '--input', str(directory / 'image.tar')])
    if command(['docker', 'image', 'inspect', manifest['image']['tag'], '--format', '{{.Id}}']) != manifest['image']['id']:
        raise ValueError('Loaded image identity mismatch')
    with tempfile.TemporaryDirectory(prefix='oficina-api-release-') as temporary:
        for name, data in migrations.items():
            (Path(temporary) / name).write_bytes(data)
        deployment = [sys.executable, str(ROOT / 'scripts/deploy_local_kubernetes.py'),
            '--kubeconfig', config['kubeconfig'], '--context', config['context'],
            '--database-outputs', config['database_outputs'], '--api-env-file', config['api_env_file'],
            '--migration-package', temporary, '--image', manifest['image']['tag']]
        if args.migrations_only:
            deployment.append('--migrations-only')
        command(deployment)
    if args.migrations_only:
        print('Validated migrations completed; API rollout was not requested. Evidence: target/kubernetes-local-deploy.json')
    else:
        print('Validated release deployed; rollout evidence: target/kubernetes-local-deploy.json')


if __name__ == '__main__':
    main()
