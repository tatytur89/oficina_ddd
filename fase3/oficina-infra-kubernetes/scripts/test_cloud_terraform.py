"""Offline safety regressions shared by the three independent Terraform CD helpers."""
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT_DIR = next(parent for parent in Path(__file__).resolve().parents if (parent / 'deploy_cloud_terraform.py').is_file())
spec = importlib.util.spec_from_file_location('tested_cloud_terraform', SCRIPT_DIR / 'deploy_cloud_terraform.py')
cloud = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cloud)

COMMIT = 'a' * 40
ACCOUNT = '123456789012'


def config(component='oficina-infra-kubernetes', stack='entry'):
    return {'component': component, 'stack': stack, 'environment': 'dev', 'aws_region': 'sa-east-1',
        'aws_account_id': ACCOUNT, 'role_arn': f'arn:aws:iam::{ACCOUNT}:role/oficina-ddd-dev-github-terraform-{stack}',
        'backend': {'bucket': 'oficina-private-state', 'key': f'oficina/dev/{stack}.tfstate', 'region': 'sa-east-1',
            'encrypt': True, 'use_lockfile': True},
        'variables': {'region' if stack == 'auth' else 'aws_region': 'sa-east-1',
                      **({} if stack == 'addons' else {'environment': 'dev'})}}


class BackendCommands:
    def __init__(self, exists=True, public=False, encryption=True, versioning=True, history=False):
        self.calls = []; self.exists = exists; self.public = public; self.encryption = encryption; self.versioning = versioning
        self.history = history
    def __call__(self, args):
        self.calls.append(args)
        operation = args[2]
        if operation == 'head-bucket': return ''
        if operation == 'get-public-access-block': return json.dumps({'PublicAccessBlockConfiguration': {
            key: not self.public for key in ('BlockPublicAcls', 'IgnorePublicAcls', 'BlockPublicPolicy', 'RestrictPublicBuckets')}})
        if operation == 'get-bucket-encryption': return json.dumps({'ServerSideEncryptionConfiguration': {'Rules': [
            {'ApplyServerSideEncryptionByDefault': {'SSEAlgorithm': 'AES256' if self.encryption else 'none'}}]}})
        if operation == 'get-bucket-versioning': return json.dumps({'Status': 'Enabled' if self.versioning else 'Suspended'})
        if operation == 'list-objects-v2': return json.dumps({'Contents': [{'Key': 'oficina/dev/entry.tfstate'}] if self.exists else []})
        if operation == 'list-object-versions': return json.dumps({'DeleteMarkers': [{'Key': 'oficina/dev/entry.tfstate'}] if self.history else []})
        raise AssertionError('Unexpected external operation: ' + repr(args))


