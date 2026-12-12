"""Offline telemetry boundaries and non-destructive API patch contracts."""
import copy
import json
import unittest
from unittest.mock import patch

import telemetry


def api_fixture():
    return {'metadata': {'labels': {'app.kubernetes.io/part-of': 'oficina-fase3',
            'oficina.fiap.local/environment': 'fase3'}},
        'spec': {'template': {'metadata': {'annotations': {}}, 'spec': {
            'automountServiceAccountToken': False, 'securityContext': {'fsGroup': 1001},
            'containers': [{'name': 'oficina-api', 'image': 'private-app:existing',
                'envFrom': [{'secretRef': {'name': 'private-credentials'}}],
                'env': [{'name': 'DATABASE_PASSWORD', 'valueFrom': {'secretKeyRef': {'name': 'database', 'key': 'password'}}}],
                'volumeMounts': [{'name': 'logs', 'mountPath': '/var/log/oficina'}]}],
            'volumes': [{'name': 'logs', 'emptyDir': {}}]}}}}


class TelemetryTest(unittest.TestCase):
    def setUp(self):
        with patch.object(telemetry.subprocess, 'run', side_effect=AssertionError('render must be offline')):
            self.rendered = telemetry.bundle()
        self.items = self.rendered['items']

    def item(self, kind, name):
        return next(item for item in self.items if item['kind'] == kind and item['metadata']['name'] == name)

    def test_full_dashboard_has_eighteen_panels_and_three_internal_datasources(self):
        data = self.item('ConfigMap', 'grafana')['data']
        dashboard = json.loads(data['dashboard.json'])
        self.assertEqual(18, len(dashboard['panels']))
        sources = json.loads(data['datasources.yaml'])['datasources']
        self.assertEqual({'prometheus', 'loki', 'tempo'}, {source['uid'] for source in sources})
        for source in sources:
            self.assertRegex(source['url'], r'^http://(prometheus|loki|tempo):[0-9]+$')
        self.assertFalse(any(item['kind'] == 'Secret' for item in self.items))

    def test_provisioning_preserves_grafana_dollar_escape_until_runtime(self):
        data = json.loads(self.item('ConfigMap', 'grafana')['data']['datasources.yaml'])
        loki = next(source for source in data['datasources'] if source['uid'] == 'loki')
        tempo_links = [field for field in loki['jsonData']['derivedFields'] if field.get('datasourceUid') == 'tempo']
        self.assertTrue(tempo_links)
        self.assertEqual({'$${__value.raw}'}, {field['url'] for field in tempo_links})

    def test_backends_are_pinned_nonroot_internal_without_service_account_or_host_access(self):
        for name in ('loki', 'tempo', 'otel-collector'):
            with self.subTest(name=name):
                pod = self.item('Deployment', name)['spec']['template']['spec']
                self.assertIs(False, pod['automountServiceAccountToken'])
                self.assertTrue(pod['securityContext']['runAsNonRoot'])
                self.assertGreater(pod['securityContext']['runAsUser'], 0)
                self.assertFalse(any(pod.get(field, False) for field in ('hostNetwork', 'hostPID', 'hostIPC')))
                self.assertFalse(any('hostPath' in volume for volume in pod['volumes']))
                container = pod['containers'][0]
                self.assertRegex(container['image'], r'@sha256:[0-9a-f]{64}$')
                self.assertTrue(container['securityContext']['readOnlyRootFilesystem'])
                self.assertFalse(container['securityContext']['allowPrivilegeEscalation'])
                self.assertEqual(['ALL'], container['securityContext']['capabilities']['drop'])
                self.assertEqual('ClusterIP', self.item('Service', name)['spec']['type'])

    def test_central_collector_only_receives_otlp_and_exports_to_internal_backends(self):
        config = json.loads(self.item('ConfigMap', 'otel-collector')['data']['config.yaml'])
        self.assertEqual({'otlp'}, set(config['receivers']))
        self.assertEqual({'traces', 'logs'}, set(config['service']['pipelines']))
        for signal, exporter in (('traces', 'otlp/tempo'), ('logs', 'otlphttp/loki')):
            self.assertEqual({'receivers': ['otlp'], 'processors': ['memory_limiter', 'resource/local', 'batch'], 'exporters': [exporter]}, config['service']['pipelines'][signal])
        self.assertEqual('tempo:4317', config['exporters']['otlp/tempo']['endpoint'])
        self.assertEqual('http://loki:3100/otlp', config['exporters']['otlphttp/loki']['endpoint'])

    def test_log_sidecar_reads_only_api_file_and_has_finite_nonpersonal_resource_attributes(self):
        config = telemetry.log_config()
        self.assertEqual({'filelog'}, set(config['receivers']))
        self.assertEqual(['/var/log/oficina/api.json'], config['receivers']['filelog']['include'])
        self.assertEqual('file_storage', config['receivers']['filelog']['storage'])
        self.assertEqual('/var/lib/otelcol', config['extensions']['file_storage']['directory'])
        self.assertEqual({'logs'}, set(config['service']['pipelines']))
        attributes = {entry['key']: entry['value'] for key, value in config['processors'].items() for entry in value.get('attributes', [])}
        self.assertEqual({'deployment.environment.name': 'local', 'service.name': 'oficina-api', 'k8s.pod.name': '${env:POD_NAME}'}, attributes)
        self.assertEqual({'otlp'}, set(config['exporters']))
        self.assertEqual('otel-collector.' + telemetry.NS + '.svc.cluster.local:4317', config['exporters']['otlp']['endpoint'])
        sidecar = telemetry.api_patch()['spec']['template']['spec']['containers'][1]
        self.assertEqual([{'name': 'POD_NAME', 'valueFrom': {'fieldRef': {'fieldPath': 'metadata.name'}}}], sidecar['env'])
        self.assertRegex(sidecar['image'], r'@sha256:[0-9a-f]{64}$')
        self.assertTrue(sidecar['securityContext']['runAsNonRoot'])
        self.assertTrue(next(m for m in sidecar['volumeMounts'] if m['name'] == 'logs')['readOnly'])

    def test_patch_is_deterministic_strategic_and_does_not_replace_application_or_credentials(self):
        baseline = api_fixture()
        before = copy.deepcopy(baseline)
        telemetry.validate_api(baseline)
        first = telemetry.api_patch()
        self.assertEqual(first, telemetry.api_patch())
        self.assertEqual(before, baseline)
        pod = first['spec']['template']['spec']
        api = next(c for c in pod['containers'] if c['name'] == 'oficina-api')
        self.assertEqual({'name', 'env'}, set(api))
        self.assertNotIn('envFrom', api)
        self.assertNotIn('image', api)
        self.assertTrue(all('$patch' not in entry for entry in api['env']))
        self.assertNotIn('DATABASE_PASSWORD', {entry['name'] for entry in api['env']})
        self.assertEqual({'oficina-log-offsets', 'oficina-log-config'}, {v['name'] for v in pod['volumes']})
        self.assertRegex(first['spec']['template']['metadata']['annotations'][telemetry.MARKER], r'^[0-9a-f]{64}$')
        # A second run recognizes the explicit ownership marker and permits its own fields.
        baseline['spec']['template']['metadata']['annotations'].update(first['spec']['template']['metadata']['annotations'])
        baseline['spec']['template']['spec']['containers'] += [pod['containers'][1]]
        baseline['spec']['template']['spec']['volumes'] += pod['volumes']
        telemetry.validate_api(baseline)

    def test_rejects_foreign_ownership_host_storage_missing_logs_and_unsafe_security(self):
        cases = []
        foreign = api_fixture(); foreign['metadata']['labels']['oficina.fiap.local/environment'] = 'other'; cases.append(foreign)
        host = api_fixture(); host['spec']['template']['spec']['volumes'][0] = {'name': 'logs', 'hostPath': {'path': '/var/log'}}; cases.append(host)
        missing = api_fixture(); missing['spec']['template']['spec']['volumes'] = []; cases.append(missing)
        token = api_fixture(); token['spec']['template']['spec']['automountServiceAccountToken'] = True; cases.append(token)
        for index, candidate in enumerate(cases):
            with self.subTest(case=index), self.assertRaises(ValueError):
                telemetry.validate_api(candidate)

    def test_rejects_unmanaged_sidecar_volume_and_explicit_telemetry_environment(self):
        for collision in ('sidecar', 'volume', 'environment'):
            candidate = api_fixture()
            pod = candidate['spec']['template']['spec']
            if collision == 'sidecar':
                pod['containers'].append({'name': telemetry.COLLECTOR})
            elif collision == 'volume':
                pod['volumes'].append({'name': 'oficina-log-offsets', 'emptyDir': {}})
            else:
                pod['containers'][0]['env'].append({'name': 'OTEL_TRACES_ENABLED', 'value': 'false'})
            with self.subTest(collision=collision), self.assertRaisesRegex(ValueError, 'unmanaged'):
                telemetry.validate_api(candidate)


if __name__ == '__main__':
    unittest.main()
