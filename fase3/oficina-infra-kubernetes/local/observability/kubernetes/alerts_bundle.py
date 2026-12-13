"""Render private, ephemeral local alert delivery on top of component telemetry."""
import hashlib
import json
from pathlib import Path

from components_bundle import bundle as components_bundle
from metrics import OWNER, resource

ALERTMANAGER_IMAGE = 'prom/alertmanager:v0.35.1@sha256:4e3d029e69c7f61dd53a2b31a3dc427a2b81736cffca185c0854075e07969e36'
RECEIVER_IMAGE = 'python:3.13-alpine@sha256:b47659d21a60135f52f162f9a9234784dcef99bdbaf6cd57c8486bfd0eddb29d'


def bundle(certificates=None):
    result = components_bundle(certificates)
    config = {'global': {'resolve_timeout': '30s'},
              'route': {'receiver': 'local-only', 'group_by': ['alertname', 'validation_id'], 'group_wait': '5s',
                        'group_interval': '5s', 'repeat_interval': '1h'},
              'receivers': [{'name': 'local-only', 'webhook_configs': [{'url': 'http://oficina-alert-receiver:9094/alerts',
                              'send_resolved': True, 'max_alerts': 100}]}]}
    configs = {'alertmanager': {'config.yaml': json.dumps(config)},
               'oficina-alert-receiver': {'receiver.py': (Path(__file__).parent / 'alert_receiver.py').read_text(encoding='utf-8')}}
    for name, image, port, uid in [('alertmanager', ALERTMANAGER_IMAGE, 9093, 65534),
                                   ('oficina-alert-receiver', RECEIVER_IMAGE, 9094, 10001)]:
        data = configs[name]
        result['items'].append(resource('ConfigMap', name, data=data))
        labels = {**OWNER, 'app.kubernetes.io/name': name}
        container = {'name': name, 'image': image, 'imagePullPolicy': 'IfNotPresent',
            'ports': [{'name': 'http', 'containerPort': port}],
            'securityContext': {'allowPrivilegeEscalation': False, 'readOnlyRootFilesystem': True, 'capabilities': {'drop': ['ALL']}},
            'resources': {'requests': {'cpu': '25m', 'memory': '32Mi'}, 'limits': {'cpu': '200m', 'memory': '128Mi'}},
            'volumeMounts': [{'name': 'config', 'mountPath': '/etc/oficina', 'readOnly': True}, {'name': 'data', 'mountPath': '/data'}],
            'readinessProbe': {'httpGet': {'path': '/-/ready' if name == 'alertmanager' else '/health', 'port': 'http'}},
            'livenessProbe': {'httpGet': {'path': '/-/healthy' if name == 'alertmanager' else '/health', 'port': 'http'}, 'initialDelaySeconds': 15}}
        if name == 'alertmanager':
            container['args'] = ['--config.file=/etc/oficina/config.yaml', '--storage.path=/data', '--cluster.listen-address=', '--data.retention=24h']
        else:
            container['command'] = ['python', '-B', '/etc/oficina/receiver.py']
            container['env'] = [{'name': 'PYTHONDONTWRITEBYTECODE', 'value': '1'}]
        result['items'].append(resource('Deployment', name, {'replicas': 1, 'strategy': {'type': 'Recreate'},
            'selector': {'matchLabels': labels}, 'template': {'metadata': {'labels': labels, 'annotations': {
                'oficina.fiap.local/config-sha': hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()}},
                'spec': {'automountServiceAccountToken': False,
                    'securityContext': {'runAsNonRoot': True, 'runAsUser': uid, 'runAsGroup': uid, 'fsGroup': uid,
                                        'seccompProfile': {'type': 'RuntimeDefault'}},
                    'containers': [container], 'volumes': [{'name': 'config', 'configMap': {'name': name}},
                                                          {'name': 'data', 'emptyDir': {'sizeLimit': '32Mi'}}]}}}, api='apps/v1'))
        result['items'].append(resource('Service', name, {'type': 'ClusterIP', 'selector': labels,
            'ports': [{'name': 'http', 'port': port, 'targetPort': 'http'}]}))
    prometheus = next(item for item in result['items'] if item['kind'] == 'ConfigMap' and item['metadata']['name'] == 'prometheus')
    config = json.loads(prometheus['data']['prometheus.yaml'])
    config['alerting'] = {'alertmanagers': [{'static_configs': [{'targets': ['alertmanager:9093']}]}]}
    prometheus['data']['prometheus.yaml'] = json.dumps(config)
    deployment = next(item for item in result['items'] if item['kind'] == 'Deployment' and item['metadata']['name'] == 'prometheus')
    deployment['spec']['template']['metadata']['annotations']['oficina.fiap.local/config-sha'] = hashlib.sha256(
        json.dumps(prometheus['data'], sort_keys=True).encode()).hexdigest()
    return result
