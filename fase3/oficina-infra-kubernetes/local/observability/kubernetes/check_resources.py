"""Validate live kubelet TLS, node/pod/container resource metrics and dashboard."""
import argparse
import json
import math
from pathlib import Path
import subprocess
import urllib.parse

import yaml

from check_metrics import forward, read
from check_telemetry import retry
from metrics import CONTEXT, NS, verify_cluster
from resource_bundle import NODES

HERE = Path(__file__).parent


def validate_permissions(kube):
    subject = 'system:serviceaccount:' + NS + ':prometheus'
    checks = [(['get', 'nodes/' + node, '--subresource=metrics'], 'yes') for node in NODES]
    checks += [(['get', 'nodes/foreign-node', '--subresource=metrics'], 'no'),
               (['get', 'nodes', '--subresource=proxy'], 'no'),
               (['get', 'secrets', '--all-namespaces'], 'no'),
               (['create', 'pods', '--subresource=exec', '-n', 'oficina-fase3'], 'no')]
    for arguments, expected in checks:
        result = subprocess.run(kube + ['auth', 'can-i', *arguments, '--as=' + subject],
                                capture_output=True, text=True, encoding='utf-8', timeout=20)
        if result.returncode not in (0, 1) or result.stdout.strip() != expected:
            raise ValueError('Live Prometheus permissions differ from the least-privilege contract')


def validate_nodes(series, positive=False):
    if len(series) != len(NODES) or {s['metric'].get('node') for s in series} != set(NODES):
        raise ValueError('Expected exactly one resource series for each owned node')
    if not all(math.isfinite(float(s['value'][1])) and
               (float(s['value'][1]) > 0 if positive else float(s['value'][1]) >= 0) for s in series):
        raise ValueError('Node resource samples are invalid')


def check(kube, prometheus, grafana):
    def query(expression):
        result = read(prometheus + '/api/v1/query?' + urllib.parse.urlencode({'query': expression}))
        if result.get('status') != 'success':
            raise ValueError('Resource query failed')
        return result['data']['result']
    up = query('up{job="oficina-kubelet"}')
    validate_nodes(up)
    if any(float(s['value'][1]) != 1 for s in up):
        raise ValueError('A kubelet scrape is unavailable')
    jobs = yaml.safe_load(read(prometheus + '/api/v1/status/config')['data']['yaml'])['scrape_configs']
    for node in NODES:
        job = next((j for j in jobs if j['job_name'] == 'oficina-kubelet-' + node), {})
        tls = job.get('tls_config', {})
        if (job.get('scheme') != 'https' or job.get('metrics_path') != '/metrics/resource'
                or tls.get('insecure_skip_verify', False) or tls.get('server_name') != node
                or tls.get('ca_file') != '/etc/kubelet-trust/' + node + '.crt'
                or job.get('authorization', {}).get('credentials_file') != '/var/run/secrets/kubernetes.io/serviceaccount/token'):
            raise ValueError('Live kubelet TLS or authentication configuration differs from the contract')
    validate_nodes(query('rate(node_cpu_usage_seconds_total{job="oficina-kubelet"}[1m])'))
    validate_nodes(query('node_memory_working_set_bytes{job="oficina-kubelet"}'), positive=True)
    errors = query('resource_scrape_error{job="oficina-kubelet"}')
    validate_nodes(errors)
    if any(float(s['value'][1]) != 0 for s in errors):
        raise ValueError('Kubelet reports incomplete resource collection')
    age = query('time() - timestamp(node_memory_working_set_bytes{job="oficina-kubelet"})')
    validate_nodes(age)
    if any(float(s['value'][1]) > 90 for s in age):
        raise ValueError('Node resource samples are stale')

    pods = json.loads(subprocess.check_output(kube + ['get', 'pods', '--all-namespaces', '-o', 'json'],
                                            encoding='utf-8', timeout=30))['items']
    ready = [p for p in pods if p['metadata']['namespace'].startswith('oficina-')
             and not p['metadata'].get('deletionTimestamp') and p.get('status', {}).get('phase') == 'Running'
             and any(c['type'] == 'Ready' and c['status'] == 'True' for c in p['status'].get('conditions', []))]
    expected_pods = {(p['metadata']['namespace'], p['metadata']['name']) for p in ready}
    expected_containers = {(p['metadata']['namespace'], p['metadata']['name'], c['name']) for p in ready for c in p['spec']['containers']}
    if not expected_pods or not any(ns == 'oficina-fase3' for ns, _ in expected_pods):
        raise ValueError('No Ready application pods found')
    for metric, expected, keys in [
        ('pod_cpu_usage_seconds_total', expected_pods, ['namespace', 'pod']),
        ('pod_memory_working_set_bytes', expected_pods, ['namespace', 'pod']),
        ('container_cpu_usage_seconds_total', expected_containers, ['namespace', 'pod', 'container']),
        ('container_memory_working_set_bytes', expected_containers, ['namespace', 'pod', 'container'])]:
        expression = 'rate(' + metric + '{job="oficina-kubelet"}[1m])' if 'cpu' in metric else metric + '{job="oficina-kubelet"}'
        values = query(expression)
        available = {tuple(s['metric'].get(k) for k in keys) for s in values
                     if math.isfinite(float(s['value'][1])) and float(s['value'][1]) >= 0}
        if not expected <= available:
            raise ValueError('CPU/memory metrics missing for a Ready phase-3 pod or container')
    wanted = json.loads((HERE / 'dashboards/oficina-kubernetes-recursos.json').read_text(encoding='utf-8'))
    live = read(grafana + '/api/dashboards/uid/oficina-kubernetes-recursos')['dashboard']
    if live['panels'] != wanted['panels']:
        raise ValueError('Live infrastructure dashboard differs from source')
    expressions = [t['expr'] for p in live['panels'] for t in p.get('targets', []) if t.get('expr')]
    for expression in expressions:
        values = query(expression)
        if not values or any(not math.isfinite(float(s['value'][1])) for s in values):
            raise ValueError('Infrastructure panel has no finite live data')
    return {'nodes_up': len(up), 'tls_verified': True, 'node_cpu_unit': 'cores', 'memory_unit': 'bytes',
            'ready_phase3_pods_checked': len(expected_pods), 'containers_checked': len(expected_containers),
            'resource_panels': len(live['panels']), 'queries_passed': len(expressions), 'kubelet_scrape_errors': 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kubeconfig', type=Path, required=True)
    parser.add_argument('--context', choices=[CONTEXT], required=True)
    parser.add_argument('--timeout', type=int, default=120)
    args = parser.parse_args()
    if not 1 <= args.timeout <= 180:
        parser.error('Use timeout 1..180 seconds')
    path = args.kubeconfig.resolve(strict=True)
    kube = ['kubectl', '--kubeconfig', str(path), '--context', args.context]
    verify_cluster(kube, path)
    validate_permissions(kube)
    with forward(kube, 'prometheus', 9090) as prometheus, forward(kube, 'grafana', 3000) as grafana:
        result = retry(lambda: check(kube, prometheus, grafana), args.timeout)
        result['rbac_verified'] = True
        print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
