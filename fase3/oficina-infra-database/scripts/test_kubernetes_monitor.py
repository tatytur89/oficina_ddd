"""Offline monitor provisioning boundaries; no SQL or cluster operations execute."""
import base64
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import configure_kubernetes_monitor as monitor


class KubernetesMonitorTest(unittest.TestCase):
    def test_scram_roundtrip_wrong_password_and_tampered_keys(self):
        password = 'a' * 64
        verifier = monitor.scram_verifier(password)
        self.assertTrue(monitor.password_matches(password, verifier))
        self.assertFalse(monitor.password_matches('b' * 64, verifier))
        algorithm, params, keys = verifier.split('$')
        stored, server = keys.split(':')
        corrupt = base64.b64encode(b'x' * 32).decode()
        self.assertFalse(monitor.password_matches(password, '$'.join((algorithm, params, corrupt + ':' + server))))
        self.assertFalse(monitor.password_matches(password, '$'.join((algorithm, params, stored + ':' + corrupt))))

    def test_scram_rejects_bad_algorithm_iterations_and_invalid_base64(self):
        verifier = monitor.scram_verifier('a' * 64)
        for value in ('malformed', verifier.replace('SCRAM-SHA-256', 'MD5'),
                      verifier.replace('$4096:', '$1:'), verifier.replace('$4096:', '$100001:'),
                      verifier.replace('$4096:', '$not-an-int:'), 'SCRAM-SHA-256$4096:%%%$%%%:%%%'):
            with self.subTest(value=value):
                self.assertFalse(monitor.password_matches('a' * 64, value))

    def test_output_must_be_absolute_outside_git_even_under_ignored_target(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(ValueError): monitor.output_path(Path('relative.env'))
            self.assertEqual(root / 'private.env', monitor.output_path(root / 'private.env'))
            (root / '.git').mkdir()
            (root / 'target').mkdir()
            with self.assertRaisesRegex(ValueError, 'Git checkout'):
                monitor.output_path(root / 'target/private.env')

    def test_output_refuses_missing_parent_and_git_worktree_marker(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(ValueError): monitor.output_path(root / 'missing/private.env')
            (root / '.git').write_text('gitdir: private-worktree')
            with self.assertRaises(ValueError): monitor.output_path(root / 'private.env')

    def test_existing_config_requires_fixed_contract_and_never_echoes_password(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / 'monitor.env'
            good = f'DB_MONITOR_USER={monitor.ROLE}\nDB_MONITOR_PASSWORD={"a" * 64}\nDB_MONITOR_HOST={monitor.HOST}\nDB_MONITOR_NAME={monitor.DATABASE}\n'
            file.write_text(good)
            self.assertEqual('a' * 64, monitor.read_password(file))
            for bad in (good + 'DB_MONITOR_USER=other\n', good.replace(monitor.HOST, 'foreign'),
                        good.replace('a' * 64, 'not-hex'), good + 'EXTRA=secret\n'):
                file.write_text(bad)
                with self.subTest(bad=bad), self.assertRaises(ValueError) as error:
                    monitor.read_password(file)
                self.assertNotIn('a' * 64, str(error.exception))

    def test_creation_sql_grants_stats_only_and_verifies_no_business_privileges(self):
        sql = monitor.create_sql(monitor.scram_verifier('a' * 64))
        grants = [line.strip() for line in sql.splitlines() if line.startswith('GRANT ')]
        self.assertEqual(['GRANT CONNECT ON DATABASE oficina_db TO oficina_monitor;',
                          'GRANT SELECT ON pg_catalog.pg_stat_database TO oficina_monitor;'], grants)
        for flag in ('NOSUPERUSER', 'NOCREATEDB', 'NOCREATEROLE', 'NOINHERIT', 'NOREPLICATION', 'NOBYPASSRLS', 'CONNECTION LIMIT 5'):
            self.assertIn(flag, sql)
        self.assertIn('SET default_transaction_read_only=on', sql)
        self.assertIn('SET LOCAL ROLE oficina_monitor', sql)
        self.assertIn("n.nspname='public'", sql)
        self.assertIn("'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'", sql)
        self.assertIn("RAISE EXCEPTION 'Unexpected business access'", sql)
        self.assertTrue(sql.startswith('BEGIN;'))
        self.assertIn('pg_advisory_xact_lock', sql)
        self.assertNotIn('GRANT pg_monitor', sql)
        self.assertNotIn('GRANT pg_read_all_data', sql)

    def test_sql_inspection_uses_postgres16_role_settings_catalog(self):
        sql = monitor.state_sql()
        self.assertIn('pg_db_role_setting', sql)
        self.assertIn('setdatabase=0 AND setrole=r.oid', sql)
        self.assertIn('setconfig', sql)
        self.assertNotIn('rolconfig', sql)
        for check in ('no_memberships', 'no_business', 'no_create_public', 'can_read_stats'):
            self.assertIn(check, sql)

    def test_creation_sql_refuses_verifier_injection_before_any_command(self):
        with patch.object(monitor.subprocess, 'run', side_effect=AssertionError('No SQL execution permitted')):
            for invalid in ("'; DROP ROLE oficina_user;--", 'md5secret', 'SCRAM-SHA-256$1:AA==$AA==:AA=='):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    monitor.create_sql(invalid)


if __name__ == '__main__':
    unittest.main()
