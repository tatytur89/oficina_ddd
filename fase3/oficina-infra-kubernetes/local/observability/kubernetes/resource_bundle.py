"""Add verified kubelet resource scrapes and a separate infrastructure dashboard."""
import hashlib
import json
from pathlib import Path

from metrics import NS, resource
from telemetry_bundle import bundle as telemetry_bundle

NODES = ['oficina-local-fase3-control-plane', 'oficina-local-fase3-worker']
TRUST = 'oficina-kubelet-trust'
ROLE = 'oficina-kubelet-metrics'
METRICS = ('node_cpu_usage_seconds_total|node_memory_working_set_bytes|'
           'pod_cpu_usage_seconds_total|pod_memory_working_set_bytes|'
           'container_cpu_usage_seconds_total|container_memory_working_set_bytes|resource_scrape_error')


def bundle(certificates=None):
    result = telemetry_bundle()
    if certificates is None:
        certificates = {name + '.crt': '' for name in NODES}
    if set(certificates) != {name + '.crt' for name in NODES}:
        raise ValueError('Only the two owned kubelet trust files are accepted')
    result['items'] += [resource('ConfigMap', TRUST, data=certificates),
        resource('ClusterRole', ROLE, namespace=None, api='rbac.authorization.k8s.io/v1', rules=[
            {'apiGroups': [''], 'resources': ['nodes'], 'verbs': ['get', 'list', 'watch']},
            {'apiGroups': [''], 'resources': ['nodes/metrics'], 'resourceNames': NODES, 'verbs': ['get']}]),
        resource('ClusterRoleBinding', ROLE, namespace=None, api='rbac.authorization.k8s.io/v1',
            roleRef={'apiGroup': 'rbac.authorization.k8s.io', 'kind': 'ClusterRole', 'name': ROLE},
            subjects=[{'kind': 'ServiceAccount', 'name': 'prometheus', 'namespace': NS}])]
    prometheus = next(x for x in result['items'] if x['kind'] == 'ConfigMap' and x['metadata']['name'] == 'prometheus')
    configuration = json.loads(prometheus['data']['prometheus.yaml'])
    for name in NODES:
        configuration['scrape_configs'].append({
            'job_name': 'oficina-kubelet-' + name, 'scheme': 'https', 'metrics_path': '/metrics/resource',
            'authorization': {'type': 'Bearer', 'credentials_file': '/var/run/secrets/kubernetes.io/serviceaccount/token'},
            'tls_config': {'ca_file': '/etc/kubelet-trust/' + name + '.crt', 'server_name': name},
            'kubernetes_sd_configs': [{'role': 'node'}],
            'relabel_configs': [
                {'source_labels': ['__meta_kubernetes_node_name'], 'regex': name, 'action': 'keep'},
                {'source_labels': ['__meta_kubernetes_node_address_InternalIP'], 'regex': '([0-9.]+)',
                 'target_label': '__address__', 'replacement': '$1:10250'},
                {'source_labels': ['__meta_kubernetes_node_name'], 'target_label': 'node'},
                {'target_label': 'job', 'replacement': 'oficina-kubelet'},
                {'target_label': 'platform', 'replacement': 'kubernetes'},
                {'target_label': 'environment', 'replacement': 'local'}],
            'metric_relabel_configs': [{'source_labels': ['__name__'], 'regex': METRICS, 'action': 'keep'}]})
    prometheus['data']['prometheus.yaml'] = json.dumps(configuration)
    grafana = next(x for x in result['items'] if x['kind'] == 'ConfigMap' and x['metadata']['name'] == 'grafana')
    grafana['data']['resources.json'] = (Path(__file__).parent / 'dashboards/oficina-kubernetes-recursos.json').read_text(encoding='utf-8')
    for name, data in [('prometheus', prometheus['data']), ('grafana', grafana['data'])]:
        deployment = next(x for x in result['items'] if x['kind'] == 'Deployment' and x['metadata']['name'] == name)
        template = deployment['spec']['template']
        template['metadata']['annotations']['oficina.fiap.local/config-sha'] = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        container = template['spec']['containers'][0]
        if name == 'prometheus':
            template['metadata']['annotations']['oficina.fiap.local/trust-sha'] = hashlib.sha256(json.dumps(certificates, sort_keys=True).encode()).hexdigest()
            template['spec']['volumes'].append({'name': 'kubelet-trust', 'configMap': {'name': TRUST}})
            container['volumeMounts'].append({'name': 'kubelet-trust', 'mountPath': '/etc/kubelet-trust', 'readOnly': True})
        else:
            container['volumeMounts'].append({'name': 'config', 'subPath': 'resources.json',
                'mountPath': '/var/lib/grafana/dashboards/resources.json', 'readOnly': True})
    return result
