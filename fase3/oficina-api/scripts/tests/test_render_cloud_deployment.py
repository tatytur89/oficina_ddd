"""Offline cloud configuration safety and namespace-isolation regression tests."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / 'render_cloud_deployment.py'
spec = importlib.util.spec_from_file_location('render_cloud_deployment', SOURCE)
renderer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(renderer)


def config(environment='dev'):
    return {'environment': environment, 'aws_region': 'sa-east-1', 'aws_account_id': '123456789012',
        'image': '123456789012.dkr.ecr.sa-east-1.amazonaws.com/oficina-api@sha256:' + 'a' * 64,
        'commit_sha': 'b' * 40, 'database': {'host': 'oficina.cluster-abc.sa-east-1.rds.amazonaws.com',
        'name': 'oficina_db', 'ca_config_map': 'rds-public-ca'},
        'jwks_uri': 'https://testapi.execute-api.sa-east-1.amazonaws.com/.well-known/jwks.json'}


class CloudDeploymentTest(unittest.TestCase):
    def items(self, candidate=None):
        result = renderer.render(candidate or config())
        return {item['kind']: item for item in result['items']}

    def test_renders_only_five_namespaced_resources_without_secrets_or_tools(self):
        candidate = config(); original = copy.deepcopy(candidate)
        with patch('subprocess.run', side_effect=AssertionError('Offline render must never execute tools')):
            result = renderer.render(candidate)
        self.assertEqual(original, candidate)
        self.assertEqual({'Deployment', 'Service', 'ConfigMap', 'HorizontalPodAutoscaler', 'ServiceAccount'}, {x['kind'] for x in result['items']})
        self.assertEqual(5, len(result['items']))
        self.assertTrue(all(x['metadata']['namespace'] == 'oficina-dev' for x in result['items']))
        self.assertNotIn('oficina-fase3', json.dumps(result))
        self.assertNotIn('oficina-api-secret', json.dumps(result))

    def test_immutable_image_commit_annotation_and_five_explicit_secret_refs(self):
        items = self.items(); template = items['Deployment']['spec']['template']; pod = template['spec']; api = pod['containers'][0]
        self.assertEqual(config()['image'], api['image'])
        self.assertEqual('IfNotPresent', api['imagePullPolicy'])
        self.assertEqual(config()['commit_sha'], template['metadata']['annotations']['oficina.fiap.cloud/commit-sha'])
        self.assertEqual([{'configMapRef': {'name': 'api-cloud'}}], api['envFrom'])
        self.assertEqual(set(renderer.SECRET_KEYS), {env['name'] for env in api['env']})
        for env in api['env']:
            self.assertNotIn('value', env)
            self.assertEqual({'name': 'api-runtime', 'key': env['name']}, env['valueFrom']['secretKeyRef'])
        self.assertNotIn('APP_COMMIT_SHA', items['ConfigMap']['data'], 'Runtime must expose actual embedded JAR/image provenance')

    def test_aws_profile_verify_full_ca_and_issuer_follow_environment(self):
        for environment, issuer in [('dev', 'homologacao'), ('prod', 'producao')]:
            with self.subTest(environment=environment):
                items = self.items(config(environment)); data = items['ConfigMap']['data']
                self.assertEqual('aws', data['SPRING_PROFILES_ACTIVE'])
                self.assertEqual('validate', data['SPRING_JPA_HIBERNATE_DDL_AUTO'])
                self.assertEqual('urn:oficina:auth:' + issuer, data['CLIENT_AUTH_ISSUER'])
                self.assertIn('sslmode=verify-full&sslrootcert=/etc/oficina/ca/root.crt', data['SPRING_DATASOURCE_URL'])
                template = items['Deployment']['spec']['template']; pod = template['spec']
                ca = next(volume for volume in pod['volumes'] if volume['name'] == 'database-ca')
                self.assertEqual({'name': 'rds-public-ca', 'items': [{'key': 'root.crt', 'path': 'root.crt'}]}, ca['configMap'])
                mount = next(mount for mount in pod['containers'][0]['volumeMounts'] if mount['name'] == 'database-ca')
                self.assertTrue(mount['readOnly'])
                digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
                self.assertEqual(digest, template['metadata']['annotations']['oficina.fiap.cloud/config-sha256'])

    def test_private_ports_management_probes_and_nonroot_hpa(self):
        items = self.items(); deployment = items['Deployment']; pod = deployment['spec']['template']['spec']; api = pod['containers'][0]
        self.assertEqual(2, deployment['spec']['replicas'])
        self.assertFalse(pod['automountServiceAccountToken'])
        self.assertFalse(items['ServiceAccount']['automountServiceAccountToken'])
        self.assertEqual('oficina-api', pod['serviceAccountName'])
        self.assertTrue(pod['securityContext']['runAsNonRoot'])
        self.assertEqual('RuntimeDefault', pod['securityContext']['seccompProfile']['type'])
        self.assertTrue(api['securityContext']['readOnlyRootFilesystem'])
        self.assertFalse(api['securityContext']['allowPrivilegeEscalation'])
        for probe in ('startupProbe', 'readinessProbe', 'livenessProbe'):
            self.assertEqual('management', api[probe]['httpGet']['port'])
        self.assertEqual('ClusterIP', items['Service']['spec']['type'])
        self.assertEqual({8080, 9090}, {port['port'] for port in items['Service']['spec']['ports']})
        self.assertFalse(any(port.get('hostPort') for port in api['ports']))
        self.assertFalse(any('hostPath' in volume for volume in pod['volumes']))
        hpa = items['HorizontalPodAutoscaler']['spec']
        self.assertEqual((2, 5), (hpa['minReplicas'], hpa['maxReplicas']))
        self.assertEqual(70, hpa['metrics'][0]['resource']['target']['averageUtilization'])

    def test_rejects_mutable_foreign_and_local_images(self):
        for image in ('oficina-api:local', config()['image'].replace('123456789012', '999999999999'),
                      config()['image'].replace('sa-east-1', 'us-east-1'), config()['image'].split('@')[0] + ':latest'):
            candidate = config(); candidate['image'] = image
            with self.subTest(image=image), self.assertRaises(ValueError): renderer.render(candidate)

    def test_rejects_local_unsafe_foreign_or_stage_prefixed_jwks(self):
        for uri in ('http://localhost:9091/.well-known/jwks.json',
                    config()['jwks_uri'].replace('sa-east-1', 'us-east-1'),
                    config()['jwks_uri'].replace('/.well-known', '/dev/.well-known'),
                    config()['jwks_uri'] + '?token=private', config()['jwks_uri'].replace('https://', 'https://user:private@')):
            candidate = config(); candidate['jwks_uri'] = uri
            with self.subTest(uri=uri), self.assertRaises(ValueError): renderer.render(candidate)

    def test_rejects_database_local_or_foreign_host_and_url_injection(self):
        for key, value in [('host', 'localhost'), ('host', 'postgres.oficina.svc.cluster.local'),
                           ('host', 'db.us-east-1.rds.amazonaws.com'), ('name', 'db?sslmode=disable'),
                           ('ca_config_map', '../private')]:
            candidate = config(); candidate['database'][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError): renderer.render(candidate)

    def test_rejects_unknown_secret_environment_and_invalid_provenance_fields(self):
        for key, value in [('password', 'must-not-render'), ('namespace', 'oficina-prod'),
                           ('issuer', 'urn:oficina:auth:local'), ('environment', 'local'),
                           ('commit_sha', 'snapshot'), ('aws_account_id', 'not-an-account')]:
            candidate = config(); candidate[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError): renderer.render(candidate)
        candidate = config(); candidate['database']['password'] = 'private'
        with self.assertRaises(ValueError): renderer.render(candidate)


if __name__ == '__main__':
    unittest.main()
