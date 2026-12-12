"""Private Auth, PostgreSQL statistics and gateway telemetry; no credentials in render."""
import copy
import hashlib
import json

import yaml

from metrics import NS, ROOT, resource
from resource_bundle import bundle as resource_bundle
from telemetry import log_config

MONITOR_SECRET = 'oficina-postgres-monitor'
AUTH_CONFIG = 'oficina-auth-log-collector'
MARKER = 'oficina.fiap.local/components-sha'


def auth_log_config():
    config = log_config()
    config['receivers']['filelog']['include'] = ['/var/log/oficina/auth.json']
    for attribute in config['processors']['resource/api-logs']['attributes']:
        if attribute['key'] == 'service.name':
            attribute['value'] = 'oficina-auth'
    return config


def auth_patch():
    image = yaml.safe_load((ROOT / 'docker-compose.yaml').read_text(encoding='utf-8'))['services']['otel-collector']['image']
    sidecar = {'name': 'auth-log-collector', 'image': image, 'imagePullPolicy': 'IfNotPresent',
        'args': ['--config=/etc/oficina/config.yaml'],
        'env': [{'name': 'POD_NAME', 'valueFrom': {'fieldRef': {'fieldPath': 'metadata.name'}}}],
        'securityContext': {'runAsNonRoot': True, 'runAsUser': 10001, 'runAsGroup': 1001,
            'readOnlyRootFilesystem': True, 'allowPrivilegeEscalation': False, 'capabilities': {'drop': ['ALL']},
            'seccompProfile': {'type': 'RuntimeDefault'}},
        'resources': {'requests': {'cpu': '25m', 'memory': '64Mi'}, 'limits': {'cpu': '200m', 'memory': '128Mi'}},
        'ports': [{'name': 'auth-log-health', 'containerPort': 13133}],
        'readinessProbe': {'httpGet': {'path': '/', 'port': 'auth-log-health'}},
        'livenessProbe': {'httpGet': {'path': '/', 'port': 'auth-log-health'}, 'initialDelaySeconds': 15},
        'volumeMounts': [{'name': 'auth-logs', 'mountPath': '/var/log/oficina', 'readOnly': True},
            {'name': 'auth-offsets', 'mountPath': '/var/lib/otelcol'},
            {'name': 'auth-log-config', 'mountPath': '/etc/oficina', 'readOnly': True}]}
    pod = {'containers': [{'name': 'auth', 'ports': [{'name': 'auth-metrics', 'containerPort': 9091}],
        'env': [{'name': 'AUTH_METRICS_BIND', 'value': '0.0.0.0'}, {'name': 'AUTH_METRICS_PORT', 'value': '9091'},
            {'name': 'AUTH_OTLP_TRACES_ENDPOINT', 'value': f'http://otel-collector.{NS}.svc.cluster.local:4318/v1/traces'},
            {'name': 'LOGGING_FILE_NAME', 'value': '/var/log/oficina/auth.json'}],
        'volumeMounts': [{'name': 'auth-logs', 'mountPath': '/var/log/oficina'}]}, sidecar],
        'volumes': [{'name': 'auth-logs', 'emptyDir': {'sizeLimit': '64Mi'}},
            {'name': 'auth-offsets', 'emptyDir': {'sizeLimit': '32Mi'}},
            {'name': 'auth-log-config', 'configMap': {'name': AUTH_CONFIG}}]}
    sha = hashlib.sha256(json.dumps({'pod': pod, 'config': auth_log_config()}, sort_keys=True).encode()).hexdigest()
    return {'spec': {'template': {'metadata': {'annotations': {MARKER: sha}}, 'spec': pod}}}


