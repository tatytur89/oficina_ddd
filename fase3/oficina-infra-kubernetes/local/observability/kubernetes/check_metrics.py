"""Check live per-pod metrics and the metrics-only dashboard; close owned port-forwards."""
import argparse
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import time
import urllib.parse
import urllib.request

from metrics import NS, CONTEXT, bundle, verify_cluster


def read(url):
    with urllib.request.urlopen(url, timeout=5) as response:
        return json.load(response)


@contextmanager
def forward(kube, name, remote, namespace=NS):
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    flags = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
    child = subprocess.Popen(kube + ['-n', namespace, 'port-forward', '--address=127.0.0.1',
        'service/' + name, f'{port}:{remote}'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **flags)
    try:
        yield 'http://127.0.0.1:' + str(port)
    finally:
        child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)


def check(kube, prometheus, grafana, full_telemetry=False):
    pods = json.loads(subprocess.check_output(kube + ['get', 'pods', '-n', 'oficina-fase3',
        '-l', 'app.kubernetes.io/name=oficina-api', '-o', 'json'], text=True, encoding='utf-8', timeout=30))['items']
    expected = {p['metadata']['name'] for p in pods if not p['metadata'].get('deletionTimestamp')
        and p.get('status', {}).get('phase') == 'Running'
        and any(c['type'] == 'Ready' and c['status'] == 'True' for c in p['status'].get('conditions', []))}
    if len(expected) < 2:
        raise ValueError('At least two ready API replicas are required')

    def query(expression):
        result = read(prometheus + '/api/v1/query?' + urllib.parse.urlencode({'query': expression}))
        if result.get('status') != 'success':
            raise ValueError('Prometheus query failed')
        return result['data']['result']

    up = query('up{job="oficina-api"}')
    if len(up) != len(expected) or {s['metric'].get('pod') for s in up} != expected or not all(float(s['value'][1]) == 1 for s in up):
        raise ValueError('Scraped replicas differ from ready Kubernetes pods')
    availability = query('oficina_observabilidade_consulta_sucesso{job="oficina-api"}')
    if len(availability) != len(expected) or {s['metric'].get('pod') for s in availability} != expected or not all(float(s['value'][1]) == 1 for s in availability):
        raise ValueError('SQL metrics unavailable on a replica')
    for metric in ['oficina_os_tempo_status_os_seconds', 'oficina_os_tempo_status_os_amostras', 'oficina_os_tempo_status_janela_dias']:
        values = query(metric + '{job="oficina-api"}')
        if {s['metric'].get('pod') for s in values} != expected or not all(
                math.isfinite(float(s['value'][1])) and float(s['value'][1]) >= 0 for s in values):
            raise ValueError('Business gauges missing or invalid on a replica')
    window = query('oficina_os_tempo_status_janela_dias{job="oficina-api"}')
    if len(window) != len(expected) or len({s['value'][1] for s in window}) != 1 or not all(1 <= float(s['value'][1]) <= 365 for s in window):
        raise ValueError('Observation windows differ across replicas')
    if read(grafana + '/api/health').get('database') != 'ok':
        raise ValueError('Grafana is unavailable')
    live = read(grafana + '/api/dashboards/uid/oficina-kubernetes-local')['dashboard']
    resources = bundle()
    if full_telemetry:
        from telemetry_bundle import bundle as full_bundle
        resources = full_bundle()
    source = next(x for x in resources['items'] if x['kind'] == 'ConfigMap' and x['metadata']['name'] == 'grafana')
    wanted = json.loads(source['data']['dashboard.json'])
    if live['panels'] != wanted['panels']:
        raise ValueError('Live dashboard panels differ from the versioned source')
    expressions = [t['expr'] for p in live['panels'] if p.get('datasource', {}).get('uid') == 'prometheus'
                   for t in p.get('targets', []) if t.get('expr')]
    for expression in expressions:
        query(expression)  # Empty results are valid for inactive alerts or absent events.
    rules = read(prometheus + '/api/v1/rules')['data']['groups']
    alerts = [r for g in rules for r in g['rules'] if r['type'] == 'alerting']
    if len(alerts) != 5 or any(r.get('health') != 'ok' or r.get('lastError') for r in alerts):
        raise ValueError('Alert rules are missing or unhealthy')
    return {'platform': 'kubernetes', 'ready_api_pods': sorted(expected), 'targets_up': len(up),
            'panels': len(live['panels']), 'queries_passed': len(expressions),
            'window_days': float(window[0]['value'][1]), 'healthy_alert_rules': len(alerts),
            'logs_traces': 'Checked separately' if full_telemetry else 'Not deployed by this metrics-only laboratory'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kubeconfig', type=Path, required=True)
    parser.add_argument('--context', choices=[CONTEXT], required=True)
    parser.add_argument('--timeout', type=int, default=90)
    parser.add_argument('--full-telemetry', action='store_true', help='Expect the full 18-panel telemetry dashboard')
    args = parser.parse_args()
    if not 1 <= args.timeout <= 180:
        parser.error('Use a timeout between 1 and 180 seconds')
    path = args.kubeconfig.resolve(strict=True)
    kube = ['kubectl', '--kubeconfig', str(path), '--context', args.context]
    verify_cluster(kube, path)
    with forward(kube, 'prometheus', 9090) as prometheus, forward(kube, 'grafana', 3000) as grafana:
        deadline = time.monotonic() + args.timeout
        while True:
            try:
                evidence = check(kube, prometheus, grafana, args.full_telemetry)
                print(json.dumps(evidence, indent=2))
                break
            except (ValueError, KeyError, OSError) as failure:
                if time.monotonic() >= deadline:
                    detail = str(failure) if type(failure) is ValueError else type(failure).__name__
                    raise RuntimeError('Runtime metrics timeout; owned forwards closed. Last check: ' + detail) from None
                time.sleep(2)


if __name__ == '__main__':
    main()
