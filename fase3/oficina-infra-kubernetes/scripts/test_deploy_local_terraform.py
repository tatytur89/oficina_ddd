"""Offline regression: source backups must not become recursive deployment inputs."""
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


HERE = Path(__file__).resolve().parent


def helper(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TerraformSourceDigestTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.helpers = [helper(HERE / 'deploy_local_terraform.py', 'platform_deploy')]
        database = HERE.parent.parent / 'oficina-infra-database/scripts/deploy_local_terraform.py'
        # A standalone infra repository has one helper; the joint delivery also checks both copies.
        if database.exists():
            cls.helpers.append(helper(database, 'database_deploy'))

    def write(self, root, name, content='resource "fixture" "safe" {}\n'):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def digests(self, root):
        with patch('subprocess.run', side_effect=AssertionError('Digest must never execute a command')):
            results = [module.digest(root) for module in self.helpers]
        self.assertTrue(all(value == results[0] for value in results))
        return results[0]

    def test_legacy_and_hidden_backup_trees_do_not_change_source_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write(root, 'main.tf')
            before = self.digests(root)
            for prefix in ('source-backup-123', '.source-backup-456'):
                self.write(root, prefix + '/main.tf', 'unrelated old source')
                self.write(root, prefix + '/modules/nested/main.tf', 'nested old source')
                self.write(root, 'modules/' + prefix + '/old.ps1', 'old powershell')
            self.assertEqual(before, self.digests(root))

    def test_real_nested_module_changes_remain_visible(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write(root, 'main.tf')
            before = self.digests(root)
            path = self.write(root, 'modules/real/main.tf', 'first revision')
            after = self.digests(root)
            self.assertEqual(set(before) | {'modules/real/main.tf'}, set(after))
            path.write_text('second revision')
            self.assertNotEqual(after['modules/real/main.tf'], self.digests(root)['modules/real/main.tf'])

    def test_backup_prefix_on_real_file_is_not_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write(root, 'source-backup-legit.tf', 'real source')
            self.write(root, 'modules/real/source-backup-legit.tf', 'nested real source')
            digest = self.digests(root)
            self.assertEqual({'source-backup-legit.tf', 'modules/real/source-backup-legit.tf'}, set(digest))
            self.assertEqual(hashlib.sha256(b'real source').hexdigest(), digest['source-backup-legit.tf'])

    def test_crlf_normalization_preserves_source_identity_and_non_source_files_are_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'main.tf'
            path.write_bytes(b'first\r\nsecond\r\n')
            before = self.digests(root)
            path.write_bytes(b'first\nsecond\n')
            self.write(root, 'terraform.tfstate', 'private fixture state')
            self.write(root, '.terraform/cache.tf', 'provider cache')
            self.assertEqual(before, self.digests(root))


if __name__ == '__main__':
    unittest.main()
