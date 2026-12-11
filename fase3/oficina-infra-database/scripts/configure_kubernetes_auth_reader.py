"""Create the view-only reader in the explicitly selected disposable Fase 3 cluster."""
import argparse
import json
from pathlib import Path
import re
import secrets
import subprocess

from configure_local_auth_reader import scram_verifier, restrict_file_permissions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kubeconfig', required=True, type=Path)
    parser.add_argument('--context', required=True, choices=['kind-oficina-local-fase3'])
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    base = ['kubectl', '--kubeconfig', str(args.kubeconfig.resolve(strict=True)), '--context', args.context]
    def command(parts, data=None):
        result = subprocess.run(base + parts, input=data, text=True, encoding='utf-8', capture_output=True, timeout=60)
        if result.returncode:
            raise RuntimeError('Kubernetes operation failed; sensitive details were omitted')
        return result.stdout.strip()
    config = json.loads(command(['config','view','--minify','-o','json']))
    if not re.fullmatch(r'https://127\.0\.0\.1:[0-9]+', config['clusters'][0]['cluster']['server']):
        raise ValueError('Only the isolated local cluster is accepted')
    nodes = json.loads(command(['get','nodes','-o','json']))['items']
    if not nodes or any(not node['metadata']['name'].startswith('oficina-local-fase3-') for node in nodes):
        raise ValueError('Node names do not match the isolated Fase 3 cluster')
    pod = json.loads(command(['-n','oficina-db-test-fase3','get','pod','postgres-0','-o','json']))
    if pod['metadata']['labels'].get('app') != 'postgres' or not pod['spec']['containers'][0]['image'].startswith('postgres:16'):
        raise ValueError('Unexpected PostgreSQL workload')
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError('Reader file exists; no role or file will be overwritten')
    password = secrets.token_hex(32)
    verifier = scram_verifier(password)
    # Fixed SQL identifiers and hex-generated password; no user-provided SQL values.
    sql = f"""BEGIN;
DO $$ BEGIN
 IF to_regclass('public.auth_clientes_v1') IS NULL THEN RAISE EXCEPTION 'Apply API migrations first'; END IF;
 IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='oficina_auth_reader') THEN RAISE EXCEPTION 'Reader already exists'; END IF;
END $$;
CREATE ROLE oficina_auth_reader LOGIN PASSWORD '{verifier}'
 NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION;
ALTER ROLE oficina_auth_reader SET default_transaction_read_only = on;
GRANT CONNECT ON DATABASE oficina_db TO oficina_auth_reader;
GRANT USAGE ON SCHEMA public TO oficina_auth_reader;
GRANT SELECT ON public.auth_clientes_v1 TO oficina_auth_reader;
COMMIT;
"""
    output.parent.mkdir(parents=True, exist_ok=True)
    # Protect the destination before any secret is written.
    output.touch(exist_ok=False)
    restrict_file_permissions(output)
    output.write_text('JDBC_DATABASE_URL=jdbc:postgresql://postgres.oficina-db-test-fase3.svc.cluster.local:5432/oficina_db\n'
                      'DB_USERNAME=oficina_auth_reader\nDB_PASSWORD='+password+'\n', encoding='utf-8')
    try:
        command(['-n','oficina-db-test-fase3','exec','-i','postgres-0','--','psql','-X','-q',
                 '-v','ON_ERROR_STOP=1','-U','oficina_user','-d','oficina_db'], sql)
    except Exception:
        # Preserve the protected input for recovery; never rotate or overwrite silently.
        raise RuntimeError('Reader setup failed; inspect the selected cluster before retrying') from None
    print('Restricted Kubernetes reader created; protected credentials file saved without printing secrets.')


if __name__ == '__main__':
    main()
