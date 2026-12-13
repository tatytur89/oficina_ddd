"""Render or deploy the metrics-only laboratory on the explicitly owned kind cluster."""
import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import tarfile
import urllib.parse

import yaml

ROOT = Path(__file__).resolve().parents[1]
NS = 'oficina-observability-fase3'
CONTEXT = 'kind-oficina-local-fase3'
OWNER = {'app.kubernetes.io/part-of': 'oficina-fase3-observability',
         'oficina.fiap.local/environment': 'fase3'}
SECRET = 'oficina-grafana-admin'


def docker_hub_repository(image):
    repository = image.split('@')[0].split(':')[0]
    return 'docker.io/' + (repository if '/' in repository else 'library/' + repository)


def verify_cluster(kube, kubeconfig):
    """Bind the selected API to the existing owner marker and Docker node identities."""
    def command(parts):
        result = subprocess.run(parts, capture_output=True, text=True, encoding='utf-8', timeout=30)
        if result.returncode:
            raise RuntimeError('Cluster ownership check failed; native output omitted')
        return result.stdout.strip()

    config = json.loads(command(kube + ['config', 'view', '--minify', '-o', 'json']))
    if any(u.get('user', {}).get('exec') or u.get('user', {}).get('auth-provider') for u in config.get('users', [])):
        raise ValueError('External credential plugins are not accepted')
    server = config['clusters'][0]['cluster']['server']
    if config.get('current-context') != CONTEXT or not re.fullmatch(r'https://127\.0\.0\.1:[0-9]+', server):
        raise ValueError('Only the selected loopback kind context is accepted')
    owner = json.loads((kubeconfig.parent / 'owner.json').read_text(encoding='utf-8-sig'))
    if (owner.get('name') != 'oficina-local-fase3' or owner.get('status') != 'ready'
            or Path(owner.get('root', '')).resolve() != kubeconfig.parent.parent):
        raise ValueError('Cluster ownership marker mismatch')
    if command(['docker', 'info', '--format', '{{.ID}}']) != owner.get('engine_id'):
        raise ValueError('Docker Engine ownership mismatch')
    ids = command(['docker', 'ps', '-aq', '--no-trunc', '--filter', 'label=io.x-k8s.kind.cluster=oficina-local-fase3']).split()
    if len(ids) != 2 or set(ids) != set(owner.get('node_ids', [])):
        raise ValueError('Owned node container identities differ')
    nodes = json.loads(command(['docker', 'inspect', *ids]))
    control = [n for n in nodes if n['Config']['Labels'].get('io.x-k8s.kind.role') == 'control-plane']
    if len(control) != 1 or not all(n['State']['Running'] for n in nodes):
        raise ValueError('Owned nodes must be running')
    bindings = control[0]['NetworkSettings']['Ports'].get('6443/tcp') or []
    if not any(b.get('HostIp') == '127.0.0.1' and b.get('HostPort') == str(urllib.parse.urlsplit(server).port) for b in bindings):
        raise ValueError('Kubeconfig does not point to the owned control-plane')
    live = json.loads(command(kube + ['get', 'nodes', '-o', 'json']))['items']
    if {n['metadata']['name'] for n in live} != {'oficina-local-fase3-control-plane', 'oficina-local-fase3-worker'}:
        raise ValueError('Unexpected cluster nodes')
    if not all(any(c['type'] == 'Ready' and c['status'] == 'True' for c in n['status']['conditions']) for n in live):
        raise ValueError('Owned nodes are not ready')
    return ids


def resource(kind, name, spec=None, namespace=NS, api='v1', **fields):
    result = {'apiVersion': api, 'kind': kind,
              'metadata': {'name': name, 'labels': OWNER.copy()}}
    if namespace:
        result['metadata']['namespace'] = namespace
    if spec is not None:
        result['spec'] = spec
    result.update(fields)
    return result