class CloudTerraformTest(unittest.TestCase):
    def test_plan_allows_only_single_nondestructive_actions(self):
        changes = [{'change': {'actions': [action]}} for action in ('create', 'update', 'read', 'no-op')]
        self.assertEqual({'create': 1, 'update': 1, 'read': 1, 'no-op': 1}, cloud.guard_plan({'format_version': '1.2', 'resource_changes': changes}))
        self.assertEqual({'create': 0, 'update': 0, 'read': 0, 'no-op': 0}, cloud.guard_plan({'format_version': '1.2'}))

    def test_plan_rejects_delete_replace_forget_import_move_error_or_deferred(self):
        plans = [{'resource_changes': [{'change': {'actions': action}}]} for action in
            (['delete'], ['delete', 'create'], ['create', 'delete'], ['forget'], [], ['update', 'read'])]
        plans += [{'errored': True}, {'deferred_changes': [{}]},
            {'resource_changes': [{'previous_address': 'aws_s3_bucket.old', 'change': {'actions': ['no-op']}}]},
            {'resource_changes': [{'change': {'actions': ['no-op'], 'importing': {'id': 'foreign'}}}]}]
        for plan in plans:
            plan['format_version'] = '1.2'
            with self.subTest(plan=plan), self.assertRaises(ValueError): cloud.guard_plan(plan)

    def test_validate_config_accepts_all_components_without_using_current_checkout_name(self):
        for component, stacks in cloud.STACKS.items():
            for stack, path in stacks.items():
                with self.subTest(component=component, stack=stack):
                    self.assertEqual(path, cloud.validate_config(config(component, stack), component, stack, 'dev'))

    def test_config_rejects_secret_keys_foreign_environment_role_or_backend(self):
        candidates = []
        for key, value in [('environment', 'prod'), ('role_arn', f'arn:aws:iam::999999999999:role/oficina-dev-github-terraform-entry'), ('secret', 'private')]:
            candidate = config(); candidate[key] = value; candidates.append(candidate)
        for key, value in [('key', 'oficina/prod/entry.tfstate'), ('encrypt', False), ('use_lockfile', False), ('region', 'us-east-1')]:
            candidate = config(); candidate['backend'][key] = value; candidates.append(candidate)
        for key in ('password', 'private_key', 'access_key', 'secret_value', 'bearer_token'):
            candidate = config(); candidate['variables'][key] = 'must not be exported'; candidates.append(candidate)
        candidate = config(); candidate['variables']['cluster_name'] = 'oficina-prod'; candidates.append(candidate)
        for candidate in candidates:
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                cloud.validate_config(candidate, 'oficina-infra-kubernetes', 'entry', 'dev')

    def test_auth_artifact_inputs_cannot_be_injected_from_user_variables(self):
        for key in ('artifact_jar', 'artifact_sha256', 'source_commit'):
            candidate = config('oficina-auth', 'auth'); candidate['variables'][key] = 'untrusted'
            with self.subTest(key=key), self.assertRaises(ValueError):
                cloud.validate_config(candidate, 'oficina-auth', 'auth', 'dev')

    def test_absent_backend_requires_explicit_bootstrap_and_existing_state_refuses_bootstrap(self):
        cloud.check_backend(config(), False, BackendCommands(exists=True))
        cloud.check_backend(config(), True, BackendCommands(exists=False))
        for exists, bootstrap in ((False, False), (True, True)):
            with self.subTest(exists=exists, bootstrap=bootstrap), self.assertRaises(ValueError):
                cloud.check_backend(config(), bootstrap, BackendCommands(exists=exists))

    def test_deleted_state_history_cannot_be_bootstrapped_again(self):
        with self.assertRaises(ValueError):
            cloud.check_backend(config(), True, BackendCommands(exists=False, history=True))

    def test_project_and_cluster_must_match_the_role_prefix(self):
        for field, value in [('project_name', 'other'), ('cluster_name', 'other-dev')]:
            candidate = config()
            candidate['variables'][field] = value
            with self.assertRaises(ValueError):
                cloud.validate_config(candidate, candidate['component'], 'entry', 'dev')

    def test_backend_public_encryption_or_versioning_failures_are_rejected(self):
        for arguments in ({'public': True}, {'encryption': False}, {'versioning': False}):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                cloud.check_backend(config(), False, BackendCommands(**arguments))
        run = BackendCommands()
        cloud.check_backend(config(), False, run)
        self.assertTrue(all('--expected-bucket-owner' in call and ACCOUNT in call for call in run.calls))
        self.assertTrue(all(call[:2] == ['aws', 's3api'] for call in run.calls))

    def test_dirty_or_foreign_commit_checkout_is_rejected_before_sts_or_terraform(self):
        for dirty, head in ((' M cloud/entry/main.tf', COMMIT), ('', 'b' * 40)):
            calls = []
            def run(args, **kwargs):
                calls.append(args)
                self.assertEqual('git', args[0], 'Untrusted checkout must fail before AWS or Terraform')
                return head if 'rev-parse' in args else dirty
            with self.subTest(dirty=dirty, head=head), tempfile.TemporaryDirectory() as directory:
                root = Path(directory) / 'oficina-infra-kubernetes'; root.mkdir()
                with patch.object(cloud, 'ROOT', root), self.assertRaises(ValueError):
                    cloud.apply(config(), COMMIT, run=run)
                self.assertTrue(calls)

    def test_validate_only_cli_does_not_execute_any_external_command(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / 'config.json'; file.write_text(json.dumps(config()))
            argv = ['deploy_cloud_terraform', '--config', str(file), '--expected-commit', COMMIT,
                '--stack', 'entry', '--environment', 'dev', '--validate-only']
            with patch.object(cloud, 'ROOT', Path(directory) / 'oficina-infra-kubernetes'), patch.object(sys, 'argv', argv), patch.object(cloud.subprocess, 'run', side_effect=AssertionError('No external commands')), patch('sys.stdout', new_callable=io.StringIO) as output:
                cloud.main()
            self.assertIn('validated offline', output.getvalue())

    def test_apply_binds_guarded_plan_bytes_and_never_applies_destructive_or_tampered_plan(self):
        for action, tamper in [('update', False), ('delete', False), ('update', True)]:
            with self.subTest(action=action, tamper=tamper), tempfile.TemporaryDirectory() as directory:
                root = Path(directory) / 'oficina-infra-kubernetes'
                module = root / 'cloud/entry'; module.mkdir(parents=True)
                (module / 'main.tf').write_text('variable "aws_region" {}\nvariable "environment" {}\n')
                calls = []; saved = []
                def run(args, **kwargs):
                    calls.append(args)
                    if args[0] == 'git': return COMMIT if 'rev-parse' in args else ''
                    if args[0] == 'aws':
                        return json.dumps({'Account': ACCOUNT, 'Arn': f'arn:aws:sts::{ACCOUNT}:assumed-role/oficina-ddd-dev-github-terraform-entry/session'})
                    if 'workspace' in args: return 'default'
                    if 'plan' in args:
                        path = Path(next(arg[5:] for arg in args if arg.startswith('-out=')))
                        path.write_bytes(b'guarded-plan'); saved.append(path)
                    if 'show' in args:
                        if tamper: saved[0].write_bytes(b'changed-plan')
                        return json.dumps({'format_version': '1.2', 'resource_changes': [{'change': {'actions': [action]}}]})
                    return ''
                with patch.object(cloud, 'ROOT', root), patch.object(cloud, 'check_backend'), patch.dict(cloud.os.environ, {}, clear=True):
                    if action == 'delete' or tamper:
                        with self.assertRaises(ValueError): cloud.apply(config(), COMMIT, run=run)
                    else:
                        result = cloud.apply(config(), COMMIT, run=run)
                        self.assertEqual('applied', result['status'])
                self.assertEqual(action != 'delete' and not tamper, any('apply' in args for args in calls))


if __name__ == '__main__':
    unittest.main()
