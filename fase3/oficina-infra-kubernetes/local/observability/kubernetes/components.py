"""Apply component telemetry to the explicitly owned local laboratory."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess

from components_bundle import MARKER, MONITOR_SECRET, auth_patch, bundle
from metrics import CONTEXT, NS, OWNER, apply_bundle, resource, verify_cluster
from resources import public_trust


def monitor_values(path):
    if not path.is_absolute() or path.is_symlink():
        raise ValueError('Provide an explicit private monitor file')
    path = path.resolve(strict=True)
    if path.stat().st_size > 4096 or any((parent / '.git').exists() for parent in path.parents):
        raise ValueError('Monitor credentials must be bounded and outside Git checkouts')
    values = {}
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        key, separator, value = line.partition('=')
        if not separator or key in values:
            raise ValueError('Invalid private monitor configuration')
        values[key] = value
    if (set(values) != {'DB_MONITOR_USER', 'DB_MONITOR_PASSWORD', 'DB_MONITOR_HOST', 'DB_MONITOR_NAME'}
            or values['DB_MONITOR_USER'] != 'oficina_monitor' or values['DB_MONITOR_NAME'] != 'oficina_db'
            or values['DB_MONITOR_HOST'] != 'postgres.oficina-db-test-fase3.svc.cluster.local'
            or not re.fullmatch('[0-9a-f]{64}', values['DB_MONITOR_PASSWORD'])):
        raise ValueError('Monitor identity differs from the fixed local contract')
    return values


def validate_auth(deployment):
    if (deployment['metadata'].get('name') != 'oficina-auth' or deployment['metadata'].get('namespace') != 'oficina-fase3'
            or deployment['metadata'].get('labels', {}).get('app.kubernetes.io/part-of') != 'oficina-fase3'):
        raise ValueError('Auth deployment ownership differs')
    template = deployment['spec']['template']
    spec = template['spec']
    if spec.get('automountServiceAccountToken') is not False or spec.get('securityContext', {}).get('fsGroup') != 1001:
        raise ValueError('Unexpected Auth security contract')
    auth = next((c for c in spec['containers'] if c['name'] == 'auth'), None)
    if not auth or not auth['image'].startswith('oficina-auth:'):
        raise ValueError('Unexpected Auth runtime')
    managed = template.get('metadata', {}).get('annotations', {}).get(MARKER)
    environment = deployment['metadata'].get('labels', {}).get('oficina.fiap.local/environment')
    if environment not in (None, 'fase3') or (managed and not re.fullmatch('[0-9a-f]{64}', managed)):
        raise ValueError('Auth environment or telemetry marker differs from the owned contract')
    if any(m['mountPath'] == '/var/log/oficina' and (not managed or m['name'] != 'auth-logs')
           for m in auth.get('volumeMounts', [])):
        raise ValueError('Refusing to replace an unmanaged Auth log mount')
    if not managed:
        if any(p.get('name') == 'auth-metrics' or p.get('containerPort') == 9091 for p in auth.get('ports', [])):
            raise ValueError('Refusing to replace an unmanaged Auth metrics port')
        if any(c['name'] == 'auth-log-collector' for c in spec['containers']) or any(
                v['name'] in {'auth-logs', 'auth-offsets', 'auth-log-config'} for v in spec.get('volumes', [])):
            raise ValueError('Refusing to replace unmanaged Auth telemetry')
        if any(e['name'] in {'AUTH_METRICS_BIND', 'AUTH_METRICS_PORT', 'AUTH_OTLP_TRACES_ENDPOINT', 'LOGGING_FILE_NAME'}
               for e in auth.get('env', [])):
            raise ValueError('Refusing to replace explicit unmanaged Auth telemetry settings')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--render', action='store_true')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--kubeconfig', type=Path)
    parser.add_argument('--context', choices=[CONTEXT])
    parser.add_argument('--monitor-file', type=Path)
    args = parser.parse_args()
    if args.render == args.apply:
        parser.error('Choose --render or --apply')
    if args.render:
        print(json.dumps({'infrastructure': bundle(), 'auth_strategic_patch': auth_patch()}, indent=2))
        return
    if not args.kubeconfig or not args.context or not args.monitor_file:
        parser.error('Apply requires explicit kubeconfig, context and private monitor file')
    path = args.kubeconfig.resolve(strict=True)
    kube = ['kubectl', '--kubeconfig', str(path), '--context', args.context]
    owned = verify_cluster(kube, path)

    def run(parts, body=None):
        result = subprocess.run(kube + parts, input=body, capture_output=True, text=True, encoding='utf-8', timeout=220)
        if result.returncode:
            raise RuntimeError('Component telemetry step failed; native output and credentials omitted')
        return result.stdout.strip()

    namespace = json.loads(run(['get', 'namespace', 'oficina-fase3', '-o', 'json']))
    if namespace['metadata'].get('labels', {}).get('oficina.fiap.local/environment') != 'fase3':
        raise ValueError('Auth namespace environment differs from the owned laboratory')
    auth = json.loads(run(['get', 'deployment', 'oficina-auth', '-n', 'oficina-fase3', '-o', 'json']))
    validate_auth(auth)
    values = monitor_values(args.monitor_file)
    credential_sha = hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
    existing = run(['get', 'secret', MONITOR_SECRET, '-n', NS, '--ignore-not-found', '-o', 'jsonpath={.metadata}'])
    if existing:
        metadata = json.loads(existing)
        if any(metadata.get('labels', {}).get(k) != v for k, v in OWNER.items()) or metadata.get('annotations', {}).get(MARKER) != credential_sha:
            raise ValueError('Existing monitor Secret ownership or credential identity differs; no reset performed')
        actual = json.loads(run(['get', 'secret', MONITOR_SECRET, '-n', NS, '-o', 'json']))
        expected = {key: base64.b64encode(values[key].encode()).decode() for key in ['DB_MONITOR_USER', 'DB_MONITOR_PASSWORD']}
        if actual.get('type') != 'Opaque' or actual.get('data') != expected:
            raise ValueError('Existing monitor Secret content differs; no reset performed')
    else:
        secret = resource('Secret', MONITOR_SECRET, type='Opaque', data={
            key: base64.b64encode(values[key].encode()).decode() for key in ['DB_MONITOR_USER', 'DB_MONITOR_PASSWORD']})
        secret['metadata']['annotations'] = {MARKER: credential_sha}
        run(['create', '-f', '-'], json.dumps(secret))
    manifest = bundle(public_trust(owned))
    apply_bundle(manifest, kube, owned)
    run(['rollout', 'status', 'deployment/otel-collector', '-n', NS, '--timeout=180s'])
    current = json.loads(run(['get', 'deployment', 'oficina-auth', '-n', 'oficina-fase3', '-o', 'json']))
    if current['metadata']['resourceVersion'] != auth['metadata']['resourceVersion']:
        raise ValueError('Auth changed concurrently; rerun against the current runtime')
    patch = auth_patch()
    patch['metadata'] = {'resourceVersion': current['metadata']['resourceVersion']}
    run(['patch', 'deployment', 'oficina-auth', '-n', 'oficina-fase3', '--type=strategic', '--patch', json.dumps(patch)])
    run(['rollout', 'status', 'deployment/oficina-auth', '-n', 'oficina-fase3', '--timeout=180s'])
    print('Auth and database telemetry enabled; private monitor credential preserved, API/HPA untouched.')


if __name__ == '__main__':
    main()
