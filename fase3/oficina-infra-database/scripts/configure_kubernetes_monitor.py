"""Provision only an owned, read-only pg_stat_database monitoring login in isolated kind."""
import argparse
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import subprocess

from configure_local_auth_reader import scram_verifier, restrict_file_permissions
from kind_owner import verify_cluster, CONTEXT

ROLE = 'oficina_monitor'
COMMENT = 'oficina-fase3-observability'
HOST = 'postgres.oficina-db-test-fase3.svc.cluster.local'
DATABASE = 'oficina_db'
NAMESPACE = 'oficina-db-test-fase3'


def output_path(candidate):
    if not candidate.is_absolute() or candidate.is_symlink():
        raise ValueError('Output must be an explicit absolute private file, not a symlink')
    output = candidate.resolve()
    if not output.parent.is_dir():
        raise ValueError('Create the private output directory first')
    for parent in output.parents:
        if (parent / '.git').exists():
            raise ValueError('Credentials must be outside every Git checkout, even ignored paths')
    return output


def read_password(output):
    if not output.is_file() or output.stat().st_size > 4096:
        raise ValueError('Invalid existing private monitor configuration')
    values = {}
    for line in output.read_text(encoding='utf-8-sig').splitlines():
        if '=' not in line:
            raise ValueError('Invalid private monitor configuration')
        key, value = line.split('=', 1)
        if key in values:
            raise ValueError('Duplicate private configuration key')
        values[key] = value
    if set(values) != {'DB_MONITOR_USER', 'DB_MONITOR_PASSWORD', 'DB_MONITOR_HOST', 'DB_MONITOR_NAME'} or (
            values['DB_MONITOR_USER'] != ROLE or values['DB_MONITOR_HOST'] != HOST
            or values['DB_MONITOR_NAME'] != DATABASE or not re.fullmatch('[0-9a-f]{64}', values['DB_MONITOR_PASSWORD'])):
        raise ValueError('Existing monitor configuration does not match the fixed local contract')
    return values['DB_MONITOR_PASSWORD']


def password_matches(password, verifier):
    if not isinstance(password, str) or not isinstance(verifier, str):
        return False
    try:
        algorithm, salt_parameters, keys = verifier.split('$')
        iterations, salt = salt_parameters.split(':')
        stored, server = keys.split(':')
        count = int(iterations)
        if algorithm != 'SCRAM-SHA-256' or not 4096 <= count <= 100000:
            return False
        salted = hashlib.pbkdf2_hmac('sha256', password.encode('ascii'), base64.b64decode(salt, validate=True), count)
        expected_stored = hashlib.sha256(hmac.new(salted, b'Client Key', hashlib.sha256).digest()).digest()
        expected_server = hmac.new(salted, b'Server Key', hashlib.sha256).digest()
        return hmac.compare_digest(expected_stored, base64.b64decode(stored, validate=True)) and hmac.compare_digest(
            expected_server, base64.b64decode(server, validate=True))
    except (ValueError, TypeError):
        return False


def state_sql():
    return """SELECT json_build_object(
 'database', current_database(), 'version', current_setting('server_version_num')::integer,
 'role', (SELECT json_build_object('owned', shobj_description(r.oid,'pg_authid')='oficina-fase3-observability',
   'safe', r.rolcanlogin AND NOT r.rolsuper AND NOT r.rolcreatedb AND NOT r.rolcreaterole
     AND NOT r.rolinherit AND NOT r.rolreplication AND NOT r.rolbypassrls,
   'readonly', COALESCE((SELECT setconfig FROM pg_db_role_setting WHERE setdatabase=0 AND setrole=r.oid)
     @> ARRAY['default_transaction_read_only=on'], FALSE),
   'verifier', r.rolpassword,
   'no_memberships', NOT EXISTS(SELECT 1 FROM pg_auth_members WHERE member=r.oid),
   'can_connect', has_database_privilege(r.oid,current_database(),'CONNECT'),
   'can_read_stats', has_table_privilege(r.oid,'pg_catalog.pg_stat_database','SELECT'),
   'no_business', NOT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f')
       AND has_table_privilege(r.oid,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')),
   'no_create_public', NOT has_schema_privilege(r.oid,'public','CREATE'))
   FROM pg_authid r WHERE rolname='oficina_monitor'));
"""


