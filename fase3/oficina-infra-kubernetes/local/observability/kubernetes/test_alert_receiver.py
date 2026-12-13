"""Receiver privacy/lifecycle and private alert delivery bundle regression gates."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import alert_receiver as receiver
import alerts_bundle

VALIDATION = '12345678-1234-4234-9234-123456789abc'


def payload(status='firing', fingerprint='0123456789abcdef'):
    return {'alerts': [{'status': status, 'fingerprint': fingerprint,
        'labels': {'alertname': 'OficinaFalhaIntegracao', 'validation_id': VALIDATION,
            'cpf': '52998224725', 'Authorization': 'private-token'},
        'annotations': {'description': 'private SMTP password'}, 'generatorURL': 'http://private-url'}]}


class AlertReceiverTest(unittest.TestCase):
    def test_notifications_keep_only_allowlisted_fields_and_opaque_dedup(self):
        records = receiver.notifications(payload())
        self.assertEqual(1, len(records))
        record = records[0]
        self.assertEqual({'alertname', 'status', 'validation_id', 'dedup'}, set(record))
        self.assertEqual('OficinaFalhaIntegracao', record['alertname'])
        self.assertEqual(VALIDATION, record['validation_id'])
        self.assertRegex(record['dedup'], r'^[0-9a-f]{32}$')
        evidence = json.dumps(records)
        for private in ('52998224725', 'private-token', 'private SMTP password', 'private-url', '0123456789abcdef'):
            self.assertNotIn(private, evidence)
        resolved = receiver.notifications(payload('resolved'))
        self.assertEqual(record['dedup'], resolved[0]['dedup'])

    def test_malformed_or_unbounded_payloads_fail_closed(self):
        invalid = [None, [], {}, {'alerts': [payload()['alerts'][0]] * 101}]
        for field, value in (('status', 'unknown'), ('fingerprint', 'private-secret'), ('labels', {})):
            candidate = payload(); candidate['alerts'][0][field] = value; invalid.append(candidate)
        candidate = payload(); candidate['alerts'][0]['labels']['alertname'] = 'foreign'; invalid.append(candidate)
        candidate = payload(); candidate['alerts'][0]['labels']['validation_id'] = 'not-uuid'; invalid.append(candidate)
        for candidate in invalid:
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                receiver.notifications(candidate)

    def test_store_deduplicates_retries_preserves_lifecycle_and_reloads_without_private_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'events.json'
            store = receiver.EventStore(path)
            firing, resolved = receiver.notifications(payload()), receiver.notifications(payload('resolved'))
            store.add(firing); store.add(firing)
            self.assertEqual(1, len(store.events))
            store.add(resolved); store.add(resolved)
            self.assertEqual(['firing', 'resolved'], [entry['status'] for entry in store.events])
            restored = receiver.EventStore(path)
            self.assertEqual(list(store.events), list(restored.events))
            self.assertFalse(path.with_suffix('.tmp').exists())
            self.assertNotIn('private', path.read_text())

    def test_store_is_bounded_and_refuses_untrusted_persisted_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'events.json'
            store = receiver.EventStore(path)
            for index in range(receiver.MAX_EVENTS + 2):
                store.add(receiver.notifications(payload(fingerprint=f'{index:016x}')))
            self.assertEqual(receiver.MAX_EVENTS, len(store.events))
            self.assertEqual(receiver.MAX_EVENTS, len(receiver.EventStore(path).events))
            invalid = list(store.events)
            invalid[0] = dict(invalid[0], private='must not be accepted')
            path.write_text(json.dumps(invalid))
            with self.assertRaises(ValueError): receiver.EventStore(path)

    def test_bundle_only_internal_pinned_nonroot_delivery_and_source_config_hashes(self):
        manifest = alerts_bundle.bundle()
        def item(kind, name):
            return next(entry for entry in manifest['items'] if entry['kind'] == kind and entry['metadata']['name'] == name)
        config = json.loads(item('ConfigMap', 'alertmanager')['data']['config.yaml'])
        self.assertEqual(['alertname', 'validation_id'], config['route']['group_by'])
        webhook = config['receivers'][0]['webhook_configs'][0]
        self.assertEqual('http://oficina-alert-receiver:9094/alerts', webhook['url'])
        self.assertTrue(webhook['send_resolved'])
        self.assertEqual(100, webhook['max_alerts'])
        for name in ('alertmanager', 'oficina-alert-receiver'):
            template = item('Deployment', name)['spec']['template']
            pod = template['spec']; container = pod['containers'][0]
            self.assertIs(False, pod['automountServiceAccountToken'])
            self.assertTrue(pod['securityContext']['runAsNonRoot'])
            self.assertTrue(container['securityContext']['readOnlyRootFilesystem'])
            self.assertFalse(container['securityContext']['allowPrivilegeEscalation'])
            self.assertEqual(['ALL'], container['securityContext']['capabilities']['drop'])
            self.assertRegex(container['image'], r'@sha256:[0-9a-f]{64}$')
            self.assertFalse(any(port.get('hostPort') for port in container['ports']))
            self.assertFalse(any('hostPath' in volume for volume in pod['volumes']))
            self.assertEqual('ClusterIP', item('Service', name)['spec']['type'])
            expected = hashlib.sha256(json.dumps(item('ConfigMap', name)['data'], sort_keys=True).encode()).hexdigest()
            self.assertEqual(expected, template['metadata']['annotations']['oficina.fiap.local/config-sha'])
        prometheus = json.loads(item('ConfigMap', 'prometheus')['data']['prometheus.yaml'])
        self.assertEqual({'alertmanagers': [{'static_configs': [{'targets': ['alertmanager:9093']}]}]}, prometheus['alerting'])


if __name__ == '__main__':
    unittest.main()
