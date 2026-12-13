"""Deliver one verified release through OIDC credentials; offline validation is explicit."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
import time
import urllib.request

from deploy_release import validate as validate_release
from render_cloud_binding import render as binding, unique_object
from render_cloud_deployment import render as deployment, KEYS as APP_KEYS, SECRET_KEYS
from cloud_migrations import render as migration

KEYS = {'environment', 'aws_region', 'aws_account_id', 'cluster_name', 'ecr_repository',
        'deployment_role_arn', 'database', 'jwks_uri', 'vpc_id', 'target_group_arn'}


def app_config(config, commit, image=None):
    return {**{k: v for k, v in config.items() if k in APP_KEYS}, 'commit_sha': commit,
            'image': image or config['ecr_repository'] + '@sha256:' + '0' * 64}


def validate_config(config, environment, commit):
    if not isinstance(config, dict) or set(config) != KEYS or config['environment'] != environment:
        raise ValueError('Unexpected cloud delivery contract or environment')
    deployment(app_config(config, commit))
    account, region = config['aws_account_id'], config['aws_region']
    repository = re.fullmatch(re.escape(account + '.dkr.ecr.' + region + '.amazonaws.com/')
                             + r'(?P<base>[a-z][a-z0-9-]*-' + environment + r')/oficina-api', config['ecr_repository'])
    if not repository:
        raise ValueError('Repository must belong to the selected project/environment')
    base = repository.group('base')
    if config['cluster_name'] != base or config['deployment_role_arn'] != f'arn:aws:iam::{account}:role/{base}-github-api-deploy':
        raise ValueError('Cluster, role and repository must belong to the same project/environment')
    if not config['database']['host'].startswith(base + '-postgres.'):
        raise ValueError('Database must belong to the same project/environment')
    if not re.fullmatch(re.escape(f'arn:aws:elasticloadbalancing:{region}:{account}:targetgroup/{base}-api/')
                        + '[a-f0-9]{16}', config['target_group_arn']):
        raise ValueError('Target group must belong to this account, region and environment')
    outputs = {key: {'sensitive': False, 'type': 'string', 'value': config[key]}
               for key in ('environment', 'vpc_id', 'target_group_arn')}
    return binding(outputs, environment, 'oficina-' + environment)


def expected_config_digest(directory):
    # Called only after validate_release has bounded and verified this archive.
    with tarfile.open(directory / 'image.tar', 'r:') as archive:
        record = json.load(archive.extractfile('manifest.json'))[0]
        return 'sha256:' + hashlib.sha256(archive.extractfile(record['Config']).read()).hexdigest()


class Commands:
    def __init__(self, environment=None):
        self.environment = environment or dict(os.environ)

    def __call__(self, args, data=None, timeout=180):
        result = subprocess.run(args, input=data, capture_output=True, text=True, encoding='utf-8',
                                timeout=timeout, env=self.environment)
        if result.returncode:
            raise RuntimeError('Cloud delivery command failed; native output was omitted')
        return result.stdout.strip()


def registry_image(run, config, directory, manifest, commit):
    expected = expected_config_digest(directory)
    repository = config['ecr_repository']
    name = repository.split('/', 1)[1]
    tag = 'sha-' + commit + '-' + expected[7:]

    def remote():
        result = json.loads(run(['aws', 'ecr', 'batch-get-image', '--region', config['aws_region'],
            '--repository-name', name, '--image-ids', 'imageTag=' + tag, '--accepted-media-types',
            'application/vnd.oci.image.manifest.v1+json', 'application/vnd.docker.distribution.manifest.v2+json', '--output', 'json']))
        images, failures = result.get('images', []), result.get('failures', [])
        if not images and len(failures) == 1 and failures[0].get('failureCode') == 'ImageNotFound':
            return None
        if len(images) != 1 or failures:
            raise ValueError('Registry image response was not unique')
        image = images[0]
        raw = image['imageManifest']
        document = json.loads(raw)
        digest = image['imageId']['imageDigest']
        if (document.get('config', {}).get('digest') != expected
                or digest != 'sha256:' + hashlib.sha256(raw.encode()).hexdigest()):
            raise ValueError('Registry image does not match the tested Docker configuration')
        return repository + '@' + digest

    existing = remote()
    if existing:
        return existing
    run(['docker', 'load', '--input', str(directory / 'image.tar')], timeout=300)
    # The source tag/config/commit binding was already verified inside image.tar.
    target = repository + ':' + tag
    run(['docker', 'tag', manifest['image']['tag'], target])
    password = run(['aws', 'ecr', 'get-login-password', '--region', config['aws_region']])
    run(['docker', 'login', '--username', 'AWS', '--password-stdin', repository.split('/')[0]], password)
    # Publish only the runtime platform, not a local OCI index/attestation wrapper.
    run(['docker', 'push', '--platform', 'linux/amd64', target], timeout=600)
    image = remote()
    if image is None:
        raise ValueError('Published runtime image was not found')
    return image


def wait_job(kube, run, name, timeout=280):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        current = json.loads(run(kube + ['get', 'job', name, '-o', 'json']))
        conditions = current.get('status', {}).get('conditions', [])
        if any(c.get('type') == 'Failed' and c.get('status') == 'True' for c in conditions):
            raise RuntimeError('Schema migration failed; rollout was not started; review protected cluster logs')
        if any(c.get('type') == 'Complete' and c.get('status') == 'True' for c in conditions):
            return
        time.sleep(3)
    raise RuntimeError('Schema migration timed out; rollout was not started')


def managed_matches(expected, actual):
    """Compare managed values while tolerating API-generated defaults in dictionaries."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(k in actual and managed_matches(v, actual[k]) for k, v in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(expected) == len(actual) and all(managed_matches(a, b) for a, b in zip(expected, actual))
    return expected == actual


