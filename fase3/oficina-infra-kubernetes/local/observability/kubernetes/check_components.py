"""Check real gateway/Auth/DB telemetry without printing CPF, JWT or credentials."""
import argparse
import base64
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from check_hpa_load import validate_gateway
from check_metrics import forward, read
from check_telemetry import matching_log, retry
from components_bundle import dashboard
from metrics import CONTEXT, verify_cluster


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        return None


def trace_matches(trace, trace_id):
    def identifier(value, size):
        if not isinstance(value, str):
            return None
        if re.fullmatch('[0-9a-fA-F]{' + str(size * 2) + '}', value):
            return value.lower() if int(value, 16) != 0 else None
        try:
            decoded = base64.b64decode(value, validate=True)
            return decoded.hex() if len(decoded) == size and any(decoded) else None
        except ValueError:
            return None

    def attributes(items):
        return {a.get('key'): a.get('value', {}).get('stringValue', a.get('value', {}).get('string_value')) for a in items}

    spans = []
    for batch in trace.get('batches', trace.get('resourceSpans', trace.get('resource_spans', []))):
        service = attributes(batch.get('resource', {}).get('attributes', [])).get('service.name')
        for scope in batch.get('scopeSpans', batch.get('scope_spans', batch.get('instrumentationLibrarySpans', []))):
            for span in scope.get('spans', []):
                if (identifier(span.get('traceId', span.get('trace_id')), 16) == trace_id
                        and identifier(span.get('spanId', span.get('span_id')), 8) is not None):
                    spans.append((service, span))
    gateway_ids = {identifier(s.get('spanId', s.get('span_id')), 8) for service, s in spans if service == 'oficina-gateway'} - {None}
    auth_ids = {identifier(s.get('spanId', s.get('span_id')), 8) for service, s in spans
                if service == 'oficina-auth' and s.get('kind') in (2, 'SPAN_KIND_SERVER')
                and identifier(s.get('parentSpanId', s.get('parent_span_id')), 8) in gateway_ids} - {None}
    return any(service == 'oficina-auth' and s.get('name') == 'auth.client.lookup'
               and s.get('kind') in (3, 'SPAN_KIND_CLIENT')
               and identifier(s.get('parentSpanId', s.get('parent_span_id')), 8) in auth_ids
               and attributes(s.get('attributes', [])).get('db.system.name') == 'postgresql'
               and attributes(s.get('attributes', [])).get('db.operation.name') == 'SELECT'
               for service, s in spans)


def gateway_log(records, trace_id):
    for line in records.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if not isinstance(item, dict):
            continue
        if item.get('TraceId') == trace_id and item.get('DownstreamStatus') == 200:
            forbidden = {'RequestPath', 'RequestAddr', 'RequestHost', 'ClientAddr', 'ClientHost', 'RequestContent', 'request_Authorization'}
            if forbidden & set(item) or any(k.startswith(('request_', 'response_')) for k in item):
                raise ValueError('Gateway access log contains unapproved request fields')
            return item
    raise ValueError('Gateway access log for the authentication trace was not found')


