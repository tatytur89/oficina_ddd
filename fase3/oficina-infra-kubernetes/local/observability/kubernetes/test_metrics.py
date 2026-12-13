"""Offline safety and multi-replica metric contracts; never contacts Kubernetes."""
import hashlib
import io
import tarfile
import json
from pathlib import Path
import unittest
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import metrics


class MetricsBundleTest(unittest.TestCase):
    def setUp(self):
        with patch.object(metrics.subprocess, 'run', side_effect=AssertionError('offline render invoked a command')):
            self.manifest = metrics.bundle()
        self.items = self.manifest['items']

    def item(self, kind, name):
        return next(x for x in self.items if x['kind'] == kind and x['metadata']['name'] == name)

    def test_rbac_is_pods_only_in_application_namespace(self):
        self.assertFalse(any(x['kind'] in {'ClusterRole', 'ClusterRoleBinding'} for x in self.items))
        roles = [x for x in self.items if x['kind'] == 'Role']
        self.assertEqual(1, len(roles))
        self.assertEqual('oficina-fase3', roles[0]['metadata']['namespace'])
        self.assertEqual([{'apiGroups': [''], 'resources': ['pods'], 'verbs': ['get', 'list', 'watch']}], roles[0]['rules'])
        binding = self.item('RoleBinding', 'oficina-metrics-reader')
        self.assertEqual('oficina-fase3', binding['metadata']['namespace'])
        self.assertEqual({'apiGroup': 'rbac.authorization.k8s.io', 'kind': 'Role', 'name': roles[0]['metadata']['name']}, binding['roleRef'])
        self.assertEqual([{'kind': 'ServiceAccount', 'name': 'prometheus', 'namespace': metrics.NS}], binding['subjects'])

    def test_workloads_are_nonroot_internal_and_without_host_access(self):
        self.assertEqual({'prometheus', 'grafana'}, {x['metadata']['name'] for x in self.items if x['kind'] == 'Deployment'})
        self.assertFalse(any(x['kind'] in {'Ingress', 'IngressRoute', 'NodePort'} for x in self.items))
        for name in ('prometheus', 'grafana'):
            with self.subTest(workload=name):
                deployment = self.item('Deployment', name)
                pod = deployment['spec']['template']['spec']
                self.assertTrue(pod['securityContext']['runAsNonRoot'])
                self.assertGreater(pod['securityContext']['runAsUser'], 0)
                self.assertEqual('RuntimeDefault', pod['securityContext']['seccompProfile']['type'])
                for field in ('hostNetwork', 'hostPID', 'hostIPC'):
                    self.assertFalse(pod.get(field, False))
                self.assertTrue(all('hostPath' not in volume for volume in pod['volumes']))
                self.assertEqual(name == 'prometheus', pod['automountServiceAccountToken'])
                container = pod['containers'][0]
                self.assertFalse(container['securityContext']['allowPrivilegeEscalation'])
                self.assertEqual(['ALL'], container['securityContext']['capabilities']['drop'])
                self.assertTrue(all(not port.get('hostPort') for port in container['ports']))
                self.assertIn('readinessProbe', container)
                self.assertIn('livenessProbe', container)
                service = self.item('Service', name)
                self.assertEqual('ClusterIP', service['spec']['type'])
                self.assertEqual(deployment['spec']['selector']['matchLabels'], service['spec']['selector'])

    def test_secret_is_only_referenced_not_rendered(self):
        self.assertFalse(any(x['kind'] == 'Secret' for x in self.items))
        pod = self.item('Deployment', 'grafana')['spec']['template']['spec']
        env = {value['name']: value for value in pod['containers'][0]['env']}
        self.assertEqual({'name': 'GF_SECURITY_ADMIN_PASSWORD', 'valueFrom': {'secretKeyRef': {'name': metrics.SECRET, 'key': 'password'}}}, env['GF_SECURITY_ADMIN_PASSWORD'])
        self.assertEqual('Viewer', env['GF_AUTH_ANONYMOUS_ORG_ROLE']['value'])
        self.assertEqual('false', env['GF_USERS_ALLOW_SIGN_UP']['value'])

    def test_discovery_keeps_only_ready_running_api_management_ports(self):
        config = json.loads(self.item('ConfigMap', 'prometheus')['data']['prometheus.yaml'])
        self.assertEqual(1, len(config['scrape_configs']))
        scrape = config['scrape_configs'][0]
        self.assertEqual('/actuator/prometheus', scrape['metrics_path'])
        self.assertEqual([{'role': 'pod', 'namespaces': {'names': ['oficina-fase3']}}], scrape['kubernetes_sd_configs'])
        keep = {tuple(rule['source_labels']): rule['regex'] for rule in scrape['relabel_configs'] if rule.get('action') == 'keep'}
        self.assertEqual({('__meta_kubernetes_pod_label_app_kubernetes_io_name',): 'oficina-api',
                          ('__meta_kubernetes_pod_container_port_name',): 'management',
                          ('__meta_kubernetes_pod_ready',): 'true',
                          ('__meta_kubernetes_pod_phase',): 'Running'}, keep)

    def test_dashboard_is_metrics_only_and_does_not_sum_global_sql_per_replica(self):
        config = self.item('ConfigMap', 'grafana')['data']
        dashboard = json.loads(config['dashboard.json'])
        self.assertEqual(15, len(dashboard['panels']))
        self.assertEqual('oficina-kubernetes-local', dashboard['uid'])
        self.assertTrue(all(panel['datasource']['uid'] == 'prometheus' for panel in dashboard['panels']))
        sources = json.loads(config['datasources.yaml'])['datasources']
        self.assertEqual(['prometheus'], [source['uid'] for source in sources])
        expressions = [target.get('expr', '') for panel in dashboard['panels'] for target in panel.get('targets', [])]
        for metric in ('oficina_os_criadas_dia', 'oficina_os_tempo_status_os_seconds', 'oficina_os_tempo_status_os_amostras'):
            matched = [expression for expression in expressions if metric in expression]
            self.assertTrue(matched, metric)
            self.assertTrue(all(expression.strip().startswith('max') for expression in matched), matched)
        # Source dashboard also contains log/trace panels: rendering must not modify it.
        original = json.loads((metrics.ROOT / 'grafana/dashboards/oficina-operacao-local.json').read_text(encoding='utf-8'))
        self.assertGreater(len(original['panels']), len(dashboard['panels']))

    def test_images_are_digest_pinned_and_config_rollout_hashes_match(self):
        for name in ('prometheus', 'grafana'):
            with self.subTest(workload=name):
                deployment = self.item('Deployment', name)
                template = deployment['spec']['template']
                self.assertRegex(template['spec']['containers'][0]['image'], r'@sha256:[0-9a-f]{64}$')
                data = self.item('ConfigMap', name)['data']
                expected = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
                self.assertEqual(expected, template['metadata']['annotations']['oficina.fiap.local/config-sha'])
                changed = dict(data, **{'extra': 'configuration change'})
                self.assertNotEqual(expected, hashlib.sha256(json.dumps(changed, sort_keys=True).encode()).hexdigest())


