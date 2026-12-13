"""Exercise unchanged rules in an isolated canary and verify local webhook recovery."""
import argparse
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import subprocess
import time
import urllib.request
import uuid

import yaml

from alerts_bundle import RECEIVER_IMAGE
from check_metrics import forward, read
from metrics import CONTEXT, NS, OWNER, ROOT, resource, verify_cluster

ALERTS = {'OficinaApiIndisponivel', 'OficinaFalhaProcessamentoOS', 'OficinaFalhaIntegracao',
          'OficinaOSDemorada', 'BusinessMetricsQueryUnavailable'}
LABEL = 'oficina.fiap.local/validation-id'


def canary(validation_id):
    uuid.UUID(validation_id)
    name = 'oficina-alert-test-' + validation_id.replace('-', '')[:12]
    config = {'global': {'scrape_interval': '5s', 'evaluation_interval': '5s',
                        'external_labels': {'validation_id': validation_id}},
              'rule_files': ['/etc/canary/alerts.yaml'],
              'alerting': {'alertmanagers': [{'static_configs': [{'targets': ['alertmanager:9093']}]}]},
              'scrape_configs': [{'job_name': 'oficina-api', 'metrics_path': '/metrics',
                                 'static_configs': [{'targets': [name + '-emit:9095']}]}]}
    rules = (ROOT / 'prometheus/alerts.yaml').read_text(encoding='utf-8')
    items = [resource('ConfigMap', name, data={'prometheus.yaml': json.dumps(config), 'alerts.yaml': rules,
        'canary.py': (Path(__file__).parent / 'alert_canary_metrics.py').read_text(encoding='utf-8')})]
    prometheus_image = yaml.safe_load((ROOT / 'docker-compose.yaml').read_text(encoding='utf-8'))['services']['prometheus']['image']
    for suffix, image, uid, port in [('emit', RECEIVER_IMAGE, 10001, 9095), ('prom', prometheus_image, 65534, 9090)]:
        app = name + '-' + suffix
        labels = {**OWNER, LABEL: validation_id, 'app.kubernetes.io/name': app}
        container = {'name': suffix, 'image': image, 'imagePullPolicy': 'IfNotPresent',
            'ports': [{'name': 'http', 'containerPort': port}],
            'securityContext': {'readOnlyRootFilesystem': True, 'allowPrivilegeEscalation': False, 'capabilities': {'drop': ['ALL']}},
            'resources': {'requests': {'cpu': '25m', 'memory': '32Mi'}, 'limits': {'cpu': '200m', 'memory': '192Mi'}},
            'volumeMounts': [{'name': 'config', 'mountPath': '/etc/canary', 'readOnly': True}, {'name': 'data', 'mountPath': '/data'}],
            'readinessProbe': {'httpGet': {'path': '/health' if suffix == 'emit' else '/-/ready', 'port': 'http'}}}
        if suffix == 'emit':
            container.update(command=['python', '-B', '/etc/canary/canary.py'], env=[{'name': 'VALIDATION_ID', 'value': validation_id}])
        else:
            container['args'] = ['--config.file=/etc/canary/prometheus.yaml', '--storage.tsdb.path=/data',
                                 '--storage.tsdb.retention.time=1h', '--storage.tsdb.retention.size=64MB']
        items += [resource('Deployment', app, {'replicas': 1, 'selector': {'matchLabels': labels},
            'template': {'metadata': {'labels': labels}, 'spec': {'automountServiceAccountToken': False,
                'securityContext': {'runAsNonRoot': True, 'runAsUser': uid, 'runAsGroup': uid, 'fsGroup': uid,
                                    'seccompProfile': {'type': 'RuntimeDefault'}}, 'containers': [container],
                'volumes': [{'name': 'config', 'configMap': {'name': name}}, {'name': 'data', 'emptyDir': {'sizeLimit': '96Mi'}}]}}}, api='apps/v1'),
            resource('Service', app, {'type': 'ClusterIP', 'selector': labels, 'ports': [{'name': 'http', 'port': port, 'targetPort': 'http'}]})]
    for item in items:
        item['metadata']['labels'][LABEL] = validation_id
    return {'apiVersion': 'v1', 'kind': 'List', 'items': items}, name, hashlib.sha256(rules.encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kubeconfig', type=Path, required=True)
    parser.add_argument('--context', choices=[CONTEXT], required=True)
    args = parser.parse_args()
    path = args.kubeconfig.resolve(strict=True)
    kube = ['kubectl', '--kubeconfig', str(path), '--context', args.context]
    verify_cluster(kube, path)

    def run(parts, body=None):
        result = subprocess.run(kube + parts, input=body, capture_output=True, text=True, encoding='utf-8', timeout=200)
        if result.returncode:
            raise RuntimeError('Canary Kubernetes operation failed; native output omitted')
        return result.stdout.strip()

    validation_id = str(uuid.uuid4())
    manifest, name, rule_sha = canary(validation_id)
    identities = {}
    report = {'status': 'running', 'validation_id': validation_id, 'rule_sha256': rule_sha,
              'scope': 'Synthetic metrics and isolated Prometheus; API/DB/HPA unchanged', 'events': []}
    started = time.monotonic()
    failure = None
    try:
        # Refuse every collision before creating any resource.
        for item in manifest['items']:
            if run(['get', item['kind'], item['metadata']['name'], '-n', NS, '--ignore-not-found', '-o', 'name']):
                raise ValueError('Canary resource name already exists')
        for item in manifest['items']:
            created = json.loads(run(['create', '-f', '-', '-o', 'json'], json.dumps(item)))
            identities[(item['kind'], item['metadata']['name'])] = created['metadata']['uid']
        for suffix in ['emit', 'prom']:
            run(['rollout', 'status', 'deployment/' + name + '-' + suffix, '-n', NS, '--timeout=180s'])
        with ExitStack() as stack:
            emitter = stack.enter_context(forward(kube, name + '-emit', 9095))
            receiver = stack.enter_context(forward(kube, 'oficina-alert-receiver', 9094))
            prometheus = stack.enter_context(forward(kube, name + '-prom', 9090))
            time.sleep(2)
            # The canary cannot send samples to the real Prometheus; only this server scrapes it.
            if read(prometheus + '/api/v1/status/runtimeinfo').get('status') != 'success':
                raise ValueError('Isolated Prometheus is not ready')

            def phase(value):
                request = urllib.request.Request(emitter + '/state', data=json.dumps({
                    'validation_id': validation_id, 'phase': value}).encode(), headers={'Content-Type': 'application/json'})
                with urllib.request.urlopen(request, timeout=5) as response:
                    if response.status != 204:
                        raise ValueError('Canary control failed')
                print('Canary phase: ' + value, flush=True)

            def wait_events(expected, timeout):
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    events = [e for e in read(receiver + '/events') if e.get('validation_id') == validation_id]
                    observed = {(e['alertname'], e['status']) for e in events}
                    if expected <= observed:
                        report['events'] = events
                        print('Webhook lifecycle events confirmed: ' + str(len(observed)), flush=True)
                        return
                    time.sleep(2)
                raise ValueError('Expected firing/resolved webhook transitions were not received in time')

            time.sleep(20)  # Establish zero counters before generating increments.
            phase('down')
            wait_events({('OficinaApiIndisponivel', 'firing')}, 90)
            phase('healthy')
            wait_events({('OficinaApiIndisponivel', 'resolved')}, 60)
            time.sleep(15)
            phase('faults')
            wait_events({(a, 'firing') for a in ALERTS}, 90)
            phase('recovered')
            # Preserve the real five-minute increase window; counters never reset.
            wait_events({(a, status) for a in ALERTS for status in ['firing', 'resolved']}, 360)
            report['status'] = 'passed'
    except (ValueError, OSError, subprocess.SubprocessError, RuntimeError) as error:
        failure = str(error) if type(error) is ValueError else type(error).__name__
        report['failure'] = failure
        report['status'] = 'failed'
    finally:
        cleanup = True
        for (kind, object_name), uid in reversed(list(identities.items())):
            try:
                current = run(['get', kind, object_name, '-n', NS, '--ignore-not-found', '-o', 'json'])
                if not current:
                    continue
                metadata = json.loads(current)['metadata']
                if metadata['uid'] != uid or metadata.get('labels', {}).get(LABEL) != validation_id:
                    cleanup = False
                    continue
                run(['delete', kind, object_name, '-n', NS, '--wait=false'])
            except (RuntimeError, OSError, ValueError):
                cleanup = False
        report['cleanup'] = 'removed_owned_canary_resources' if cleanup else 'manual_review_required'
        report['elapsed_seconds'] = round(time.monotonic() - started, 1)
        report_path = ROOT.parents[1] / 'target/alert-delivery-summary.json'
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print('Alert delivery: ' + report['status'] + '; cleanup: ' + report['cleanup'], flush=True)
    if report['status'] != 'passed' or not cleanup:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
