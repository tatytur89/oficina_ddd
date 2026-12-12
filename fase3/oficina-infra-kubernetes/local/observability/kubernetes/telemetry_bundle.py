"""Render full local telemetry resources; no command execution or cluster access."""
import hashlib
import json

import yaml

import metrics
from metrics import NS, OWNER, ROOT, resource


def checksum(config):
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()


def bundle():
    result = metrics.bundle()
    compose = yaml.safe_load((ROOT / 'docker-compose.yaml').read_text(encoding='utf-8'))
    dashboard = json.loads((ROOT / 'grafana/dashboards/oficina-operacao-local.json').read_text(encoding='utf-8'))
    dashboard.update(uid='oficina-kubernetes-local', title='Oficina - Kubernetes local',
                     id=None, version=1, tags=['oficina', 'kubernetes', 'local'])
    datasources = yaml.safe_load((ROOT / 'grafana/provisioning/datasources/local.yaml').read_text(encoding='utf-8'))
    # Grafana provisioning expands environment variables even for mounted files.
    # Preserve its double-dollar escape so the live link keeps ${__value.raw}.
    grafana = next(item for item in result['items'] if item['kind'] == 'ConfigMap' and item['metadata']['name'] == 'grafana')
    grafana['data'].update({'dashboard.json': json.dumps(dashboard), 'datasources.yaml': json.dumps(datasources)})
    deployment = next(item for item in result['items'] if item['kind'] == 'Deployment' and item['metadata']['name'] == 'grafana')
    deployment['spec']['template']['metadata']['annotations']['oficina.fiap.local/config-sha'] = checksum(grafana['data'])

    collector = {
        'extensions': {'health_check': {'endpoint': '0.0.0.0:13133'}},
        'receivers': {'otlp': {'protocols': {'grpc': {'endpoint': '0.0.0.0:4317'},
                                           'http': {'endpoint': '0.0.0.0:4318'}}}},
        'processors': {
            'memory_limiter': {'check_interval': '1s', 'limit_mib': 160, 'spike_limit_mib': 32},
            'resource/local': {'attributes': [{'key': 'deployment.environment.name', 'value': 'local', 'action': 'upsert'}]},
            'batch': {'timeout': '1s', 'send_batch_size': 512}},
        'exporters': {'otlp/tempo': {'endpoint': 'tempo:4317', 'tls': {'insecure': True}},
                      'otlphttp/loki': {'endpoint': 'http://loki:3100/otlp'}},
        'service': {'extensions': ['health_check'], 'telemetry': {'logs': {'level': 'warn', 'encoding': 'json'}},
                    'pipelines': {
                        'traces': {'receivers': ['otlp'], 'processors': ['memory_limiter', 'resource/local', 'batch'], 'exporters': ['otlp/tempo']},
                        'logs': {'receivers': ['otlp'], 'processors': ['memory_limiter', 'resource/local', 'batch'], 'exporters': ['otlphttp/loki']}}}}
    configs = {
        'loki': {'config.yaml': (ROOT / 'loki.yaml').read_text(encoding='utf-8')},
        'tempo': {'config.yaml': (ROOT / 'tempo.yaml').read_text(encoding='utf-8')},
        'otel-collector': {'config.yaml': json.dumps(collector)}}
    definitions = [
        ('loki', [('http', 3100)], '/ready', '/loki', '-config.file=/etc/oficina/config.yaml'),
        ('tempo', [('http', 3200), ('otlp-grpc', 4317), ('otlp-http', 4318)], '/ready', '/var/tempo', '-config.file=/etc/oficina/config.yaml'),
        ('otel-collector', [('health', 13133), ('otlp-grpc', 4317), ('otlp-http', 4318)], '/', '/var/lib/otelcol', '--config=/etc/oficina/config.yaml')]
    for name, ports, health_path, storage_path, argument in definitions:
        config = configs[name]
        result['items'].append(resource('ConfigMap', name, data=config))
        labels = {**OWNER, 'app.kubernetes.io/name': name}
        health_port = 'health' if name == 'otel-collector' else 'http'
        container = {
            'name': name, 'image': compose['services'][name]['image'], 'args': [argument],
            'imagePullPolicy': 'IfNotPresent',
            'ports': [{'name': port_name, 'containerPort': port} for port_name, port in ports],
            'securityContext': {'allowPrivilegeEscalation': False, 'readOnlyRootFilesystem': True,
                                'capabilities': {'drop': ['ALL']}},
            'resources': {'requests': {'cpu': '50m', 'memory': '128Mi'},
                          'limits': {'cpu': '500m', 'memory': '256Mi' if name == 'otel-collector' else '512Mi'}},
            'volumeMounts': [{'name': 'config', 'mountPath': '/etc/oficina', 'readOnly': True},
                             {'name': 'storage', 'mountPath': storage_path}, {'name': 'tmp', 'mountPath': '/tmp'}],
            'startupProbe': {'httpGet': {'path': health_path, 'port': health_port}, 'periodSeconds': 5, 'failureThreshold': 36},
            'readinessProbe': {'httpGet': {'path': health_path, 'port': health_port}, 'periodSeconds': 5},
            'livenessProbe': {'httpGet': {'path': health_path, 'port': health_port}, 'periodSeconds': 10, 'failureThreshold': 6}}
        pod = {'automountServiceAccountToken': False,
               'securityContext': {'runAsNonRoot': True, 'runAsUser': 10001, 'runAsGroup': 10001,
                                   'fsGroup': 10001, 'seccompProfile': {'type': 'RuntimeDefault'}},
               'containers': [container],
               'volumes': [{'name': 'config', 'configMap': {'name': name}},
                           {'name': 'storage', 'emptyDir': {'sizeLimit': '512Mi'}},
                           {'name': 'tmp', 'emptyDir': {'sizeLimit': '64Mi'}}]}
        result['items'].append(resource('Deployment', name, {'replicas': 1, 'strategy': {'type': 'Recreate'},
            'selector': {'matchLabels': labels}, 'template': {'metadata': {'labels': labels,
                'annotations': {'oficina.fiap.local/config-sha': checksum(config)}}, 'spec': pod}}, api='apps/v1'))
        result['items'].append(resource('Service', name, {'type': 'ClusterIP', 'selector': labels,
            'ports': [{'name': port_name, 'port': port, 'targetPort': port_name} for port_name, port in ports]}))
    return result