class ClusterOwnershipTest(unittest.TestCase):
    def check_rejected(self, *, plugin=False, engine='owned-engine', nodes='node-a node-b'):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            generated = root / '.generated'
            generated.mkdir()
            kubeconfig = generated / 'kubeconfig'
            kubeconfig.write_text('fixture')
            (generated / 'owner.json').write_text(json.dumps({'name': 'oficina-local-fase3', 'status': 'ready',
                'root': str(root), 'engine_id': 'owned-engine', 'node_ids': ['node-a', 'node-b']}))
            calls = []
            def command(args, **kwargs):
                calls.append(args)
                if args[0] == 'kubectl' and 'config' in args:
                    output = json.dumps({'current-context': metrics.CONTEXT,
                        'clusters': [{'cluster': {'server': 'https://127.0.0.1:12345'}}],
                        'users': [{'user': {'exec': {'command': 'untrusted'}}}] if plugin else []})
                elif args[:2] == ['docker', 'info']:
                    output = engine
                elif args[:2] == ['docker', 'ps']:
                    output = nodes
                else:
                    self.fail('Ownership rejection must precede cluster API contact or mutation: ' + repr(args))
                return SimpleNamespace(returncode=0, stdout=output)
            with patch.object(metrics.subprocess, 'run', side_effect=command):
                with self.assertRaises(ValueError):
                    metrics.verify_cluster(['kubectl', '--kubeconfig', str(kubeconfig), '--context', metrics.CONTEXT], kubeconfig)
            self.assertFalse(any('apply' in args or 'create' in args or 'get' in args for args in calls))
            if plugin:
                self.assertFalse(any(args[0] == 'docker' for args in calls))

    def test_external_credentials_rejected_before_live_api(self):
        self.check_rejected(plugin=True)

    def test_different_docker_engine_cannot_adopt_cluster(self):
        self.check_rejected(engine='foreign-engine')

    def test_different_node_container_ids_cannot_adopt_cluster(self):
        self.check_rejected(nodes='node-a foreign-node')


