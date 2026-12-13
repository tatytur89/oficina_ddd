"""Render secret-free cloud manifests offline. This module never invokes deployment tools."""
import argparse
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
KEYS = {'environment', 'aws_region', 'aws_account_id', 'image', 'commit_sha', 'database', 'jwks_uri'}
SECRET_KEYS = ('SPRING_DATASOURCE_USERNAME', 'SPRING_DATASOURCE_PASSWORD', 'ADMIN_USER', 'ADMIN_PASSWORD', 'JWT_SECRET')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def render(config):
    require(isinstance(config, dict) and set(config) == KEYS, 'Cloud configuration must contain only the documented nonsecret keys')
    require(all(isinstance(config[k], str) for k in KEYS - {'database'}), 'Cloud configuration scalar values must be strings')
    environment = config['environment']
    require(environment in {'dev', 'prod'}, 'Environment must be dev or prod')
    region, account = config['aws_region'], config['aws_account_id']
    require(re.fullmatch(r'[a-z]{2}(?:-gov)?-[a-z]+-[0-9]', region), 'Invalid AWS region')
    require(re.fullmatch(r'[0-9]{12}', account), 'Invalid AWS account ID')
    require(re.fullmatch(r'[a-f0-9]{40}', config['commit_sha']), 'Commit must be a complete lowercase Git SHA')
    image_prefix = re.escape(account + '.dkr.ecr.' + region + '.amazonaws.com/')
    require(re.fullmatch(image_prefix + r'[a-z0-9]+(?:[._/-][a-z0-9]+)*@sha256:[a-f0-9]{64}', config['image']),
            'Image must be an immutable ECR digest in the selected AWS account and region')
    database = config['database']
    require(isinstance(database, dict) and set(database) == {'host', 'name', 'ca_config_map'}
            and all(isinstance(value, str) for value in database.values()), 'Database accepts only host, name and existing public CA ConfigMap')
    require(re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.' + re.escape(region) + r'\.rds\.amazonaws\.com', database['host'])
            and len(database['host']) <= 253 and '..' not in database['host'], 'Database must use an RDS hostname in the selected region')
    require(re.fullmatch(r'[a-zA-Z_][a-zA-Z0-9_]{0,62}', database['name']), 'Invalid database name')
    require(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', database['ca_config_map']), 'Invalid public CA ConfigMap name')
    uri = urlsplit(config['jwks_uri'])
    require(uri.scheme == 'https' and uri.username is None and uri.password is None and uri.port in (None, 443)
            and uri.query == '' and uri.fragment == '' and uri.path == '/.well-known/jwks.json'
            and re.fullmatch(r'[a-z0-9]+\.execute-api\.' + re.escape(region) + r'\.amazonaws\.com', uri.hostname or ''),
            'JWKS must be the explicit same-region HTTPS API Gateway default-stage endpoint')
    namespace = 'oficina-' + environment
    labels = {'app.kubernetes.io/name': 'oficina-api', 'app.kubernetes.io/part-of': 'oficina-ddd',
              'oficina.fiap.cloud/environment': environment}
    def resource(kind, name, spec=None, api='v1', **fields):
        item = {'apiVersion': api, 'kind': kind, 'metadata': {'name': name, 'namespace': namespace, 'labels': dict(labels)}}
        if spec is not None: item['spec'] = spec
        item.update(fields)
        return item
    data = {
        'SPRING_PROFILES_ACTIVE': 'aws', 'APP_ENVIRONMENT': environment,
        'SPRING_DATASOURCE_URL': 'jdbc:postgresql://' + database['host'] + ':5432/' + database['name']
            + '?sslmode=verify-full&sslrootcert=/etc/oficina/ca/root.crt',
        'SPRING_JPA_HIBERNATE_DDL_AUTO': 'validate', 'MANAGEMENT_SERVER_PORT': '9090',
        'CLIENT_AUTH_ENABLED': 'true', 'CLIENT_AUTH_ISSUER': 'urn:oficina:auth:' + ('homologacao' if environment == 'dev' else 'producao'),
        'CLIENT_AUTH_JWKS_URI': config['jwks_uri'], 'APP_NOTIFICATIONS_EMAIL_ENABLED': 'false',
        'OTEL_TRACES_ENABLED': 'false', 'JAVA_TOOL_OPTIONS': '-Duser.timezone=UTC'}
    deployment = json.loads((ROOT / 'k8s/fase3/deployment.yaml').read_text(encoding='utf-8-sig'))
    deployment['metadata'] = resource('Deployment', 'oficina-api')['metadata']
    deployment['spec']['replicas'] = 2
    deployment['spec']['selector']['matchLabels'] = dict(labels)
    template = deployment['spec']['template']
    template['metadata'] = {'labels': dict(labels), 'annotations': {
        'oficina.fiap.cloud/config-sha256': hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest(),
        'oficina.fiap.cloud/commit-sha': config['commit_sha'], 'oficina.fiap.cloud/image': config['image']}}
    pod = template['spec']
    pod['serviceAccountName'] = 'oficina-api'
    pod['securityContext']['seccompProfile'] = {'type': 'RuntimeDefault'}
    api = pod['containers'][0]
    api['image'], api['imagePullPolicy'] = config['image'], 'IfNotPresent'
    api['envFrom'] = [{'configMapRef': {'name': 'api-cloud'}}]
    api['env'] = [{'name': key, 'valueFrom': {'secretKeyRef': {'name': 'api-runtime', 'key': key}}} for key in SECRET_KEYS]
    for probe in ('startupProbe', 'livenessProbe', 'readinessProbe'):
        api[probe]['httpGet']['port'] = 'management'
    api['volumeMounts'].append({'name': 'database-ca', 'mountPath': '/etc/oficina/ca', 'readOnly': True})
    pod['volumes'].append({'name': 'database-ca', 'configMap': {'name': database['ca_config_map'],
        'items': [{'key': 'root.crt', 'path': 'root.crt'}]}})
    service = resource('Service', 'oficina-api', {'type': 'ClusterIP', 'selector': dict(labels), 'ports': [
        {'name': 'http', 'port': 8080, 'targetPort': 'http'}, {'name': 'management', 'port': 9090, 'targetPort': 'management'}]})
    hpa = resource('HorizontalPodAutoscaler', 'oficina-api', {'scaleTargetRef': {
        'apiVersion': 'apps/v1', 'kind': 'Deployment', 'name': 'oficina-api'}, 'minReplicas': 2, 'maxReplicas': 5,
        'metrics': [{'type': 'Resource', 'resource': {'name': 'cpu', 'target': {'type': 'Utilization', 'averageUtilization': 70}}}]}, api='autoscaling/v2')
    return {'apiVersion': 'v1', 'kind': 'List', 'items': [resource('ConfigMap', 'api-cloud', data=data),
        resource('ServiceAccount', 'oficina-api', automountServiceAccountToken=False), deployment, service, hpa]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True, type=Path)
    args = parser.parse_args()
    require(args.config.is_file() and args.config.stat().st_size <= 16384, 'Invalid nonsecret cloud configuration file')
    print(json.dumps(render(json.loads(args.config.read_text(encoding='utf-8-sig'))), indent=2))


if __name__ == '__main__':
    main()