def create_sql(verifier):
    if not re.fullmatch(r'SCRAM-SHA-256\$4096:[A-Za-z0-9+/=]+\$[A-Za-z0-9+/=]+:[A-Za-z0-9+/=]+', verifier):
        raise ValueError('Invalid generated SCRAM verifier')
    return """BEGIN;
SET LOCAL lock_timeout='5s'; SET LOCAL statement_timeout='15s';
SELECT pg_advisory_xact_lock(hashtext('oficina_fase3_monitor_bootstrap'));
CREATE ROLE oficina_monitor LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT
 NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 5 PASSWORD '""" + verifier + """';
COMMENT ON ROLE oficina_monitor IS 'oficina-fase3-observability';
ALTER ROLE oficina_monitor SET default_transaction_read_only=on;
GRANT CONNECT ON DATABASE oficina_db TO oficina_monitor;
GRANT SELECT ON pg_catalog.pg_stat_database TO oficina_monitor;
SET LOCAL ROLE oficina_monitor;
DO $monitor_check$ BEGIN
 PERFORM datname FROM pg_catalog.pg_stat_database LIMIT 1;
 IF has_schema_privilege(current_user,'public','CREATE') OR EXISTS(
   SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
   WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f')
     AND has_table_privilege(current_user,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'))
 THEN RAISE EXCEPTION 'Unexpected business access'; END IF;
END $monitor_check$;
RESET ROLE;
COMMIT;
SELECT 'MONITOR_READY';
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kubeconfig', required=True, type=Path)
    parser.add_argument('--context', required=True, choices=[CONTEXT])
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    output = output_path(args.output)
    existing = output.exists()
    password = read_password(output) if existing else None
    kubeconfig = args.kubeconfig.resolve(strict=True)
    kube = ['kubectl', '--kubeconfig', str(kubeconfig), '--context', args.context]
    verify_cluster(kube, kubeconfig)

    def command(parts, sql=None):
        try:
            result = subprocess.run(kube + parts, input=sql, text=True, encoding='utf-8', capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            raise RuntimeError('Local monitoring operation did not respond; details omitted') from None
        if result.returncode:
            raise RuntimeError('Local monitoring operation failed; SQL and credentials omitted')
        return result.stdout.strip()

    pod = json.loads(command(['-n', NAMESPACE, 'get', 'pod', 'postgres-0', '-o', 'json']))
    containers = pod['spec']['containers']
    if (pod['metadata'].get('namespace') != NAMESPACE or pod['metadata']['labels'].get('app') != 'postgres'
            or len(containers) != 1 or not re.fullmatch(r'postgres:16(?:\.[0-9]+)?(?:@sha256:[0-9a-f]{64})?', containers[0]['image'])
            or pod['status'].get('phase') != 'Running'
            or not any(c.get('type') == 'Ready' and c.get('status') == 'True' for c in pod['status'].get('conditions', []))):
        raise ValueError('Expected ready PostgreSQL 16 workload was not confirmed')
    psql = ['-n', NAMESPACE, 'exec', '-i', 'postgres-0', '--', 'psql', '-X', '-q', '-A', '-t',
            '-v', 'ON_ERROR_STOP=1', '-U', 'oficina_user', '-d', DATABASE]
    state = json.loads(command(psql, state_sql()))
    if state.get('database') != DATABASE or not 160000 <= int(state.get('version', 0)) < 170000:
        raise ValueError('Only oficina_db in PostgreSQL 16 is accepted')
    role = state.get('role')
    if role is not None:
        if not existing:
            raise ValueError('Role already exists without the private file; adoption or password reset refused')
        if not all(role.get(key) is True for key in ['owned', 'safe', 'readonly', 'no_memberships', 'can_connect',
                'can_read_stats', 'no_business', 'no_create_public']) or not password_matches(password, role.get('verifier', '')):
            raise ValueError('Existing role ownership, privileges or private credential do not match; no changes made')
        print('Owned monitor role and private configuration verified; no changes made.')
        return
    if existing:
        raise ValueError('Private configuration exists but role is absent; manual recovery required, no reset performed')
    password = secrets.token_hex(32)
    descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8', newline='\n') as stream:
        restrict_file_permissions(output)
        stream.write(f'DB_MONITOR_USER={ROLE}\nDB_MONITOR_PASSWORD={password}\nDB_MONITOR_HOST={HOST}\nDB_MONITOR_NAME={DATABASE}\n')
        stream.flush()
        os.fsync(stream.fileno())
    result = command(psql, create_sql(scram_verifier(password)))
    if result.splitlines()[-1:] != ['MONITOR_READY']:
        raise RuntimeError('Monitor provisioning not confirmed; protected file retained for manual recovery')
    print('Restricted monitor role created and checked; private credentials saved without printing them.')


if __name__ == '__main__':
    main()