def name_cached_archive(source, destination, image):
    """Preserve the pinned OCI index and name it for CRI; change no image blobs."""
    digest = image.split('@sha256:')[1]
    canonical = docker_hub_repository(image) + '@sha256:' + digest
    with tarfile.open(source, 'r') as original, tarfile.open(destination, 'w') as output:
        pinned = original.extractfile('blobs/sha256/' + digest).read()
        if hashlib.sha256(pinned).hexdigest() != digest:
            raise ValueError('Cached image index differs from its pinned digest')
        index = json.load(original.extractfile('index.json'))
        if len(index['manifests']) != 1 or index['manifests'][0]['digest'] != 'sha256:' + digest:
            raise ValueError('Unexpected cached OCI archive root')
        index['manifests'][0].setdefault('annotations', {})['io.containerd.image.name'] = canonical
        content = json.dumps(index).encode()
        for entry in original:
            if entry.name == 'index.json':
                entry.size = len(content)
                output.addfile(entry, io.BytesIO(content))
            else:
                output.addfile(entry, original.extractfile(entry) if entry.isfile() else None)


def bundle():
    compose = yaml.safe_load((ROOT / 'docker-compose.yaml').read_text(encoding='utf-8'))
    dashboard = json.loads((ROOT / 'grafana/dashboards/oficina-operacao-local.json').read_text(encoding='utf-8'))
    dashboard['panels'] = [p for p in dashboard['panels'] if p.get('datasource', {}).get('uid') == 'prometheus']
    dashboard.update(uid='oficina-kubernetes-local', title='Oficina - Kubernetes local (metricas)',
                     id=None, version=1, tags=['oficina', 'kubernetes', 'local'])
    prometheus = {
        'global': {'scrape_interval': '5s', 'evaluation_interval': '5s'},
        'rule_files': ['/etc/prometheus/alerts.yaml'],
        'scrape_configs': [{'job_name': 'oficina-api', 'metrics_path': '/actuator/prometheus',
            'kubernetes_sd_configs': [{'role': 'pod', 'namespaces': {'names': ['oficina-fase3']}}],
            'relabel_configs': [
                {'source_labels': ['__meta_kubernetes_pod_label_app_kubernetes_io_name'], 'regex': 'oficina-api', 'action': 'keep'},
                {'source_labels': ['__meta_kubernetes_pod_container_port_name'], 'regex': 'management', 'action': 'keep'},
                {'source_labels': ['__meta_kubernetes_pod_ready'], 'regex': 'true', 'action': 'keep'},
                {'source_labels': ['__meta_kubernetes_pod_phase'], 'regex': 'Running', 'action': 'keep'},
                {'source_labels': ['__meta_kubernetes_pod_name'], 'target_label': 'pod'},
                {'target_label': 'environment', 'replacement': 'local'},
                {'target_label': 'platform', 'replacement': 'kubernetes'}]}]}
    data = {'prometheus.yaml': json.dumps(prometheus),
            'alerts.yaml': (ROOT / 'prometheus/alerts.yaml').read_text(encoding='utf-8')}
    grafana = {'dashboard.json': json.dumps(dashboard),
        'datasources.yaml': json.dumps({'apiVersion': 1, 'datasources': [{
            'name': 'Prometheus', 'uid': 'prometheus', 'type': 'prometheus', 'access': 'proxy',
            'url': 'http://prometheus:9090', 'isDefault': True, 'editable': False,
            'jsonData': {'timeInterval': '5s', 'prometheusType': 'Prometheus'}}]}),
        'dashboards.yaml': json.dumps({'apiVersion': 1, 'providers': [{
            'name': 'Oficina Kubernetes', 'type': 'file', 'disableDeletion': True, 'allowUiUpdates': False,
            'options': {'path': '/var/lib/grafana/dashboards'}}]})}
    items = [resource('Namespace', NS, namespace=None), resource('ServiceAccount', 'prometheus'),
        resource('Role', 'oficina-metrics-reader', namespace='oficina-fase3', api='rbac.authorization.k8s.io/v1',
                 rules=[{'apiGroups': [''], 'resources': ['pods'], 'verbs': ['get', 'list', 'watch']}]),
        resource('RoleBinding', 'oficina-metrics-reader', namespace='oficina-fase3', api='rbac.authorization.k8s.io/v1',
                 roleRef={'apiGroup': 'rbac.authorization.k8s.io', 'kind': 'Role', 'name': 'oficina-metrics-reader'},
                 subjects=[{'kind': 'ServiceAccount', 'name': 'prometheus', 'namespace': NS}]),
        resource('ConfigMap', 'prometheus', data=data), resource('ConfigMap', 'grafana', data=grafana)]
    for name, uid, port, config in [('prometheus', 65534, 9090, data), ('grafana', 472, 3000, grafana)]:
        mounts = ([{'name': 'config', 'mountPath': '/etc/prometheus', 'readOnly': True},
                   {'name': 'storage', 'mountPath': '/prometheus'}] if name == 'prometheus' else [
            {'name': 'config', 'mountPath': '/etc/grafana/provisioning/datasources/local.yaml', 'subPath': 'datasources.yaml', 'readOnly': True},
            {'name': 'config', 'mountPath': '/etc/grafana/provisioning/dashboards/local.yaml', 'subPath': 'dashboards.yaml', 'readOnly': True},
            {'name': 'config', 'mountPath': '/var/lib/grafana/dashboards/dashboard.json', 'subPath': 'dashboard.json', 'readOnly': True},
            {'name': 'storage', 'mountPath': '/var/lib/grafana'}])
        container = {'name': name, 'image': compose['services'][name]['image'], 'ports': [{'name': 'http', 'containerPort': port}],
            'securityContext': {'allowPrivilegeEscalation': False, 'capabilities': {'drop': ['ALL']}},
            'resources': {'requests': {'cpu': '50m', 'memory': '128Mi'}, 'limits': {'cpu': '500m', 'memory': '512Mi'}},
            'volumeMounts': mounts,
            'readinessProbe': {'httpGet': {'path': '/-/ready' if name == 'prometheus' else '/api/health', 'port': 'http'}, 'initialDelaySeconds': 5},
            'livenessProbe': {'httpGet': {'path': '/-/healthy' if name == 'prometheus' else '/api/health', 'port': 'http'}, 'initialDelaySeconds': 30}}
        if name == 'prometheus':
            container['args'] = ['--config.file=/etc/prometheus/prometheus.yaml', '--storage.tsdb.path=/prometheus',
                                 '--storage.tsdb.retention.time=24h', '--storage.tsdb.retention.size=256MB']
        else:
            env = {'GF_AUTH_ANONYMOUS_ENABLED': 'true', 'GF_AUTH_ANONYMOUS_ORG_ROLE': 'Viewer',
                'GF_AUTH_DISABLE_LOGIN_FORM': 'true', 'GF_USERS_ALLOW_SIGN_UP': 'false',
                'GF_ANALYTICS_REPORTING_ENABLED': 'false', 'GF_ANALYTICS_CHECK_FOR_UPDATES': 'false',
                'GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES': 'false', 'GF_SECURITY_ADMIN_USER': 'observability-admin'}
            container['env'] = [{'name': k, 'value': v} for k, v in env.items()] + [{
                'name': 'GF_SECURITY_ADMIN_PASSWORD', 'valueFrom': {'secretKeyRef': {'name': SECRET, 'key': 'password'}}}]
        pod = {'automountServiceAccountToken': name == 'prometheus',
            'securityContext': {'runAsNonRoot': True, 'runAsUser': uid, 'runAsGroup': uid, 'fsGroup': uid,
                                'seccompProfile': {'type': 'RuntimeDefault'}},
            'containers': [container], 'volumes': [{'name': 'config', 'configMap': {'name': name}}, {'name': 'storage', 'emptyDir': {}}]}
        if name == 'prometheus':
            pod['serviceAccountName'] = 'prometheus'
        labels = {**OWNER, 'app.kubernetes.io/name': name}
        items.append(resource('Deployment', name, {'replicas': 1, 'strategy': {'type': 'Recreate'},
            'selector': {'matchLabels': labels}, 'template': {'metadata': {'labels': labels, 'annotations': {
                'oficina.fiap.local/config-sha': hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()}}, 'spec': pod}}, api='apps/v1'))
        items.append(resource('Service', name, {'type': 'ClusterIP', 'selector': labels,
            'ports': [{'name': 'http', 'port': port, 'targetPort': 'http'}]}))
    return {'apiVersion': 'v1', 'kind': 'List', 'items': items}


