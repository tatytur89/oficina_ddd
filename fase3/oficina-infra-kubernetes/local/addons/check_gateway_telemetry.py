"""Validate a Helm-rendered gateway manifest offline; never contacts a cluster."""
import argparse
from pathlib import Path

import yaml


def check(documents):
    deployment = next(item for item in documents if item.get('kind') == 'Deployment' and item['metadata']['name'] == 'oficina-traefik')
    container = deployment['spec']['template']['spec']['containers'][0]
    args = set(container['args'])
    required = {'--metrics.prometheus=true', '--metrics.prometheus.entrypoint=metrics',
        '--entryPoints.metrics.address=:9100/tcp', '--entryPoints.metrics.observability.accessLogs=false',
        '--entryPoints.metrics.observability.tracing=false', '--tracing.otlp=true', '--tracing.otlp.http=true',
        '--tracing.serviceName=oficina-gateway',
        '--tracing.otlp.http.endpoint=http://otel-collector.oficina-observability-fase3.svc.cluster.local:4318/v1/traces',
        '--accesslog=true', '--accesslog.format=json', '--accesslog.fields.defaultmode=drop',
        '--accesslog.fields.headers.defaultmode=drop', '--accesslog.fields.queryparameters.defaultmode=drop'}
    if not required <= args:
        raise ValueError('Missing required private gateway telemetry configuration')
    allowed = {'StartUTC', 'Duration', 'RequestMethod', 'DownstreamStatus', 'OriginStatus', 'RouterName',
               'ServiceName', 'entryPointName', 'TraceId', 'SpanId'}
    field_args = {argument.split('=')[0].rsplit('.', 1)[-1] for argument in args
                  if argument.startswith('--accesslog.fields.names.')}
    if field_args != allowed or any(argument.startswith(('--accesslog.fields.headers.names.', '--tracing.capturedRequestHeaders',
            '--tracing.capturedResponseHeaders', '--tracing.safeQueryParams', '--metrics.prometheus.headerlabels')) for argument in args):
        raise ValueError('Unapproved request/header fields could disclose sensitive data')
    if {'name': 'OTEL_PROPAGATORS', 'value': 'tracecontext'} not in container.get('env', []):
        raise ValueError('W3C-only trace propagation is required')
    metrics_port = next(port for port in container['ports'] if port['name'] == 'metrics')
    if metrics_port['containerPort'] != 9100 or metrics_port.get('hostPort'):
        raise ValueError('Metrics port must remain private to the pod')
    services = [item for item in documents if item.get('kind') == 'Service']
    metrics = next(item for item in services if item['metadata']['name'] == 'oficina-traefik-metrics')
    if metrics['spec'].get('type', 'ClusterIP') != 'ClusterIP' or metrics['spec']['ports'] != [{'port': 9100, 'name': 'metrics', 'targetPort': 'metrics', 'protocol': 'TCP'}]:
        raise ValueError('Only the private metrics service is permitted')
    web = next(item for item in services if item['metadata']['name'] == 'oficina-traefik')
    if any(port.get('name') == 'metrics' or port['port'] == 9100 for port in web['spec']['ports']):
        raise ValueError('Metrics must not appear on the public web service')
    if any(item.get('kind') in {'Ingress', 'IngressRoute'} for item in documents):
        raise ValueError('No telemetry/dashboard ingress is permitted')
    return {'metrics_port': 9100, 'logs': 'JSON allowlist', 'tracing': 'OTLP HTTP, W3C tracecontext'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('rendered_manifest', type=Path)
    args = parser.parse_args()
    documents = [item for item in yaml.safe_load_all(args.rendered_manifest.read_text(encoding='utf-8-sig')) if item]
    print(check(documents))
