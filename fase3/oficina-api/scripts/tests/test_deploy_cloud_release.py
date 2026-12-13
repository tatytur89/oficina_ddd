"""Offline cloud delivery trust boundaries; no credentials, Docker or Kubernetes calls."""
import copy
from contextlib import ExitStack
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path: sys.path.insert(0, str(SCRIPTS))
import deploy_cloud_release as cloud

COMMIT = 'b' * 40
ACCOUNT = '123456789012'
REGION = 'sa-east-1'
BASE = 'oficina-dev'
CLUSTER = f'arn:aws:eks:{REGION}:{ACCOUNT}:cluster/{BASE}'
LABELS = {'app.kubernetes.io/part-of': 'oficina-ddd', 'oficina.fiap.cloud/environment': 'dev'}


def config():
    return {'environment': 'dev', 'aws_region': REGION, 'aws_account_id': ACCOUNT,
        'cluster_name': BASE, 'ecr_repository': f'{ACCOUNT}.dkr.ecr.{REGION}.amazonaws.com/{BASE}/oficina-api',
        'deployment_role_arn': f'arn:aws:iam::{ACCOUNT}:role/{BASE}-github-api-deploy',
        'database': {'host': f'{BASE}-postgres.abc.{REGION}.rds.amazonaws.com', 'name': 'oficina_db', 'ca_config_map': 'rds-ca'},
        'jwks_uri': f'https://testapi.execute-api.{REGION}.amazonaws.com/.well-known/jwks.json',
        'vpc_id': 'vpc-abcdef01', 'target_group_arn': f'arn:aws:elasticloadbalancing:{REGION}:{ACCOUNT}:targetgroup/{BASE}-api/1234567890abcdef'}


def migrations():
    return [{'kind': 'ConfigMap', 'metadata': {'name': 'migrations', 'namespace': 'oficina-dev', 'labels': LABELS}, 'data': {}},
        {'kind': 'Job', 'metadata': {'name': 'migration-job', 'namespace': 'oficina-dev', 'labels': LABELS},
         'spec': {'template': {'spec': {'containers': [{'image': 'postgres@sha256:' + 'c' * 64}]}}}}]


class FakeCommands:
    def __init__(self, owner=True, credentials=True, identity=True):
        self.calls = []; self.owner = owner; self.credentials = credentials; self.identity = identity
    def __call__(self, args, data=None, timeout=180):
        self.calls.append((args, data))
        if args[:3] == ['aws', 'sts', 'get-caller-identity']:
            return json.dumps({'Account': ACCOUNT, 'Arn': f'arn:aws:sts::{ACCOUNT}:assumed-role/{BASE}-github-api-deploy/session' if self.identity else 'foreign'})
        if args[:3] == ['aws', 'eks', 'describe-cluster']:
            return json.dumps({'cluster': {'arn': CLUSTER, 'status': 'ACTIVE', 'resourcesVpcConfig': {'vpcId': 'vpc-abcdef01'}}})
        if args[:3] == ['aws', 'eks', 'update-kubeconfig']: return ''
        if 'api-cloud-owner' in args:
            return json.dumps({'immutable': self.owner, 'metadata': {'labels': LABELS}, 'data': {'cluster_arn': CLUSTER, 'vpc_id': 'vpc-abcdef01', 'environment': 'dev'}})
        if 'secret' in args:
            if not self.credentials: return ''
            return '\n'.join(cloud.SECRET_KEYS if 'api-runtime' in args else ['PGUSER', 'PGPASSWORD'])
        if 'configmap' in args and 'rds-ca' in args: return json.dumps({'data': {'root.crt': '-----BEGIN CERTIFICATE-----public-only'}})
        if 'get' in args: return ''
        return ''


