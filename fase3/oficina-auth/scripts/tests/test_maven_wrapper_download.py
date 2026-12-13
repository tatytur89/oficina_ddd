"""Linux shell-wrapper E2E with fake HTTPS downloaders and a local Maven ZIP."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.name == 'posix' and shutil.which('sh') and shutil.which('unzip'),
                     'Shell wrapper gates require Linux/POSIX sh and unzip; Windows skips them')
class MavenWrapperDownloadTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='wrapper-offline-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.project = self.root / 'project'; self.project.mkdir()
        wrapper = (ROOT / 'mvnw').read_text(encoding='utf-8').replace('\r\n', '\n')
        (self.project / 'mvnw').write_text(wrapper, encoding='utf-8'); (self.project / 'mvnw').chmod(0o755)
        properties = self.project / '.mvn/wrapper'; properties.mkdir(parents=True)
        self.properties = properties / 'maven-wrapper.properties'
        self.url = 'https://fixture.invalid/apache-maven-3.9.16-bin.zip'
        self.properties.write_text('wrapperVersion=3.3.4\ndistributionType=only-script\ndistributionUrl=' + self.url + '\n')
        self.archive = self.root / 'distribution.zip'
        with zipfile.ZipFile(self.archive, 'w') as archive:
            member = zipfile.ZipInfo('apache-maven-3.9.16/bin/mvn')
            member.create_system = 3; member.external_attr = 0o100755 << 16
            archive.writestr(member, '#!/bin/sh\nprintf "%s\\n" "$*" >> "$FAKE_MAVEN_EXEC"\n')
        self.bin = self.root / 'bin'; self.bin.mkdir()
        downloader = r"""#!PYTHON
import json, os, pathlib, shutil, sys
name = pathlib.Path(sys.argv[0]).name
with open(os.environ['FAKE_DOWNLOAD_LOG'], 'a') as log:
    log.write(json.dumps({'tool': name, 'args': sys.argv[1:]}) + '\n')
if os.environ.get('FAIL_' + name.upper()) == '1':
    sys.exit(22)
args = sys.argv[1:]
flag = '-o' if name == 'curl' else '-O'
shutil.copyfile(os.environ['FAKE_ARCHIVE'], args[args.index(flag) + 1])
""".replace('#!PYTHON', '#!' + sys.executable)
        for tool in ('curl', 'wget'):
            file = self.bin / tool; file.write_text(downloader); file.chmod(0o755)
        self.log = self.root / 'downloads.jsonl'; self.executions = self.root / 'maven-executions'
        self.environment = {key: value for key, value in os.environ.items()
                            if not key.startswith('MVNW_') and key not in {'JAVA_HOME', 'MAVEN_USER_HOME'}}
        self.environment.update(PATH=str(self.bin) + os.pathsep + os.environ['PATH'],
            HOME=str(self.root), MAVEN_USER_HOME=str(self.root / 'cache'), FAKE_DOWNLOAD_LOG=str(self.log),
            FAKE_ARCHIVE=str(self.archive), FAKE_MAVEN_EXEC=str(self.executions))

    def run_wrapper(self, **environment):
        return subprocess.run(['sh', str(self.project / 'mvnw'), '-v'], cwd=self.project,
            env={**self.environment, **environment}, capture_output=True, text=True, timeout=15)

    def downloads(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_curl_is_preferred_and_has_bounded_retry_tls_options(self):
        result = self.run_wrapper()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(['curl'], [entry['tool'] for entry in self.downloads()])
        args = self.downloads()[0]['args']
        for option, value in (('--retry', '3'), ('--retry-delay', '2'), ('--retry-max-time', '60'),
                              ('--connect-timeout', '10'), ('--max-time', '60')):
            self.assertEqual(value, args[args.index(option) + 1])
        self.assertIn('--show-error', args)
        self.assertNotIn('--insecure', args)
        self.assertNotIn('-k', args)
        self.assertEqual('-v', self.executions.read_text().strip())

    def test_failed_curl_falls_back_to_bounded_wget(self):
        result = self.run_wrapper(FAIL_CURL='1')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(['curl', 'wget'], [entry['tool'] for entry in self.downloads()])
        args = self.downloads()[1]['args']
        self.assertIn('--tries=3', args)
        self.assertIn('--timeout=30', args)
        self.assertNotIn('--no-check-certificate', args)
        self.assertTrue(self.executions.exists())

    def test_both_downloaders_fail_without_executing_maven(self):
        result = self.run_wrapper(FAIL_CURL='1', FAIL_WGET='1')
        self.assertNotEqual(0, result.returncode)
        self.assertEqual(['curl', 'wget'], [entry['tool'] for entry in self.downloads()])
        self.assertFalse(self.executions.exists())
        self.assertFalse(any((self.root / 'cache').rglob('bin/mvn')))

    def test_cached_distribution_runs_without_downloaders(self):
        self.assertEqual(0, self.run_wrapper().returncode)
        initial = self.log.read_bytes()
        result = self.run_wrapper(FAIL_CURL='1', FAIL_WGET='1')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(initial, self.log.read_bytes())
        self.assertEqual(2, len(self.executions.read_text().splitlines()))

    def test_checksum_mismatch_prevents_extraction_and_execution(self):
        with self.properties.open('a') as stream:
            stream.write('distributionSha256Sum=' + '0' * 64 + '\n')
        result = self.run_wrapper()
        self.assertNotEqual(0, result.returncode)
        self.assertFalse(self.executions.exists())
        self.assertFalse(any((self.root / 'cache').rglob('bin/mvn')))
        self.assertIn('sha-256', result.stderr.lower())


if __name__ == '__main__':
    unittest.main()