def validate_existing_job(expected, current):
    pod = current.get('spec', {}).get('template', {}).get('spec', {})
    if (not managed_matches(expected['spec'], current.get('spec', {}))
            or not managed_matches(expected['metadata']['annotations'], current.get('metadata', {}).get('annotations', {}))
            or any(pod.get(key) for key in ('initContainers', 'ephemeralContainers', 'hostNetwork', 'hostPID', 'hostIPC'))
            or any(c.get('args') for c in pod.get('containers', []))):
        raise ValueError('Existing migration Job differs from the verified migration; automatic reuse is refused')


def smoke(config, commit, timeout=180):
    endpoint = config['jwks_uri'].removesuffix('/.well-known/jwks.json') + '/api/v1/info'
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(endpoint, timeout=5) as response:
                result = json.loads(response.read(65537))
            if isinstance(result, dict) and result.get('status') == 'success' and isinstance(result.get('dados'), dict) and result['dados'].get('commit') == commit:
                return
        except (OSError, ValueError):
            pass
        time.sleep(3)
    raise RuntimeError('Gateway did not confirm the deployed commit; rollout requires operational review')


def deliver(run, config, directory, manifest, migrations, commit, kubeconfig):
    account, region, name = config['aws_account_id'], config['aws_region'], config['cluster_name']
    cluster_arn = f'arn:aws:eks:{region}:{account}:cluster/{name}'
    identity = json.loads(run(['aws', 'sts', 'get-caller-identity', '--output', 'json']))
    role = config['deployment_role_arn'].split(':role/')[1]
    if identity.get('Account') != account or not identity.get('Arn', '').startswith(f'arn:aws:sts::{account}:assumed-role/{role}/'):
        raise ValueError('AWS credentials do not belong to the configured OIDC deployment role')
    cluster = json.loads(run(['aws', 'eks', 'describe-cluster', '--name', name, '--region', region, '--output', 'json']))['cluster']
    if cluster['arn'] != cluster_arn or cluster['status'] != 'ACTIVE' or cluster['resourcesVpcConfig']['vpcId'] != config['vpc_id']:
        raise ValueError('EKS identity, status or VPC differs from the approved configuration')
    if kubeconfig.exists():
        raise ValueError('Use a new isolated kubeconfig; existing contexts are not overwritten')
    run(['aws', 'eks', 'update-kubeconfig', '--name', name, '--region', region,
         '--kubeconfig', str(kubeconfig), '--alias', cluster_arn])
    kube = ['kubectl', '--kubeconfig', str(kubeconfig), '--context', cluster_arn, '-n', 'oficina-' + config['environment']]
    labels = {'app.kubernetes.io/part-of': 'oficina-ddd', 'oficina.fiap.cloud/environment': config['environment']}
    owner = json.loads(run(kube + ['get', 'configmap', 'api-cloud-owner', '-o', 'json']))
    if (owner.get('immutable') is not True or any(owner['metadata'].get('labels', {}).get(k) != v for k, v in labels.items())
            or owner.get('data') != {'cluster_arn': cluster_arn, 'vpc_id': config['vpc_id'], 'environment': config['environment']}):
        raise ValueError('Namespace bootstrap owner contract is missing or differs from this installation')
    # Ask Kubernetes to return only key names, never credential values.
    template = '{{range $key, $value := .data}}{{$key}}{{"\n"}}{{end}}'
    for secret, keys in [('api-runtime', set(SECRET_KEYS)), ('api-migration', {'PGUSER', 'PGPASSWORD'})]:
        observed = set(run(kube + ['get', 'secret', secret, '-o', 'go-template=' + template]).splitlines())
        if not keys <= observed:
            raise ValueError('Required namespaced runtime/migration credential keys are missing')
    ca = json.loads(run(kube + ['get', 'configmap', config['database']['ca_config_map'], '-o', 'json']))
    if not ca.get('data', {}).get('root.crt', '').startswith('-----BEGIN CERTIFICATE-----'):
        raise ValueError('Expected public database CA bundle is missing')
    preliminary = deployment(app_config(config, commit))
    target = validate_config(config, config['environment'], commit)
    migration_objects = migration(app_config(config, commit), migrations, commit)
    all_objects = preliminary['items'] + [target] + migration_objects
    for item in all_objects:
        existing = run(kube + ['get', item['kind'], item['metadata']['name'], '--ignore-not-found', '-o', 'json'])
        if existing and any(json.loads(existing)['metadata'].get('labels', {}).get(k) != v for k, v in labels.items()):
            raise ValueError('Cloud resource already exists without the expected ownership labels')
        if existing and item['kind'] == 'Job':
            validate_existing_job(item, json.loads(existing))
    run(kube + ['apply', '--dry-run=server', '-f', '-'], json.dumps({'apiVersion': 'v1', 'kind': 'List', 'items': all_objects}))
    image = registry_image(run, config, directory, manifest, commit)
    objects = deployment(app_config(config, commit, image))
    config_map, job = migration_objects
    run(kube + ['apply', '-f', '-'], json.dumps(config_map))
    previous = run(kube + ['get', 'job', job['metadata']['name'], '--ignore-not-found', '-o', 'json'])
    if previous:
        existing = json.loads(previous)
        validate_existing_job(job, existing)
    else:
        run(kube + ['create', '-f', '-'], json.dumps(job))
    wait_job(kube, run, job['metadata']['name'])
    run(kube + ['apply', '-f', '-'], json.dumps(objects))
    run(kube + ['rollout', 'status', 'deployment/oficina-api', '--timeout=300s'], timeout=320)
    run(kube + ['apply', '-f', '-'], json.dumps(target))
    smoke(config, commit)
    return {'status': 'rolled_out', 'commit': commit, 'environment': config['environment'],
            'cluster_arn': cluster_arn, 'image': image, 'migration_job': job['metadata']['name'],
            'scope': 'API rollout only; no Terraform apply, infrastructure or secret bootstrap'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True, type=Path)
    parser.add_argument('--release-dir', required=True, type=Path)
    parser.add_argument('--expected-commit', required=True)
    parser.add_argument('--environment', required=True, choices=['dev', 'prod'])
    parser.add_argument('--kubeconfig', type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--validate-only', action='store_true')
    mode.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    try:
        if args.config.stat().st_size > 16384:
            raise ValueError('Cloud configuration exceeds its limit')
        config = json.loads(args.config.read_text(encoding='utf-8-sig'), object_pairs_hook=unique_object)
        validate_config(config, args.environment, args.expected_commit)
        directory = args.release_dir.resolve(strict=True)
        manifest, migrations = validate_release(directory, args.expected_commit)
        migration(app_config(config, args.expected_commit), migrations, args.expected_commit)
        if args.validate_only:
            print('Cloud configuration, release and migrations validated offline; no credentials or commands used.')
            return
        if args.kubeconfig is None or not args.kubeconfig.is_absolute():
            raise ValueError('Cloud apply requires an explicit fresh absolute kubeconfig')
        with tempfile.TemporaryDirectory(prefix='oficina-ecr-auth-', dir=os.environ.get('RUNNER_TEMP')) as docker_auth:
            run = Commands({**os.environ, 'DOCKER_CONFIG': docker_auth})
            report = deliver(run, config, directory, manifest, migrations, args.expected_commit, args.kubeconfig)
        destination = Path(__file__).resolve().parents[1] / 'target/cloud-api-rollout.json'
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print('Cloud API rollout completed; sanitized report: target/cloud-api-rollout.json')
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, subprocess.SubprocessError, tarfile.TarError):
        raise SystemExit('Cloud delivery refused or failed. Native output/private input was omitted; review protected operational evidence.')


if __name__ == '__main__':
    main()