class CloudReleaseTest(unittest.TestCase):
    def test_contract_accepts_matching_environment_and_rejects_cross_environment_inputs(self):
        cloud.validate_config(config(), 'dev', COMMIT)
        for field, value in [('environment', 'prod'), ('cluster_name', 'oficina-prod'),
            ('deployment_role_arn', f'arn:aws:iam::{ACCOUNT}:role/oficina-prod-github-api-deploy'),
            ('ecr_repository', f'{ACCOUNT}.dkr.ecr.{REGION}.amazonaws.com/oficina-prod/oficina-api'),
            ('target_group_arn', f'arn:aws:elasticloadbalancing:{REGION}:{ACCOUNT}:targetgroup/oficina-prod-api/1234567890abcdef')]:
            candidate = config(); candidate[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError): cloud.validate_config(candidate, 'dev', COMMIT)
        candidate = config(); candidate['database']['host'] = f'oficina-prod-postgres.abc.{REGION}.rds.amazonaws.com'
        with self.assertRaises(ValueError): cloud.validate_config(candidate, 'dev', COMMIT)

    def test_foreign_account_region_or_target_arn_and_unknown_secret_fields_rejected(self):
        for field, value in [('deployment_role_arn', f'arn:aws:iam::999999999999:role/{BASE}-github-api-deploy'),
            ('target_group_arn', config()['target_group_arn'].replace(REGION, 'us-east-1')), ('password', 'private')]:
            candidate = config(); candidate[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError): cloud.validate_config(candidate, 'dev', COMMIT)

    def test_owner_and_credential_preflight_stop_before_registry_or_mutations(self):
        for owner, credentials in ((False, True), (True, False)):
            run = FakeCommands(owner=owner, credentials=credentials)
            with self.subTest(owner=owner, credentials=credentials), tempfile.TemporaryDirectory() as directory, patch.object(cloud, 'registry_image') as registry:
                with self.assertRaises(ValueError): cloud.deliver(run, config(), Path(directory), {}, {}, COMMIT, Path(directory) / 'fresh-kubeconfig')
                registry.assert_not_called()
                self.assertFalse(any('apply' in args or 'create' in args for args, data in run.calls))
                for args, data in run.calls:
                    self.assertNotIn('namespace', args)
                    if 'secret' in args:
                        self.assertTrue(any(value.startswith('go-template=') for value in args))
                        self.assertNotIn('json', args)

    def test_wrong_oidc_identity_stops_before_eks_or_kubernetes(self):
        run = FakeCommands(identity=False)
        with tempfile.TemporaryDirectory() as directory, self.assertRaises(ValueError):
            cloud.deliver(run, config(), Path(directory), {}, {}, COMMIT, Path(directory) / 'kubeconfig')
        self.assertEqual(1, len(run.calls))

    def test_migration_failure_prevents_application_rollout_and_binding_apply(self):
        run = FakeCommands()
        with tempfile.TemporaryDirectory() as directory, patch.object(cloud, 'migration', return_value=migrations()), patch.object(cloud, 'registry_image', return_value=config()['ecr_repository'] + '@sha256:' + 'a' * 64), patch.object(cloud, 'wait_job', side_effect=RuntimeError('Schema migration failed')):
            with self.assertRaisesRegex(RuntimeError, 'migration failed'):
                cloud.deliver(run, config(), Path(directory), {}, {}, COMMIT, Path(directory) / 'kubeconfig')
        writes = [(args, json.loads(data)) for args, data in run.calls if data and ('apply' in args or 'create' in args) and '--dry-run=server' not in args]
        self.assertEqual(['ConfigMap', 'Job'], [obj['kind'] for args, obj in writes])
        self.assertFalse(any('rollout' in args for args, data in run.calls))

    def test_wait_job_failed_condition_does_not_sleep_or_claim_success(self):
        run = lambda args: json.dumps({'status': {'conditions': [{'type': 'Failed', 'status': 'True'}]}})
        with patch.object(cloud.time, 'sleep') as sleep, self.assertRaisesRegex(RuntimeError, 'rollout was not started'):
            cloud.wait_job(['kubectl'], run, 'migration-job')
        sleep.assert_not_called()

    def test_registry_rejects_config_digest_or_manifest_hash_mismatch_without_loading_image(self):
        expected = 'sha256:' + 'a' * 64
        for wrong_config, wrong_hash in ((True, False), (False, True)):
            raw = json.dumps({'schemaVersion': 2, 'config': {'digest': 'sha256:' + ('c' if wrong_config else 'a') * 64}})
            digest = 'sha256:' + ('0' * 64 if wrong_hash else hashlib.sha256(raw.encode()).hexdigest())
            calls = []
            def run(args, *a, **kwargs):
                calls.append(args)
                return json.dumps({'images': [{'imageManifest': raw, 'imageId': {'imageDigest': digest}}]})
            with self.subTest(wrong_config=wrong_config, wrong_hash=wrong_hash), patch.object(cloud, 'expected_config_digest', return_value=expected), self.assertRaisesRegex(ValueError, 'tested Docker configuration'):
                cloud.registry_image(run, config(), Path('unused'), {'image': {'tag': 'local-tag'}}, COMMIT)
            self.assertTrue(all(args[0] == 'aws' and 'batch-get-image' in args for args in calls))

    def test_registry_reuses_only_the_digest_of_the_verified_config(self):
        expected = 'sha256:' + 'a' * 64
        raw = json.dumps({'schemaVersion': 2, 'config': {'digest': expected}})
        digest = 'sha256:' + hashlib.sha256(raw.encode()).hexdigest()
        calls = []
        def run(args, *a, **kwargs):
            calls.append(args)
            return json.dumps({'images': [{'imageManifest': raw, 'imageId': {'imageDigest': digest}}]})
        with patch.object(cloud, 'expected_config_digest', return_value=expected):
            result = cloud.registry_image(run, config(), Path('unused'), {'image': {'tag': 'unused'}}, COMMIT)
        self.assertEqual(config()['ecr_repository'] + '@' + digest, result)
        self.assertEqual(1, len(calls))
        self.assertIn('batch-get-image', calls[0])

    def test_validate_only_cli_invokes_no_external_commands_or_credential_access(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); file = root / 'cloud.json'; file.write_text(json.dumps(config()))
            argv = ['deploy_cloud_release', '--config', str(file), '--release-dir', directory,
                '--expected-commit', COMMIT, '--environment', 'dev', '--validate-only']
            with patch.object(sys, 'argv', argv), patch.object(cloud, 'validate_release', return_value=({}, {})), patch.object(cloud, 'migration', return_value=migrations()), patch.object(cloud.subprocess, 'run', side_effect=AssertionError('External command forbidden')), patch.object(cloud, 'deliver', side_effect=AssertionError('Delivery forbidden')), patch('sys.stdout', new_callable=io.StringIO) as output:
                cloud.main()
            self.assertIn('validated offline', output.getvalue())

    def test_command_failure_never_relays_native_secret_output(self):
        with patch.object(cloud.subprocess, 'run', return_value=SimpleNamespace(returncode=1, stdout='private token', stderr='password=secret')):
            with self.assertRaises(RuntimeError) as failure: cloud.Commands({})(['aws', 'fixture'])
        self.assertNotIn('private token', str(failure.exception))
        self.assertNotIn('password=secret', str(failure.exception))

    def test_completed_job_is_reused_only_when_managed_spec_still_matches(self):
        from cloud_migrations import render
        from test_cloud_migrations import migrations as bundle
        candidate = cloud.app_config(config(), 'a' * 40)
        expected = render(candidate, bundle(), 'a' * 40)[1]
        current = copy.deepcopy(expected)
        current['status'] = {'conditions': [{'type': 'Complete', 'status': 'True'}]}
        current['spec']['template']['spec']['dnsPolicy'] = 'ClusterFirst'
        cloud.validate_existing_job(expected, current)
        for field in ('command', 'env', 'volumes'):
            tampered = copy.deepcopy(current)
            pod = tampered['spec']['template']['spec']
            if field == 'command': pod['containers'][0]['command'] = ['true']
            if field == 'env': pod['containers'][0]['env'][0]['value'] = 'other-database'
            if field == 'volumes': pod['volumes'][0]['configMap']['name'] = 'other-sql'
            with self.subTest(field=field), self.assertRaises(ValueError):
                cloud.validate_existing_job(expected, tampered)

    def test_successful_flow_waits_for_migration_before_application_and_smoke(self):
        run = FakeCommands()
        with tempfile.TemporaryDirectory() as directory, patch.object(cloud, 'migration', return_value=migrations()), patch.object(cloud, 'registry_image', return_value=config()['ecr_repository'] + '@sha256:' + 'a' * 64), patch.object(cloud, 'wait_job') as wait, patch.object(cloud, 'smoke') as smoke:
            result = cloud.deliver(run, config(), Path(directory), {}, {}, COMMIT, Path(directory) / 'kubeconfig')
            self.assertEqual('rolled_out', result['status'])
            wait.assert_called_once()
            smoke.assert_called_once_with(config(), COMMIT)
        writes = [json.loads(data) for args, data in run.calls if data and ('apply' in args or 'create' in args) and '--dry-run=server' not in args]
        self.assertEqual(['ConfigMap', 'Job', 'List', 'TargetGroupBinding'], [item['kind'] for item in writes])

    def test_smoke_requires_the_requested_commit(self):
        value = {'status': 'success', 'dados': {'commit': COMMIT}}
        with patch.object(cloud.urllib.request, 'urlopen', return_value=io.BytesIO(json.dumps(value).encode())):
            cloud.smoke(config(), COMMIT)
        value['dados']['commit'] = 'c' * 40
        with patch.object(cloud.urllib.request, 'urlopen', return_value=io.BytesIO(json.dumps(value).encode())), patch.object(cloud.time, 'monotonic', side_effect=[0, 0, 2]), patch.object(cloud.time, 'sleep'):
            with self.assertRaises(RuntimeError): cloud.smoke(config(), COMMIT, timeout=1)


if __name__ == '__main__':
    unittest.main()