class CachedArchiveTest(unittest.TestCase):
    def test_docker_hub_repository_normalizes_official_and_namespaced_images(self):
        digest = 'a' * 64
        self.assertEqual('docker.io/library/python', metrics.docker_hub_repository('python:3.13-alpine@sha256:' + digest))
        self.assertEqual('docker.io/prom/prometheus', metrics.docker_hub_repository('prom/prometheus:v3.16.0@sha256:' + digest))
        self.assertEqual('docker.io/prom/alertmanager', metrics.docker_hub_repository('prom/alertmanager:v0.35.1@sha256:' + digest))

    def test_bare_official_image_archive_uses_library_namespace_without_rewriting_blobs(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'python.tar'
            output = Path(directory) / 'python-named.tar'
            pinned_image, before = self.archive(source)
            digest = pinned_image.split('@sha256:')[1]
            metrics.name_cached_archive(source, output, 'python:3.13-alpine@sha256:' + digest)
            with tarfile.open(output) as archive:
                root = json.load(archive.extractfile('index.json'))
                self.assertEqual('docker.io/library/python@sha256:' + digest,
                                 root['manifests'][0]['annotations']['io.containerd.image.name'])
                for name, data in before.items():
                    if name != 'index.json':
                        self.assertEqual(data, archive.extractfile(name).read())

    def archive(self, path, *, tamper=False, wrong_root=False):
        config = b'{"architecture":"amd64","os":"linux"}'
        config_digest = hashlib.sha256(config).hexdigest()
        manifest = json.dumps({'schemaVersion': 2, 'config': {'digest': 'sha256:' + config_digest}}).encode()
        manifest_digest = hashlib.sha256(manifest).hexdigest()
        pinned = json.dumps({'schemaVersion': 2, 'manifests': [{'digest': 'sha256:' + manifest_digest,
            'platform': {'os': 'linux', 'architecture': 'amd64'}}]}).encode()
        digest = hashlib.sha256(pinned).hexdigest()
        root = {'schemaVersion': 2, 'manifests': [{'digest': 'sha256:' + ('0' * 64 if wrong_root else digest),
            'annotations': {'org.opencontainers.image.ref.name': 'fixture:latest'}}]}
        entries = {'index.json': json.dumps(root).encode(), 'oci-layout': b'{"imageLayoutVersion":"1.0.0"}',
            'blobs/sha256/' + config_digest: config, 'blobs/sha256/' + manifest_digest: manifest,
            'blobs/sha256/' + digest: pinned + (b'tampered' if tamper else b'')}
        with tarfile.open(path, 'w') as archive:
            for name, content in entries.items():
                info = tarfile.TarInfo(name)
                info.size = len(content)
                archive.addfile(info, io.BytesIO(content))
        return 'prom/prometheus:v3.16.0@sha256:' + digest, entries

    def test_names_pinned_oci_root_without_rewriting_any_content_blob(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source.tar'
            output = Path(directory) / 'named.tar'
            image, before = self.archive(source)
            source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
            metrics.name_cached_archive(source, output, image)
            with tarfile.open(output) as archive:
                after = {entry.name: archive.extractfile(entry).read() for entry in archive if entry.isfile()}
            self.assertEqual(set(before), set(after))
            for name, content in before.items():
                if name != 'index.json':
                    self.assertEqual(content, after[name], name)
                    if name.startswith('blobs/sha256/'):
                        self.assertEqual(name.split('/')[-1], hashlib.sha256(after[name]).hexdigest())
            root = json.loads(after['index.json'])
            descriptor = root['manifests'][0]
            self.assertEqual('sha256:' + image.split('@sha256:')[1], descriptor['digest'])
            self.assertEqual('docker.io/prom/prometheus@sha256:' + image.split('@sha256:')[1], descriptor['annotations']['io.containerd.image.name'])
            self.assertEqual('fixture:latest', descriptor['annotations']['org.opencontainers.image.ref.name'])
            self.assertEqual(source_hash, hashlib.sha256(source.read_bytes()).hexdigest())

    def test_rejects_tampered_pinned_index_blob(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source.tar'
            image, _ = self.archive(source, tamper=True)
            with self.assertRaisesRegex(ValueError, 'pinned digest'):
                metrics.name_cached_archive(source, Path(directory) / 'named.tar', image)

    def test_rejects_archive_root_not_bound_to_pinned_index(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source.tar'
            image, _ = self.archive(source, wrong_root=True)
            with self.assertRaisesRegex(ValueError, 'archive root'):
                metrics.name_cached_archive(source, Path(directory) / 'named.tar', image)


if __name__ == '__main__':
    unittest.main()
