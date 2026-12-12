"""Bounded read-only HTTP load; observe autonomous HPA scale-out and scale-in."""
import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import json
from pathlib import Path
import subprocess
import threading
import time

from metrics import CONTEXT, verify_cluster

NS = 'oficina-fase3'
LABELS = {'app.kubernetes.io/part-of': 'oficina-fase3', 'oficina.fiap.local/environment': 'fase3'}


def validate_hpa(hpa):
    spec = hpa['spec']
    expected = [{'type': 'Resource', 'resource': {'name': 'cpu',
        'target': {'type': 'Utilization', 'averageUtilization': 70}}}]
    if (spec.get('minReplicas') != 2 or spec.get('maxReplicas') != 5 or spec.get('metrics') != expected
            or spec.get('scaleTargetRef') != {'apiVersion': 'apps/v1', 'kind': 'Deployment', 'name': 'oficina-api'}):
        raise ValueError('Expected the unmodified API HPA: 2..5 replicas, CPU 70 percent')
    if any(hpa['metadata'].get('labels', {}).get(k) != v for k, v in LABELS.items()):
        raise ValueError('HPA has different ownership')


def read_state(kube):
    def get(kind):
        raw = subprocess.check_output(kube + ['get', kind, 'oficina-api', '-n', NS, '-o', 'json'],
                                      encoding='utf-8', timeout=20)
        return json.loads(raw)
    hpa, deployment = get('hpa'), get('deployment')
    validate_hpa(hpa)
    if any(deployment['metadata'].get('labels', {}).get(k) != v for k, v in LABELS.items()):
        raise ValueError('API deployment has different ownership')
    status = hpa.get('status', {})
    if not any(c['type'] == 'ScalingActive' and c['status'] == 'True' for c in status.get('conditions', [])):
        raise ValueError('HPA CPU metrics are not active')
    cpu = next((m['resource']['current'].get('averageUtilization') for m in status.get('currentMetrics', [])
                if m.get('type') == 'Resource' and m['resource']['name'] == 'cpu'), None)
    if cpu is None:
        raise ValueError('HPA has no current CPU utilization')
    identity = {'hpa_uid': hpa['metadata']['uid'], 'hpa_spec': hpa['spec'],
        'deployment_uid': deployment['metadata']['uid'],
        'template_sha': hashlib.sha256(json.dumps(deployment['spec']['template'], sort_keys=True).encode()).hexdigest()}
    state = {'cpu_percent': cpu, 'hpa_current': status.get('currentReplicas', 0),
        'desired': status.get('desiredReplicas', 0), 'replicas': deployment.get('status', {}).get('replicas', 0),
        'ready': deployment.get('status', {}).get('readyReplicas', 0),
        'updated': deployment.get('status', {}).get('updatedReplicas', 0),
        'generation': deployment['metadata']['generation'],
        'observed_generation': deployment.get('status', {}).get('observedGeneration', 0),
        'hpa_conditions': [{k: c.get(k) for k in ['type', 'status', 'reason']} for c in status.get('conditions', [])]}
    return identity, state


def baseline_ready(state):
    return (state['desired'] == state['hpa_current'] == state['replicas'] == state['ready'] == state['updated'] == 2
            and state['generation'] == state['observed_generation'] and state['cpu_percent'] < 70)


def scaled_out(state):
    return state['desired'] > 2 and state['ready'] > 2 and state['hpa_current'] > 2


def validate_gateway(nodes, port):
    controls = [n for n in nodes if n['Config']['Labels'].get('io.x-k8s.kind.role') == 'control-plane']
    if len(controls) != 1 or not any(b.get('HostIp') == '127.0.0.1' and b.get('HostPort') == str(port)
            for b in controls[0]['NetworkSettings']['Ports'].get('80/tcp', []) or []):
        raise ValueError('HTTP port is not the verified kind control-plane loopback binding')


class Traffic:
    def __init__(self, port, workers):
        self.port = port
        self.lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(workers)
        self.local = threading.local()
        self.connections = []
        self.success = self.errors = self.skipped = 0
        self.codes = {}
        self.stopped = threading.Event()

    def request(self):
        try:
            if self.stopped.is_set():
                return
            connection = getattr(self.local, 'connection', None)
            if connection is None:
                connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=2)
                self.local.connection = connection
                with self.lock:
                    self.connections.append(connection)
            code, ok = 'connection_error', False
            try:
                connection.request('GET', '/api/v1/info', headers={'Host': 'oficina-fase3.local'})
                response = connection.getresponse()
                code = str(response.status)
                content = response.read(65537)
                ok = response.status == 200 and len(content) <= 65536 and json.loads(content).get('status') == 'success'
                if not ok:
                    connection.close()
                    self.local.connection = None
            except (OSError, http.client.HTTPException, ValueError, AttributeError):
                connection.close()
                self.local.connection = None
            with self.lock:
                self.success += int(ok)
                self.errors += int(not ok)
                self.codes[code] = self.codes.get(code, 0) + 1
        finally:
            self.slots.release()

    def snapshot(self):
        with self.lock:
            return {'successful_requests': self.success, 'errors': self.errors, 'skipped_slots': self.skipped,
                    'http_codes': self.codes.copy()}

    def unhealthy(self):
        values = self.snapshot()
        return values['errors'] >= 5 and values['errors'] / max(1, values['successful_requests'] + values['errors']) > .01

    def close(self):
        self.stopped.set()
        for connection in self.connections:
            connection.close()


