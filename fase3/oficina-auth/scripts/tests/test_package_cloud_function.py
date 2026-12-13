"""Cloud Function artifact handoff gates without Docker, builds, AWS or secrets."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path: sys.path.insert(0, str(SCRIPTS))
import package_cloud_function as package

COMMIT = 'a' * 40


class CloudFunctionInputsTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.release = self.root / 'release'; self.release.mkdir()
        self.fixture()

    def fixture(self, snapshot=False):
        source = {'kind': 'git', 'git_sha': COMMIT, 'revision': COMMIT}
        if snapshot: source = {'kind': 'snapshot', 'git_sha': None, 'revision': 'b' * 64}
        tag = 'oficina-auth:' + ('local-' + 'b' * 12 if snapshot else 'sha-' + COMMIT)
        config = json.dumps({'os': 'linux', 'architecture': 'amd64', 'rootfs': {'type': 'layers', 'diff_ids': []}}).encode()
        digest = hashlib.sha256(config).hexdigest()
        entries = {digest + '.json': config, 'manifest.json': json.dumps([{'Config': digest + '.json', 'RepoTags': [tag], 'Layers': []}]).encode()}
        with tarfile.open(self.release / 'image.tar', 'w') as archive:
            for name, content in entries.items():
                entry = tarfile.TarInfo(name); entry.size = len(content); archive.addfile(entry, io.BytesIO(content))
        (self.release / 'oficina-auth.jar').write_bytes(b'previously-tested-ci-jar-fixture')
        manifest = {'schema_version': 1, 'component': 'oficina-auth', 'source': source,
            'image': {'tag': tag, 'id': 'sha256:' + digest},
            'files': {name: hashlib.sha256((self.release / name).read_bytes()).hexdigest() for name in ('image.tar', 'oficina-auth.jar')}}
        (self.release / 'manifest.json').write_text(json.dumps(manifest))

    def test_only_three_expected_inputs_and_exact_ci_jar_digest_are_exported(self):
        with patch('subprocess.run', side_effect=AssertionError('External tool forbidden')):
            inputs = package.package_inputs(self.release, COMMIT)
        self.assertEqual({'artifact_jar', 'artifact_sha256', 'source_commit'}, set(inputs))
        self.assertEqual(str((self.release / 'oficina-auth.jar').resolve()), inputs['artifact_jar'])
        self.assertEqual(hashlib.sha256((self.release / 'oficina-auth.jar').read_bytes()).hexdigest(), inputs['artifact_sha256'])
        self.assertEqual(COMMIT, inputs['source_commit'])

    def test_wrong_commit_missing_commit_and_snapshot_are_rejected(self):
        for commit in ('c' * 40, None, 'snapshot:' + 'b' * 64, 'short'):
            with self.subTest(commit=commit), self.assertRaises((ValueError, package.ReleaseError)):
                package.package_inputs(self.release, commit)
        self.fixture(snapshot=True)
        with self.assertRaises(package.ReleaseError): package.package_inputs(self.release, COMMIT)

    def test_tampered_jar_and_extra_private_payload_are_rejected(self):
        (self.release / 'oficina-auth.jar').write_bytes(b'tampered')
        with self.assertRaises(package.ReleaseError): package.package_inputs(self.release, COMMIT)
        self.fixture()
        (self.release / 'private.env').write_text('private-secret')
        with self.assertRaises(package.ReleaseError): package.package_inputs(self.release, COMMIT)

    def test_new_output_is_json_data_only_and_release_bytes_are_unchanged(self):
        before = {file.name: file.read_bytes() for file in self.release.iterdir()}
        output = self.root / 'auth.tfvars.json'
        result = package.write_inputs(self.release, COMMIT, output)
        self.assertEqual(result, json.loads(output.read_text()))
        self.assertEqual(before, {file.name: file.read_bytes() for file in self.release.iterdir()})
        self.assertNotIn('image.tar', output.read_text())
        self.assertNotIn('manifest', output.read_text())

    def test_existing_output_and_release_scoped_output_are_refused_without_changes(self):
        output = self.root / 'existing.json'; output.write_text('keep this exact content')
        with self.assertRaises(FileExistsError): package.write_inputs(self.release, COMMIT, output)
        self.assertEqual('keep this exact content', output.read_text())
        with self.assertRaises(ValueError): package.write_inputs(self.release, COMMIT, self.release / 'inputs.json')
        self.assertFalse((self.release / 'inputs.json').exists())

    def test_invalid_release_never_creates_output(self):
        (self.release / 'oficina-auth.jar').write_bytes(b'changed')
        output = self.root / 'inputs.json'
        with self.assertRaises(package.ReleaseError): package.write_inputs(self.release, COMMIT, output)
        self.assertFalse(output.exists())

    def test_cli_uses_same_guard_and_prints_no_artifact_or_private_payload(self):
        argv = ['package_cloud_function', '--release-dir', str(self.release), '--expected-commit', COMMIT, '--output', str(self.root / 'inputs.json')]
        with patch.object(sys, 'argv', argv), patch('subprocess.run', side_effect=AssertionError('No native commands')), patch('sys.stdout', new_callable=io.StringIO) as stdout:
            self.assertEqual(0, package.main())
        self.assertNotIn('previously-tested-ci-jar', stdout.getvalue())


if __name__ == '__main__':
    unittest.main()
