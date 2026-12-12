"""Offline least-privilege, verified TLS and additive resource-dashboard contracts."""
import hashlib
import json
import unittest
from unittest.mock import patch

import resource_bundle as bundle
import resources


class ResourceCollectionTest(unittest.TestCase):
    def setUp(self):
        self.manifest = bundle.bundle({name + '.crt': 'public-' + name for name in bundle.NODES})

    def item(self, kind, name, manifest=None):
        return next(item for item in (manifest or self.manifest)['items'] if item['kind'] == kind and item['metadata']['name'] == name)

    def test_cluster_role_only_discovers_nodes_and_reads_owned_node_metrics(self):
        role = self.item('ClusterRole', bundle.ROLE)
        self.assertEqual([{'apiGroups': [''], 'resources': ['nodes'], 'verbs': ['get', 'list', 'watch']},
            {'apiGroups': [''], 'resources': ['nodes/metrics'], 'resourceNames': bundle.NODES, 'verbs': ['get']}], role['rules'])
        forbidden = {'nodes/proxy', 'pods/log', 'pods/exec', 'secrets', '*'}
        for rule in role['rules']:
            self.assertFalse(forbidden.intersection(rule['resources']))
            self.assertTrue(set(rule['verbs']) <= {'get', 'list', 'watch'})
        binding = self.item('ClusterRoleBinding', bundle.ROLE)
        self.assertEqual([{'kind': 'ServiceAccount', 'name': 'prometheus', 'namespace': bundle.NS}], binding['subjects'])
        self.assertEqual({'apiGroup': 'rbac.authorization.k8s.io', 'kind': 'ClusterRole', 'name': bundle.ROLE}, binding['roleRef'])

    def test_two_scoped_https_jobs_require_pinned_node_names_ca_and_projected_token(self):
        config = json.loads(self.item('ConfigMap', 'prometheus')['data']['prometheus.yaml'])
        jobs = [job for job in config['scrape_configs'] if job['job_name'].startswith('oficina-kubelet-')]
        self.assertEqual(2, len(jobs))
        for node in bundle.NODES:
            job = next(job for job in jobs if job['job_name'] == 'oficina-kubelet-' + node)
            self.assertEqual('https', job['scheme'])
            self.assertEqual('/metrics/resource', job['metrics_path'])
            self.assertEqual({'ca_file': '/etc/kubelet-trust/' + node + '.crt', 'server_name': node}, job['tls_config'])
            self.assertEqual({'type': 'Bearer', 'credentials_file': '/var/run/secrets/kubernetes.io/serviceaccount/token'}, job['authorization'])
            self.assertNotIn('credentials', job['authorization'])
            self.assertEqual([{'role': 'node'}], job['kubernetes_sd_configs'])
            self.assertIn({'source_labels': ['__meta_kubernetes_node_name'], 'regex': node, 'action': 'keep'}, job['relabel_configs'])
            self.assertIn({'source_labels': ['__meta_kubernetes_node_address_InternalIP'], 'regex': '([0-9.]+)', 'target_label': '__address__', 'replacement': '$1:10250'}, job['relabel_configs'])
            self.assertEqual([{'source_labels': ['__name__'], 'regex': bundle.METRICS, 'action': 'keep'}], job['metric_relabel_configs'])

    def test_dashboard_is_additive_and_assets_readonly_without_new_images(self):
        data = self.item('ConfigMap', 'grafana')['data']
        self.assertEqual(18, len(json.loads(data['dashboard.json'])['panels']))
        self.assertEqual(8, len(json.loads(data['resources.json'])['panels']))
        self.assertEqual({'prometheus', 'grafana', 'loki', 'tempo', 'otel-collector'},
            {item['metadata']['name'] for item in self.manifest['items'] if item['kind'] == 'Deployment'})
        pod = self.item('Deployment', 'grafana')['spec']['template']['spec']
        for filename in ('dashboard.json', 'resources.json'):
            mounts = [mount for mount in pod['containers'][0]['volumeMounts'] if mount.get('subPath') == filename]
            self.assertEqual(1, len(mounts))
            self.assertTrue(mounts[0]['readOnly'])
        self.assertFalse(any(item['kind'] == 'Secret' for item in self.manifest['items']))

    def test_config_hashes_match_and_trust_rotation_rolls_prometheus_only(self):
        rotated = bundle.bundle({name + '.crt': 'rotated-' + name for name in bundle.NODES})
        for name in ('prometheus', 'grafana'):
            template = self.item('Deployment', name)['spec']['template']
            data = self.item('ConfigMap', name)['data']
            expected = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
            self.assertEqual(expected, template['metadata']['annotations']['oficina.fiap.local/config-sha'])
        old = self.item('Deployment', 'prometheus')['spec']['template']
        new = self.item('Deployment', 'prometheus', rotated)['spec']['template']
        self.assertNotEqual(old['metadata']['annotations']['oficina.fiap.local/trust-sha'], new['metadata']['annotations']['oficina.fiap.local/trust-sha'])
        self.assertEqual(self.item('Deployment', 'grafana'), self.item('Deployment', 'grafana', rotated))
        mounts = old['spec']['containers'][0]['volumeMounts']
        self.assertIn({'name': 'kubelet-trust', 'mountPath': '/etc/kubelet-trust', 'readOnly': True}, mounts)

    def test_bundle_rejects_unowned_trust_names(self):
        for trust in ({}, {'foreign.crt': 'public'}):
            with self.subTest(trust=trust), self.assertRaises(ValueError):
                bundle.bundle(trust)

    def trust(self, names, pem):
        calls = []
        def command(args, **kwargs):
            calls.append(args)
            if args[:2] == ['docker', 'inspect']:
                return json.dumps([{'Name': '/' + names[args[2]]}])
            self.assertEqual(['docker', 'exec', args[2], 'cat', '/var/lib/kubelet/pki/kubelet.crt'], args)
            return pem
        with patch.object(resources.subprocess, 'check_output', side_effect=command):
            return resources.public_trust(list(names))

    def test_public_trust_rejects_nonpem_private_keys_and_oversized_input(self):
        for pem in ('not PEM', '-----BEGIN PRIVATE KEY-----secret-----END PRIVATE KEY-----',
                    '-----BEGIN CERTIFICATE-----AA==-----END CERTIFICATE-----\n-----BEGIN PRIVATE KEY-----key', 'x' * 65537):
            with self.subTest(size=len(pem)), self.assertRaises(ValueError):
                self.trust({'node-a': bundle.NODES[0]}, pem)

    def test_public_trust_requires_both_owned_nodes_and_refuses_bad_name_before_read(self):
        with patch.object(resources.subprocess, 'check_output', return_value=json.dumps([{'Name': '/foreign-node'}])) as command:
            with self.assertRaisesRegex(ValueError, 'allowlist'):
                resources.public_trust(['node-a'])
            self.assertEqual(1, command.call_count)
        with self.assertRaisesRegex(ValueError, 'missing'):
            resources.public_trust([])


if __name__ == '__main__':
    unittest.main()