def dashboard():
    definitions = [
        ('Coleta Auth e gateway', 'up{job=~"oficina-auth|oficina-gateway"}', 'short'),
        ('Auth - resultados HTTP', 'sum by (route, outcome) (auth_http_requests_total{job="oficina-auth"})', 'short'),
        ('Auth - latencia media', 'sum(auth_http_request_duration_seconds_sum{job="oficina-auth"}) / clamp_min(sum(auth_http_request_duration_seconds_count{job="oficina-auth"}), 1)', 's'),
        ('Auth - consultas DB', 'sum(auth_db_lookup_duration_seconds_count{job="oficina-auth"})', 'short'),
        ('Auth - falhas DB', 'sum(auth_db_lookup_errors_total{job="oficina-auth"})', 'short'),
        ('Gateway - requisicoes', 'sum by (code) (traefik_entrypoint_requests_total{job="oficina-gateway",entrypoint="web"})', 'short'),
        ('Gateway - latencia media', 'sum(traefik_entrypoint_request_duration_seconds_sum{job="oficina-gateway",entrypoint="web"}) / clamp_min(sum(traefik_entrypoint_request_duration_seconds_count{job="oficina-gateway",entrypoint="web"}), 1)', 's'),
        ('PostgreSQL - coleta do receiver', 'up{job="oficina-postgres"}', 'short'),
        ('PostgreSQL - tamanho', 'max(postgresql_db_size_bytes{job="oficina-postgres"})', 'bytes'),
        ('PostgreSQL - backends', 'max(postgresql_backends{job="oficina-postgres"})', 'short'),
        ('PostgreSQL - commits', 'max(postgresql_commits_total{job="oficina-postgres"})', 'short'),
        ('PostgreSQL - rollbacks', 'max(postgresql_rollbacks_total{job="oficina-postgres"})', 'short')]
    return {'uid': 'oficina-componentes', 'title': 'Oficina - Auth, banco e gateway', 'schemaVersion': 39,
        'version': 1, 'editable': False, 'refresh': '5s', 'time': {'from': 'now-30m', 'to': 'now'},
        'description': 'Contadores por processo; medias desde o startup. PostgreSQL usa estatisticas sem SQL, planos ou dados de clientes. UP do receiver nao substitui disponibilidade SQL: conferir series do banco.',
        'panels': [{'id': i + 1, 'title': title, 'type': 'timeseries', 'datasource': {'type': 'prometheus', 'uid': 'prometheus'},
            'gridPos': {'x': i % 2 * 12, 'y': i // 2 * 8, 'w': 12, 'h': 8},
            'fieldConfig': {'defaults': {'unit': unit, 'min': 0}},
            'targets': [{'refId': 'A', 'expr': expression, 'legendFormat': '{{route}} {{outcome}} {{code}}'}]}
            for i, (title, expression, unit) in enumerate(definitions)]}


def bundle(certificates=None):
    result = resource_bundle(certificates)
    items = result['items']
    collector = next(x for x in items if x['kind'] == 'ConfigMap' and x['metadata']['name'] == 'otel-collector')
    config = json.loads(collector['data']['config.yaml'])
    config['receivers']['postgresql'] = {'endpoint': 'postgres.oficina-db-test-fase3.svc.cluster.local:5432',
        'username': '${env:DB_MONITOR_USER}', 'password': '${env:DB_MONITOR_PASSWORD}',
        'connect_database': 'oficina_db', 'databases': ['oficina_db'], 'collection_interval': '10s',
        'timeout': '5s', 'tls': {'insecure': True},
        'events': {name: {'enabled': False} for name in ['db.server.query_sample', 'db.server.top_query', 'db.server.query_plan']}}
    config['exporters']['prometheus/sql'] = {'endpoint': '0.0.0.0:9464', 'metric_expiration': '30s',
                                            'resource_constant_labels': {'included': ['postgresql.database.name']}}
    config['service']['pipelines']['metrics/postgresql'] = {'receivers': ['postgresql'],
        'processors': ['memory_limiter', 'resource/local', 'batch'], 'exporters': ['prometheus/sql']}
    collector['data']['config.yaml'] = json.dumps(config)
    deployment = next(x for x in items if x['kind'] == 'Deployment' and x['metadata']['name'] == 'otel-collector')
    template = deployment['spec']['template']
    template['metadata']['annotations']['oficina.fiap.local/config-sha'] = hashlib.sha256(json.dumps(collector['data'], sort_keys=True).encode()).hexdigest()
    container = template['spec']['containers'][0]
    container['env'] = [{'name': name, 'valueFrom': {'secretKeyRef': {'name': MONITOR_SECRET, 'key': name}}}
                        for name in ['DB_MONITOR_USER', 'DB_MONITOR_PASSWORD']]
    container['ports'].append({'name': 'db-metrics', 'containerPort': 9464})
    service = next(x for x in items if x['kind'] == 'Service' and x['metadata']['name'] == 'otel-collector')
    service['spec']['ports'].append({'name': 'db-metrics', 'port': 9464, 'targetPort': 'db-metrics'})
    items += [resource('ConfigMap', AUTH_CONFIG, namespace='oficina-fase3', data={'config.yaml': json.dumps(auth_log_config())}),
        resource('Service', 'oficina-auth-metrics', namespace='oficina-fase3', spec={'type': 'ClusterIP',
            'selector': {'app': 'oficina-auth'}, 'ports': [{'name': 'metrics', 'port': 9091, 'targetPort': 'auth-metrics'}]})]
    prometheus = next(x for x in items if x['kind'] == 'ConfigMap' and x['metadata']['name'] == 'prometheus')
    prometheus_config = json.loads(prometheus['data']['prometheus.yaml'])
    auth_job = copy.deepcopy(prometheus_config['scrape_configs'][0])
    auth_job['job_name'] = 'oficina-auth'
    auth_job['metrics_path'] = '/metrics'
    auth_job['relabel_configs'][0]['regex'] = 'oficina-auth'
    auth_job['relabel_configs'][1]['regex'] = 'auth-metrics'
    prometheus_config['scrape_configs'] += [auth_job,
        {'job_name': 'oficina-gateway', 'static_configs': [{'targets': ['oficina-traefik-metrics.oficina-ingress.svc.cluster.local:9100']}]},
        {'job_name': 'oficina-postgres', 'static_configs': [{'targets': [f'otel-collector.{NS}.svc.cluster.local:9464']}] }]
    prometheus['data']['prometheus.yaml'] = json.dumps(prometheus_config)
    grafana = next(x for x in items if x['kind'] == 'ConfigMap' and x['metadata']['name'] == 'grafana')
    grafana['data']['components.json'] = json.dumps(dashboard())
    for name, cm in [('prometheus', prometheus), ('grafana', grafana)]:
        template = next(x for x in items if x['kind'] == 'Deployment' and x['metadata']['name'] == name)['spec']['template']
        template['metadata']['annotations']['oficina.fiap.local/config-sha'] = hashlib.sha256(json.dumps(cm['data'], sort_keys=True).encode()).hexdigest()
        if name == 'grafana':
            template['spec']['containers'][0]['volumeMounts'].append({'name': 'config', 'subPath': 'components.json',
                'mountPath': '/var/lib/grafana/dashboards/components.json', 'readOnly': True})
    return result
