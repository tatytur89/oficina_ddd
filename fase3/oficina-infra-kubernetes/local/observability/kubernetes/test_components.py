"""Offline privacy, scope and least-privilege regression gates for component telemetry."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import components
import components_bundle as renderer


class ComponentTelemetryTest(unittest.TestCase):
    @staticmethod
    def auth():
        return {'metadata': {'name': 'oficina-auth', 'namespace': 'oficina-fase3',
                'labels': {'app.kubernetes.io/part-of': 'oficina-fase3', 'oficina.fiap.local/environment': 'fase3'}},
                'spec': {'template': {'metadata': {}, 'spec': {'automountServiceAccountToken': False,
                    'securityContext': {'fsGroup': 1001}, 'containers': [{'name': 'auth',
                    'image': 'oficina-auth:local-test', 'envFrom': [{'secretRef': {'name': 'existing-auth'}}]}]}}}}

    def test_render_never_executes_native_tools_and_keeps_existing_dashboards(self):
        with patch('subprocess.run', side_effect=AssertionError('Rendering cannot execute commands')):
            result = renderer.bundle()
        items = result['items']
        grafana = next(x for x in items if x['kind'] == 'ConfigMap' and x['metadata']['name'] == 'grafana')
        self.assertEqual([18, 8, 12], [len(json.loads(grafana['data'][key])['panels'])
                                     for key in ['dashboard.json', 'resources.json', 'components.json']])
        self.assertFalse(any(x['kind'] == 'Secret' for x in items))

    def test_database_credential_is_only_dedicated_secret_reference(self):
        items = renderer.bundle()['items']
        collector = next(x for x in items if x['kind'] == 'Deployment' and x['metadata']['name'] == 'otel-collector')
        env = collector['spec']['template']['spec']['containers'][0]['env']
        self.assertEqual({'DB_MONITOR_USER', 'DB_MONITOR_PASSWORD'}, {x['name'] for x in env})
        for entry in env:
            self.assertNotIn('value', entry)
            self.assertEqual(renderer.MONITOR_SECRET, entry['valueFrom']['secretKeyRef']['name'])

    def test_receiver_is_metrics_only_without_query_samples_or_plans(self):
        items = renderer.bundle()['items']
        config = json.loads(next(x for x in items if x['kind'] == 'ConfigMap'
                           and x['metadata']['name'] == 'otel-collector')['data']['config.yaml'])
        receiver = config['receivers']['postgresql']
        self.assertEqual(['oficina_db'], receiver['databases'])
        self.assertEqual('oficina_db', receiver['connect_database'])
        self.assertTrue(all(event['enabled'] is False for event in receiver['events'].values()))
        for name, pipeline in config['service']['pipelines'].items():
            if 'postgresql' in pipeline['receivers']:
                self.assertTrue(name.startswith('metrics'))
        self.assertNotIn('debug', config['exporters'])
        self.assertEqual({'included': ['postgresql.database.name']},
                         config['exporters']['prometheus/sql']['resource_constant_labels'])
        self.assertNotIn('resource_to_telemetry_conversion', config['exporters']['prometheus/sql'])

    def test_auth_patch_preserves_runtime_image_and_secret_inputs(self):
        patch_body = renderer.auth_patch()
        spec = patch_body['spec']['template']['spec']
        auth = next(x for x in spec['containers'] if x['name'] == 'auth')
        self.assertNotIn('image', auth)
        self.assertNotIn('envFrom', auth)
        self.assertNotIn('command', auth)
        self.assertNotIn('args', auth)
        self.assertNotIn('securityContext', spec)
        self.assertNotIn('replicas', patch_body['spec'])
        self.assertNotIn('HorizontalPodAutoscaler', json.dumps(patch_body))
        sidecar = next(x for x in spec['containers'] if x['name'] == 'auth-log-collector')
        self.assertIn('@sha256:', sidecar['image'])
        self.assertEqual(10001, sidecar['securityContext']['runAsUser'])
        self.assertEqual(1001, sidecar['securityContext']['runAsGroup'])
        logs = next(x for x in sidecar['volumeMounts'] if x['name'] == 'auth-logs')
        self.assertTrue(logs['readOnly'])
        self.assertFalse(any('hostPath' in x for x in spec['volumes']))

    def test_auth_collector_reads_only_auth_file_and_sets_service_name(self):
        config = renderer.auth_log_config()
        self.assertEqual(['/var/log/oficina/auth.json'], config['receivers']['filelog']['include'])
        attributes = config['processors']['resource/api-logs']['attributes']
        self.assertEqual('oficina-auth', next(x['value'] for x in attributes if x['key'] == 'service.name'))
        self.assertNotIn('postgresql', config['receivers'])

    def test_auth_ownership_and_unmanaged_settings_fail_closed(self):
        components.validate_auth(self.auth())
        for change in ['foreign-owner', 'security', 'foreign-sidecar', 'foreign-env',
                       'foreign-environment', 'invalid-marker', 'foreign-log-path']:
            deployment = copy.deepcopy(self.auth())
            spec = deployment['spec']['template']['spec']
            if change == 'foreign-owner': deployment['metadata']['labels']['app.kubernetes.io/part-of'] = 'other'
            if change == 'security': spec['automountServiceAccountToken'] = True
            if change == 'foreign-sidecar': spec['containers'].append({'name': 'auth-log-collector'})
            if change == 'foreign-env': spec['containers'][0]['env'] = [{'name': 'LOGGING_FILE_NAME', 'value': '/private/file'}]
            if change == 'foreign-environment': deployment['metadata']['labels']['oficina.fiap.local/environment'] = 'other'
            if change == 'invalid-marker': deployment['spec']['template']['metadata']['annotations'] = {renderer.MARKER: 'owned'}
            if change == 'foreign-log-path': spec['containers'][0]['volumeMounts'] = [{'name': 'foreign', 'mountPath': '/var/log/oficina'}]
            with self.assertRaises(ValueError): components.validate_auth(deployment)

    def test_managed_auth_accepts_existing_owned_mount_without_overwriting_runtime(self):
        deployment = self.auth()
        deployment['spec']['template']['metadata']['annotations'] = {renderer.MARKER: '0' * 64}
        deployment['spec']['template']['spec']['containers'][0]['volumeMounts'] = [
            {'name': 'auth-logs', 'mountPath': '/var/log/oficina'}]
        components.validate_auth(deployment)

    def test_monitor_file_contract_is_strict_and_not_echoed(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'monitor.env'
            values = {'DB_MONITOR_USER': 'oficina_monitor', 'DB_MONITOR_PASSWORD': 'a' * 64,
                      'DB_MONITOR_HOST': 'postgres.oficina-db-test-fase3.svc.cluster.local', 'DB_MONITOR_NAME': 'oficina_db'}
            path.write_text(''.join(k + '=' + v + '\n' for k, v in values.items()), encoding='utf-8')
            self.assertEqual(values, components.monitor_values(path))
            path.write_text(path.read_text() + 'DB_MONITOR_USER=administrator\n')
            with self.assertRaises(ValueError) as caught: components.monitor_values(path)
            self.assertNotIn('a' * 64, str(caught.exception))
        with self.assertRaises(ValueError): components.monitor_values(Path('relative.env'))

    def test_auth_discovery_remains_ready_pod_private_port_only(self):
        items = renderer.bundle()['items']
        prometheus = json.loads(next(x for x in items if x['kind'] == 'ConfigMap'
                               and x['metadata']['name'] == 'prometheus')['data']['prometheus.yaml'])
        job = next(x for x in prometheus['scrape_configs'] if x['job_name'] == 'oficina-auth')
        self.assertEqual('/metrics', job['metrics_path'])
        self.assertEqual(['oficina-fase3'], job['kubernetes_sd_configs'][0]['namespaces']['names'])
        self.assertTrue(any(x.get('regex') == 'auth-metrics' and x.get('action') == 'keep' for x in job['relabel_configs']))
        self.assertTrue(any(x.get('regex') == 'true' and x.get('action') == 'keep' for x in job['relabel_configs']))


    def test_unmanaged_auth_metrics_port_collision_is_rejected(self):
        for port in ({'name': 'auth-metrics', 'containerPort': 9999}, {'name': 'foreign', 'containerPort': 9091}):
            deployment = self.auth()
            deployment['spec']['template']['spec']['containers'][0]['ports'] = [port]
            with self.subTest(port=port), self.assertRaisesRegex(ValueError, 'metrics port'):
                components.validate_auth(deployment)


if __name__ == '__main__':
    unittest.main()