def apply_bundle(manifest, kube, owned_nodes, load_cached_images=False):
    def run(parts, body=None):
        result = subprocess.run(kube + parts, input=body, capture_output=True, text=True, encoding='utf-8', timeout=200)
        if result.returncode:
            raise RuntimeError('Kubernetes step failed; command output omitted')
        return result.stdout

    # Preflight all named resources before any mutation; do not adopt foreign objects.
    for item in manifest['items'] + [resource('Secret', SECRET)]:
        meta = item['metadata']
        parts = ['get', item['kind'], meta['name'], '--ignore-not-found', '-o', 'jsonpath={.metadata}']
        if meta.get('namespace'):
            parts += ['-n', meta['namespace']]
        existing = run(parts).strip()
        if existing and any(json.loads(existing).get('labels', {}).get(k) != v for k, v in OWNER.items()):
            raise ValueError('An existing object has different ownership; refusing adoption')
        if existing and item['kind'] == 'Secret':
            shape = run(['get', 'secret', SECRET, '-n', NS, '-o', 'go-template={{.type}}|{{len .data.password}}']).strip()
            kind, _, length = shape.partition('|')
            if kind != 'Opaque' or not length.isdigit() or int(length) < 32:
                raise ValueError('Existing Grafana Secret does not have the expected shape')
    if load_cached_images:
        images = [x['spec']['template']['spec']['containers'][0]['image'] for x in manifest['items'] if x['kind'] == 'Deployment']
        # Single-platform import avoids Docker Desktop OCI indexes referencing uncached platforms.
        for image in images:
            with tempfile.TemporaryDirectory(prefix='oficina-metrics-image-') as temporary:
                archive = Path(temporary) / 'image.tar'
                result = subprocess.run(['docker', 'image', 'save', '--output', str(archive), image],
                                        capture_output=True, timeout=180)
                if result.returncode:
                    raise RuntimeError('Pinned image is not cached for linux/amd64')
                named = Path(temporary) / 'named.tar'
                name_cached_archive(archive, named, image)
                for node in owned_nodes:
                    with named.open('rb') as stream:
                        result = subprocess.run(['docker', 'exec', '-i', node, 'ctr', '--namespace=k8s.io', 'images',
                            'import', '--platform=linux/amd64', '--base-name',
                            docker_hub_repository(image), '--digests', '-'],
                            stdin=stream, capture_output=True, timeout=180)
                    if result.returncode:
                        raise RuntimeError('Cached image import into owned node failed')
    run(['apply', '-f', '-'], json.dumps(manifest))
    existing = run(['get', 'secret', SECRET, '-n', NS, '--ignore-not-found', '-o', 'name']).strip()
    if not existing:
        secret = resource('Secret', SECRET, type='Opaque', data={
            'password': base64.b64encode(secrets.token_urlsafe(48).encode()).decode()})
        run(['create', '-f', '-'], json.dumps(secret))
    for name in ['prometheus', 'grafana']:
        run(['rollout', 'status', 'deployment/' + name, '-n', NS, '--timeout=180s'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--render', action='store_true', help='Print only secret-free resources; no cluster access')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--load-cached-images', action='store_true',
                        help='Import already cached pinned linux/amd64 images into the verified kind nodes')
    parser.add_argument('--kubeconfig', type=Path)
    parser.add_argument('--context', choices=[CONTEXT])
    args = parser.parse_args()
    if args.render == args.apply:
        parser.error('Choose exactly one of --render or --apply')
    manifest = bundle()
    if args.render:
        if args.load_cached_images:
            parser.error('Cached image loading requires --apply')
        print(json.dumps(manifest, indent=2))
        return
    if not args.kubeconfig or not args.context:
        parser.error('Apply requires explicit --kubeconfig and --context')
    kubeconfig = args.kubeconfig.resolve(strict=True)
    kube = ['kubectl', '--kubeconfig', str(kubeconfig), '--context', args.context]
    owned_nodes = verify_cluster(kube, kubeconfig)

    apply_bundle(manifest, kube, owned_nodes, args.load_cached_images)
    print('Metrics laboratory ready. ClusterIP only; use explicit loopback port-forwards. Secret preserved on reapply.')



if __name__ == '__main__':
    main()
