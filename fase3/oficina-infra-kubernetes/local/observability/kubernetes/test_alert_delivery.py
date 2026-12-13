"""Canary construction must never target or modify deployed application workloads."""
import hashlib
import json
import unittest
from unittest.mock import patch

import yaml
import check_alert_delivery as delivery

ID = '12345678-1234-4234-9234-123456789abc'


class AlertDeliveryCanaryTest(unittest.TestCase):
    def setUp(self):
        with patch.object(delivery.subprocess, 'run', side_effect=AssertionError('Building a canary must be offline')):
            self.manifest, self.name, self.sha = delivery.canary(ID)
        self.items = self.manifest['items']

    def test_rules_are_exact_source_bytes_and_sha_not_shortened_or_rewritten(self):
        source = (delivery.ROOT / 'prometheus/alerts.yaml').read_text(encoding='utf-8')
        config = next(item for item in self.items if item['kind'] == 'ConfigMap')
        self.assertEqual(source, config['data']['alerts.yaml'])
        self.assertEqual(hashlib.sha256(source.encode()).hexdigest(), self.sha)
        rules = yaml.safe_load(config['data']['alerts.yaml'])['groups'][0]['rules']
        self.assertEqual(delivery.ALERTS, {rule['alert'] for rule in rules})
        self.assertEqual(5, len(rules))
        for rule in rules:
            if rule['alert'] in {'OficinaFalhaProcessamentoOS', 'OficinaFalhaIntegracao'}:
                self.assertIn('[5m]', rule['expr'])

    def test_only_five_uniquely_named_owned_private_canary_resources_exist(self):
        self.assertEqual(5, len(self.items))
        self.assertEqual({'ConfigMap', 'Deployment', 'Service'}, {item['kind'] for item in self.items})
        self.assertEqual(5, len({(item['kind'], item['metadata']['name']) for item in self.items}))
        for item in self.items:
            self.assertTrue(item['metadata']['name'].startswith(self.name))
            self.assertEqual(delivery.NS, item['metadata']['namespace'])
            self.assertEqual(ID, item['metadata']['labels'][delivery.LABEL])
            self.assertTrue(all(item['metadata']['labels'].get(k) == value for k, value in delivery.OWNER.items()))
        self.assertNotIn('oficina-api', {item['metadata']['name'] for item in self.items})

    def test_isolated_prometheus_uses_only_synthetic_static_target_and_external_id(self):
        data = next(item for item in self.items if item['kind'] == 'ConfigMap')['data']
        config = json.loads(data['prometheus.yaml'])
        self.assertEqual({'validation_id': ID}, config['global']['external_labels'])
        self.assertEqual(['/etc/canary/alerts.yaml'], config['rule_files'])
        self.assertEqual([{'job_name': 'oficina-api', 'metrics_path': '/metrics',
            'static_configs': [{'targets': [self.name + '-emit:9095']}]}], config['scrape_configs'])
        self.assertNotIn('remote_write', config)
        self.assertNotIn('kubernetes_sd_configs', json.dumps(config))
        self.assertEqual([{'static_configs': [{'targets': ['alertmanager:9093']}]}], config['alerting']['alertmanagers'])

    def test_workloads_have_no_service_token_secret_host_access_or_public_service(self):
        for item in self.items:
            if item['kind'] == 'Service':
                self.assertEqual('ClusterIP', item['spec']['type'])
                self.assertFalse(any('nodePort' in port for port in item['spec']['ports']))
            if item['kind'] != 'Deployment': continue
            pod = item['spec']['template']['spec']
            self.assertIs(False, pod['automountServiceAccountToken'])
            self.assertTrue(pod['securityContext']['runAsNonRoot'])
            self.assertGreater(pod['securityContext']['runAsUser'], 0)
            self.assertEqual('RuntimeDefault', pod['securityContext']['seccompProfile']['type'])
            self.assertFalse(any(pod.get(field) for field in ('hostNetwork', 'hostPID', 'hostIPC')))
            self.assertFalse(any('hostPath' in volume or 'secret' in volume for volume in pod['volumes']))
            for container in pod['containers']:
                self.assertRegex(container['image'], r'@sha256:[0-9a-f]{64}$')
                self.assertTrue(container['securityContext']['readOnlyRootFilesystem'])
                self.assertFalse(container['securityContext']['allowPrivilegeEscalation'])
                self.assertEqual(['ALL'], container['securityContext']['capabilities']['drop'])
                self.assertTrue(all('hostPort' not in port for port in container['ports']))
                self.assertNotIn('envFrom', container)
                self.assertTrue(all('valueFrom' not in env for env in container.get('env', [])))
                self.assertTrue(next(m for m in container['volumeMounts'] if m['name'] == 'config')['readOnly'])

    def test_canary_names_and_selectors_cannot_match_real_api_discovery(self):
        for item in self.items:
            if item['kind'] != 'Deployment': continue
            labels = item['spec']['template']['metadata']['labels']
            self.assertEqual(ID, labels[delivery.LABEL])
            self.assertNotEqual('oficina-api', labels['app.kubernetes.io/name'])
            self.assertEqual(labels, item['spec']['selector']['matchLabels'])
            service = next(s for s in self.items if s['kind'] == 'Service' and s['metadata']['name'] == item['metadata']['name'])
            self.assertEqual(labels, service['spec']['selector'])
        second, other_name, other_sha = delivery.canary('87654321-4321-4321-8321-cba987654321')
        self.assertNotEqual(self.name, other_name)
        self.assertEqual(self.sha, other_sha)

    def test_invalid_validation_id_is_rejected_before_reading_sources(self):
        for candidate in ('', 'not-a-uuid', '../../oficina-api', 'private-token'):
            with self.subTest(candidate=candidate), patch.object(delivery.Path, 'read_text', side_effect=AssertionError('Invalid id must be rejected first')):
                with self.assertRaises(ValueError): delivery.canary(candidate)


if __name__ == '__main__':
    unittest.main()