def run_load(traffic, workers, rps, duration, sample):
    started, next_request, next_sample = time.monotonic(), time.monotonic(), time.monotonic()
    # Small bounded batches overcome coarse scheduler wakeups on Windows.
    batch = min(workers, max(1, int(rps * .05)))
    dispatched = deque()
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            try:
                while time.monotonic() - started < duration:
                    now = time.monotonic()
                    if now >= next_sample:
                        sample('load')
                        next_sample = time.monotonic() + 5
                    if traffic.unhealthy():
                        raise ValueError('HTTP error threshold exceeded; traffic stopped')
                    now = time.monotonic()
                    if now - started >= duration:
                        break
                    if now >= next_request:
                        # One rolling-second global budget; never catch up after a slow sample.
                        while dispatched and now - dispatched[0] >= 1:
                            dispatched.popleft()
                        next_request = now + batch / rps
                        for _ in range(min(batch, rps - len(dispatched))):
                            if traffic.slots.acquire(blocking=False):
                                try:
                                    pool.submit(traffic.request)
                                except BaseException:
                                    traffic.slots.release()
                                    raise
                                dispatched.append(now)
                            else:
                                traffic.skipped += 1
                    # Python's high-resolution sleep avoids Windows Event.wait rounding
                    # millisecond intervals up to the scheduler's coarse event timeout.
                    time.sleep(min(.01, max(0, next_request - time.monotonic())))
            finally:
                traffic.stopped.set()  # Queued tasks do not issue new requests during cleanup.
    finally:
        traffic.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kubeconfig', type=Path, required=True)
    parser.add_argument('--context', choices=[CONTEXT], required=True)
    parser.add_argument('--http-port', type=int, default=8091)
    parser.add_argument('--workers', type=int, default=16)
    parser.add_argument('--rps', type=int, default=150)
    parser.add_argument('--duration', type=int, default=180)
    parser.add_argument('--cooldown', type=int, default=360)
    args = parser.parse_args()
    if not (1 <= args.workers <= 24 and 1 <= args.rps <= 500 and 60 <= args.duration <= 240
            and 60 <= args.cooldown <= 360 and 1 <= args.http_port <= 65535):
        parser.error('Bounds: workers 1..24, global RPS 1..500, load 60..240s, cooldown 60..360s')
    path = args.kubeconfig.resolve(strict=True)
    kube = ['kubectl', '--kubeconfig', str(path), '--context', args.context]
    owned = verify_cluster(kube, path)
    nodes = json.loads(subprocess.check_output(['docker', 'inspect', *owned], encoding='utf-8', timeout=20))
    validate_gateway(nodes, args.http_port)
    original, initial = read_state(kube)
    if not baseline_ready(initial):
        raise ValueError('Start only from a stable, idle baseline with two Ready replicas')
    report = {'status': 'running', 'request': 'GET /api/v1/info', 'rps_limit': args.rps,
        'load_seconds': args.duration, 'workers': args.workers, 'initial': initial, 'samples': [],
        'hpa_policy': {'min_replicas': 2, 'max_replicas': 5, 'cpu_target_percent': 70}}
    started = time.monotonic()

    def sample(phase):
        identity, state = read_state(kube)
        if identity != original:
            raise ValueError('HPA spec or API template/identity changed during the test')
        if state['ready'] < 2 or state['desired'] > 5:
            raise ValueError('API availability or HPA replica bound violated')
        report['samples'].append({'elapsed_seconds': round(time.monotonic() - started, 1), 'phase': phase, **state})
        print(json.dumps(report['samples'][-1]), flush=True)
        return state

    traffic = Traffic(args.http_port, args.workers)
    failure = None
    load_started = time.monotonic()
    try:
        run_load(traffic, args.workers, args.rps, args.duration, sample)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        failure = str(error) if type(error) is ValueError else type(error).__name__
    finally:
        traffic.close()
        report['traffic'] = traffic.snapshot()
        report['load_elapsed_seconds'] = round(time.monotonic() - load_started, 3)
        report['achieved_rps'] = round((report['traffic']['successful_requests'] + report['traffic']['errors'])
                                       / max(.001, report['load_elapsed_seconds']), 2)
        # Observe the controller after stopping load; never patch/scale to manufacture a return.
        deadline, stable = time.monotonic() + args.cooldown, 0
        try:
            while time.monotonic() < deadline:
                state = sample('cooldown')
                stable = stable + 1 if baseline_ready(state) else 0
                if stable >= 3:
                    break
                time.sleep(5)
            report['returned_to_two'] = stable >= 3
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            failure = failure or (str(error) if type(error) is ValueError else type(error).__name__)
            report['returned_to_two'] = False
        report['scaled_out'] = any(scaled_out(s) for s in report['samples'] if s['phase'] == 'load')
        values = report['traffic']
        error_rate = values['errors'] / max(1, values['successful_requests'] + values['errors'])
        report['http_error_rate'] = error_rate
        report['status'] = 'passed' if (not failure and report['scaled_out'] and report['returned_to_two']
            and values['successful_requests'] > 0 and error_rate <= .01) else 'failed_or_inconclusive'
        if failure:
            report['failure'] = failure
        destination = ROOT_REPORT / 'hpa-load-summary.json'
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print('HPA load result: ' + report['status'] + '; evidence: ' + str(destination), flush=True)
    if report['status'] != 'passed':
        raise SystemExit(1)


# Inside this infrastructure project, ignored by its existing target/ rule.
ROOT_REPORT = Path(__file__).resolve().parents[3] / 'target'

if __name__ == '__main__':
    main()