def check_metrics(prometheus, grafana):
    def query(expr):
        data = read(prometheus + '/api/v1/query?' + urllib.parse.urlencode({'query': expr}))
        if data.get('status') != 'success':
            raise ValueError('Component metric query failed')
        values = data['data']['result']
        if not values or any(not math.isfinite(float(s['value'][1])) or float(s['value'][1]) < 0 for s in values):
            raise ValueError('Component metric has no finite live data')
        return values
    for job in ['oficina-auth', 'oficina-gateway', 'oficina-postgres']:
        if any(float(s['value'][1]) != 1 for s in query('up{job="' + job + '"}')):
            raise ValueError('A component metrics endpoint is unavailable')
    for metric in ['auth_db_lookup_duration_seconds_count', 'auth_http_requests_total']:
        if sum(float(s['value'][1]) for s in query(metric + '{job="oficina-auth"}')) <= 0:
            raise ValueError('Authentication has no recorded operation')
    wanted = dashboard()
    live = read(grafana + '/api/dashboards/uid/oficina-componentes')['dashboard']
    if live['panels'] != wanted['panels']:
        raise ValueError('Live component dashboard differs from source')
    expressions = [t['expr'] for p in live['panels'] for t in p['targets']]
    for expr in expressions:
        query(expr)
    return len(expressions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kubeconfig', type=Path, required=True)
    parser.add_argument('--context', choices=[CONTEXT], required=True)
    parser.add_argument('--cpf-env', default='OFICINA_TEST_CPF')
    parser.add_argument('--http-port', type=int, default=8091)
    parser.add_argument('--timeout', type=int, default=90)
    args = parser.parse_args()
    if not 1 <= args.timeout <= 180 or not 1 <= args.http_port <= 65535:
        parser.error('Timeout 1..180 seconds and a valid local HTTP port are required')
    cpf = os.environ.get(args.cpf_env, '')
    if not re.fullmatch('[0-9]{11}', cpf):
        parser.error('Provide an active fixture CPF through the selected environment variable')
    path = args.kubeconfig.resolve(strict=True)
    kube = ['kubectl', '--kubeconfig', str(path), '--context', args.context]
    owned = verify_cluster(kube, path)
    inspect = json.loads(subprocess.check_output(['docker', 'inspect', *owned], encoding='utf-8', timeout=20))
    validate_gateway(inspect, args.http_port)
    with ExitStack() as stack:
        prometheus = stack.enter_context(forward(kube, 'prometheus', 9090))
        grafana = stack.enter_context(forward(kube, 'grafana', 3000))
        tempo = stack.enter_context(forward(kube, 'tempo', 3200))
        loki = stack.enter_context(forward(kube, 'loki', 3100))
        time.sleep(.5)
        trace_id, correlation_id = uuid.uuid4().hex, str(uuid.uuid4())
        started = time.time_ns()
        request = urllib.request.Request(f'http://127.0.0.1:{args.http_port}/api/v1/auth/clientes/token',
            data=json.dumps({'cpf': cpf}).encode(), headers={'Content-Type': 'application/json', 'Host': 'oficina-fase3.local',
                'traceparent': '00-' + trace_id + '-' + uuid.uuid4().hex[:16] + '-01', 'X-Correlation-ID': correlation_id})
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=10) as response:
            result = json.load(response)
            if response.status != 200 or not result.get('access_token'):
                raise ValueError('Authentication probe did not produce a token')
            token = result['access_token']
            client = str(result.get('cliente_id', ''))
            if not re.fullmatch('[1-9][0-9]{0,18}', client):
                raise ValueError('Authentication response did not identify a valid client')
        own_orders = urllib.request.Request(f'http://127.0.0.1:{args.http_port}/api/v1/ordens-servico/cliente/' + client,
            headers={'Host': 'oficina-fase3.local', 'Authorization': 'Bearer ' + token})
        with urllib.request.build_opener(NoRedirect()).open(own_orders, timeout=10) as response:
            payload = response.read(1_048_577)
            if response.status != 200 or len(payload) > 1_048_576 or json.loads(payload).get('status') != 'success':
                raise ValueError('The API did not accept the issued client token')

        def correlated():
            trace = read(tempo + '/api/traces/' + trace_id)
            if not trace_matches(trace, trace_id):
                raise ValueError('Gateway, Auth and DB lookup are not in the same trace')
            logql = '{service_name="oficina-auth"} |= ' + json.dumps(correlation_id)
            logs = read(loki + '/loki/api/v1/query_range?' + urllib.parse.urlencode({'query': logql,
                'start': str(started - 60_000_000_000), 'end': str(time.time_ns()), 'limit': '200'}))
            if not matching_log(logs, trace_id, correlation_id):
                raise ValueError('Auth JSON log did not match the trace and correlation ID')
            native = subprocess.check_output(kube + ['logs', '-n', 'oficina-ingress', 'deployment/oficina-traefik',
                '-c', 'oficina-traefik', '--since=5m', '--tail=200'], encoding='utf-8', timeout=20, stderr=subprocess.DEVNULL)
            record = gateway_log(native, trace_id)
            combined = json.dumps(trace) + json.dumps(logs) + json.dumps(record)
            if cpf in combined or token in combined or any(s in combined for s in ['db.statement', 'db.query.text']):
                raise ValueError('Sensitive authentication data or SQL appeared in component telemetry')
        retry(correlated, args.timeout)
        count = retry(lambda: check_metrics(prometheus, grafana), args.timeout)
        print(json.dumps({'component_targets_up': 3, 'component_panels': count, 'queries_passed': count,
            'gateway_auth_db_same_trace': True, 'auth_log_correlated': True, 'gateway_access_log_correlated': True,
            'api_token_accepted': True,
            'privacy_checked': True, 'trace_id': trace_id, 'correlation_id': correlation_id,
            'database_scope': 'Operational metrics only; DB client span belongs to Auth',
            'gateway_logs': 'Structured stdout; checked directly, not shipped to Loki'}, indent=2))


if __name__ == '__main__':
    main()
