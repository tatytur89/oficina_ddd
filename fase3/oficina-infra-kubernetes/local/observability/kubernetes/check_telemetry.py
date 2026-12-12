"""Verify one Kubernetes API request has matching structured logs and a trace."""
import argparse
import base64
from contextlib import ExitStack
import json
from pathlib import Path
import time
import urllib.parse
import urllib.request
import uuid

from check_metrics import check, forward, read
from metrics import CONTEXT, verify_cluster


def nodes(value):
    yield value
    if isinstance(value, dict):
        for child in value.values():
            yield from nodes(child)
    elif isinstance(value, list):
        for child in value:
            yield from nodes(child)


def matching_trace(trace, trace_id):
    found = False
    for node in nodes(trace):
        if not isinstance(node, dict):
            continue
        for key, value in node.items():
            if key.replace('_', '').lower() != 'traceid' or not isinstance(value, str):
                continue
            found |= value.lower() == trace_id
            try:
                found |= base64.b64decode(value, validate=True).hex() == trace_id
            except ValueError:
                pass
    return found and 'oficina-api' in list(nodes(trace))


def matching_log(payload, trace_id, correlation_id):
    if payload.get('status') != 'success':
        return False
    for stream in payload.get('data', {}).get('result', []):
        for entry in stream.get('values', []):
            try:
                record = json.loads(entry[1])
                if isinstance(record, str):
                    record = json.loads(record)
            except (ValueError, TypeError, IndexError):
                continue
            if isinstance(record, dict):
                content = json.dumps(record)
                if trace_id in content.lower() and correlation_id in content:
                    return True
    return False


def correlate(tempo, loki, trace_id, correlation_id, started):
    trace = read(tempo + '/api/traces/' + trace_id)
    if not matching_trace(trace, trace_id):
        raise ValueError('API trace not found in Kubernetes Tempo')
    parameters = {'query': '{service_name="oficina-api"} |= ' + json.dumps(correlation_id),
        'start': str(started - 60_000_000_000), 'end': str(time.time_ns()), 'limit': '200', 'direction': 'backward'}
    logs = read(loki + '/loki/api/v1/query_range?' + urllib.parse.urlencode(parameters))
    if not matching_log(logs, trace_id, correlation_id):
        raise ValueError('Structured log does not match both trace and correlation IDs')


def check_datasources(grafana):
    sources = {uid: read(grafana + '/api/datasources/uid/' + uid) for uid in ['prometheus', 'loki', 'tempo']}
    if any(sources[uid].get('url') != url for uid, url in {
            'prometheus': 'http://prometheus:9090', 'loki': 'http://loki:3100', 'tempo': 'http://tempo:3200'}.items()):
        raise ValueError('Datasource endpoints differ from the internal Kubernetes Services')
    fields = sources['loki'].get('jsonData', {}).get('derivedFields', [])
    if not any(f.get('datasourceUid') == 'tempo' and f.get('url') == '${__value.raw}' for f in fields):
        raise ValueError('Loki-to-Tempo trace link was not preserved by Grafana provisioning')
    if sources['tempo'].get('jsonData', {}).get('tracesToLogsV2', {}).get('datasourceUid') != 'loki':
        raise ValueError('Tempo-to-Loki correlation is not configured')


def retry(action, timeout):
    deadline = time.monotonic() + timeout
    while True:
        try:
            return action()
        except (ValueError, KeyError, OSError) as failure:
            if time.monotonic() >= deadline:
                detail = str(failure) if type(failure) is ValueError else type(failure).__name__
                raise RuntimeError('Kubernetes telemetry check timeout: ' + detail) from None
            time.sleep(2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kubeconfig', type=Path, required=True)
    parser.add_argument('--context', choices=[CONTEXT], required=True)
    parser.add_argument('--timeout', type=int, default=90)
    args = parser.parse_args()
    if not 1 <= args.timeout <= 180:
        parser.error('Use a timeout from 1 to 180 seconds')
    path = args.kubeconfig.resolve(strict=True)
    kube = ['kubectl', '--kubeconfig', str(path), '--context', args.context]
    verify_cluster(kube, path)
    with ExitStack() as stack:
        prometheus = stack.enter_context(forward(kube, 'prometheus', 9090))
        grafana = stack.enter_context(forward(kube, 'grafana', 3000))
        tempo = stack.enter_context(forward(kube, 'tempo', 3200))
        loki = stack.enter_context(forward(kube, 'loki', 3100))
        api = stack.enter_context(forward(kube, 'oficina-api', 8080, namespace='oficina-fase3'))
        evidence = retry(lambda: check(kube, prometheus, grafana, full_telemetry=True), args.timeout)
        retry(lambda: check_datasources(grafana), args.timeout)
        trace_id, correlation_id = uuid.uuid4().hex, str(uuid.uuid4())
        started = time.time_ns()
        request = urllib.request.Request(api + '/api/v1/info', headers={
            'traceparent': '00-' + trace_id + '-' + uuid.uuid4().hex[:16] + '-01', 'X-Correlation-ID': correlation_id})
        # One harmless request; retries query telemetry rather than generating extra requests.
        with urllib.request.urlopen(request, timeout=10) as response:
            if json.load(response).get('status') != 'success':
                raise ValueError('API probe failed')
        retry(lambda: correlate(tempo, loki, trace_id, correlation_id, started), args.timeout)
        evidence.update(trace_id=trace_id, correlation_id=correlation_id, datasource_links=True,
                        logs_traces='Same API request verified in Kubernetes Loki and Tempo')
        print(json.dumps(evidence, indent=2))


if __name__ == '__main__':
    main()
