"""Deploy local telemetry and add an explicitly owned API log collector sidecar."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

import yaml

from metrics import CONTEXT, NS, ROOT, apply_bundle, resource, verify_cluster
from telemetry_bundle import bundle as infrastructure

API_NS = 'oficina-fase3'
MARKER = 'oficina.fiap.local/telemetry-sha'
COLLECTOR = 'oficina-log-collector'
CONFIG = 'oficina-api-log-collector'


def log_config():
    config = yaml.safe_load((ROOT / 'otel-collector.yaml').read_text(encoding='utf-8'))
    config['extensions']['health_check'] = {'endpoint': '0.0.0.0:13133'}
    config['receivers'] = {'filelog': config['receivers']['filelog']}
    config['processors']['memory_limiter'].update(limit_mib=80, spike_limit_mib=16)
    config['processors']['resource/api-logs']['attributes'].append({
        'key': 'k8s.pod.name', 'value': '${env:POD_NAME}', 'action': 'upsert'})
    config['exporters'] = {'otlp': {'endpoint': f'otel-collector.{NS}.svc.cluster.local:4317', 'tls': {'insecure': True}}}
    config['service']['extensions'] = ['file_storage', 'health_check']
    config['service']['pipelines'] = {'logs': {'receivers': ['filelog'],
        'processors': ['memory_limiter', 'resource/local', 'resource/api-logs', 'batch'], 'exporters': ['otlp']}}
    return config


def api_patch():
    configuration = json.dumps(log_config(), sort_keys=True)
    compose = yaml.safe_load((ROOT / 'docker-compose.yaml').read_text(encoding='utf-8'))
    sidecar = {'name': COLLECTOR, 'image': compose['services']['otel-collector']['image'],
        'args': ['--config=/etc/oficina/config.yaml'], 'imagePullPolicy': 'IfNotPresent',
        'env': [{'name': 'POD_NAME', 'valueFrom': {'fieldRef': {'fieldPath': 'metadata.name'}}}],
        'ports': [{'name': 'log-health', 'containerPort': 13133}],
        'securityContext': {'runAsNonRoot': True, 'runAsUser': 10001, 'runAsGroup': 1001,
            'readOnlyRootFilesystem': True, 'allowPrivilegeEscalation': False, 'capabilities': {'drop': ['ALL']},
            'seccompProfile': {'type': 'RuntimeDefault'}},
        'resources': {'requests': {'cpu': '25m', 'memory': '64Mi'}, 'limits': {'cpu': '200m', 'memory': '128Mi'}},
        'volumeMounts': [{'name': 'logs', 'mountPath': '/var/log/oficina', 'readOnly': True},
            {'name': 'oficina-log-offsets', 'mountPath': '/var/lib/otelcol'},
            {'name': 'oficina-log-config', 'mountPath': '/etc/oficina', 'readOnly': True}],
        'startupProbe': {'httpGet': {'path': '/', 'port': 'log-health'}, 'periodSeconds': 5, 'failureThreshold': 24},
        'readinessProbe': {'httpGet': {'path': '/', 'port': 'log-health'}},
        'livenessProbe': {'httpGet': {'path': '/', 'port': 'log-health'}, 'initialDelaySeconds': 15}}
    pod = {'containers': [{'name': 'oficina-api', 'env': [
        {'name': 'LOGGING_FILE_NAME', 'value': '/var/log/oficina/api.json'},
        {'name': 'OTEL_TRACES_ENABLED', 'value': 'true'},
        {'name': 'MANAGEMENT_TRACING_SAMPLING_PROBABILITY', 'value': '1.0'},
        {'name': 'MANAGEMENT_OPENTELEMETRY_TRACING_EXPORT_OTLP_ENDPOINT',
         'value': f'http://otel-collector.{NS}.svc.cluster.local:4318/v1/traces'}]}, sidecar],
        'volumes': [{'name': 'oficina-log-offsets', 'emptyDir': {'sizeLimit': '32Mi'}},
                    {'name': 'oficina-log-config', 'configMap': {'name': CONFIG}}]}
    digest = hashlib.sha256((configuration + json.dumps(pod, sort_keys=True)).encode()).hexdigest()
    return {'spec': {'template': {'metadata': {'annotations': {MARKER: digest}}, 'spec': pod}}}


def validate_api(deployment):
    labels = deployment['metadata'].get('labels', {})
    if labels.get('app.kubernetes.io/part-of') != 'oficina-fase3' or labels.get('oficina.fiap.local/environment') != 'fase3':
        raise ValueError('API deployment has different ownership')
    template = deployment['spec']['template']
    spec = template['spec']
    if spec.get('automountServiceAccountToken') is not False or spec.get('securityContext', {}).get('fsGroup') != 1001:
        raise ValueError('Unexpected API security contract')
    containers = spec['containers']
    api = next((c for c in containers if c['name'] == 'oficina-api'), None)
    logs = next((v for v in spec.get('volumes', []) if v['name'] == 'logs'), {})
    if api is None or 'emptyDir' not in logs or any(k in logs for k in ['hostPath', 'persistentVolumeClaim']):
        raise ValueError('API must own an isolated emptyDir log volume')
    mounts = [m for m in api.get('volumeMounts', []) if m['name'] == 'logs']
    if len(mounts) != 1 or mounts[0]['mountPath'] != '/var/log/oficina' or mounts[0].get('readOnly'):
        raise ValueError('Unexpected API log mount')
    managed = template.get('metadata', {}).get('annotations', {}).get(MARKER)
    names = {COLLECTOR, 'oficina-log-offsets', 'oficina-log-config'}
    if not managed and (any(c['name'] == COLLECTOR for c in containers)
            or any(v['name'] in names for v in spec.get('volumes', []))):
        raise ValueError('Refusing to replace an unmanaged telemetry sidecar or volume')
    if not managed and any(e['name'] in {e['name'] for e in api_patch()['spec']['template']['spec']['containers'][0]['env']}
                           for e in api.get('env', [])):
        raise ValueError('Refusing to replace explicit unmanaged API telemetry settings')


def bundle():
    result = infrastructure()
    result['items'].append(resource('ConfigMap', CONFIG, namespace=API_NS, data={'config.yaml': json.dumps(log_config())}))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--render', action='store_true')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--load-cached-images', action='store_true')
    parser.add_argument('--kubeconfig', type=Path)
    parser.add_argument('--context', choices=[CONTEXT])
    args = parser.parse_args()
    if args.render == args.apply or (args.render and args.load_cached_images):
        parser.error('Choose --render or --apply; image loading requires apply')
    manifest = bundle()
    if args.render:
        print(json.dumps({'infrastructure': manifest, 'api_strategic_patch': api_patch()}, indent=2))
        return
    if not args.kubeconfig or not args.context:
        parser.error('Apply requires explicit --kubeconfig and --context')
    path = args.kubeconfig.resolve(strict=True)
    kube = ['kubectl', '--kubeconfig', str(path), '--context', args.context]
    owned = verify_cluster(kube, path)

    def run(parts):
        result = subprocess.run(kube + parts, capture_output=True, text=True, encoding='utf-8', timeout=340)
        if result.returncode:
            raise RuntimeError('Local telemetry step failed; native output omitted')
        return result.stdout

    # API preflight before infrastructure/image mutations; patch only its explicitly owned telemetry fields.
    before = json.loads(run(['get', 'deployment', 'oficina-api', '-n', API_NS, '-o', 'json']))
    validate_api(before)
    apply_bundle(manifest, kube, owned, args.load_cached_images)
    for name in ['loki', 'tempo', 'otel-collector']:
        run(['rollout', 'status', 'deployment/' + name, '-n', NS, '--timeout=300s'])
    # Detect concurrent API updates during the infrastructure rollout rather than overriding them.
    current = json.loads(run(['get', 'deployment', 'oficina-api', '-n', API_NS, '-o', 'json']))
    if current['metadata']['resourceVersion'] != before['metadata']['resourceVersion']:
        raise ValueError('API changed during telemetry rollout; rerun against the current version')
    patch = api_patch()
    patch['metadata'] = {'resourceVersion': current['metadata']['resourceVersion']}
    run(['patch', 'deployment', 'oficina-api', '-n', API_NS, '--type=strategic', '--patch', json.dumps(patch)])
    run(['rollout', 'status', 'deployment/oficina-api', '-n', API_NS, '--timeout=300s'])
    print('Local telemetry ready; API log sidecars and traces enabled. Grafana Secret preserved.')


if __name__ == '__main__':
    main()
