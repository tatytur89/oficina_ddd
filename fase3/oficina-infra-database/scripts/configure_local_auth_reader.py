"""Create a new least-privilege auth reader in an explicitly selected local Compose DB."""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys


IDENTIFIER = re.compile(r"[a-z][a-z0-9_]{0,62}\Z")
DATABASE = "oficina_db"
VIEW = "public.auth_clientes_v1"
PROJECT = "oficina-fase3-local"


class ProvisionError(Exception):
    """Safe operational message; never include command stdout/stderr or SQL."""


def execute(arguments: list[str], *, sql: str | None = None) -> str:
    try:
        result = subprocess.run(
            arguments, input=sql, capture_output=True, text=True,
            encoding="utf-8", timeout=45, check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise ProvisionError("A ferramenta local nao respondeu; detalhes foram omitidos.") from error
    if result.returncode != 0:
        raise ProvisionError("Comando local recusado; nenhum SQL ou detalhe sensivel foi impresso.")
    return result.stdout.strip()


def scram_verifier(password: str) -> str:
    """ASCII-generated passwords do not require SASLprep normalization."""
    salt = secrets.token_bytes(16)
    iterations = 4096
    salted = hashlib.pbkdf2_hmac("sha256", password.encode("ascii"), salt, iterations)
    client_key = hmac.new(salted, b"Client Key", hashlib.sha256).digest()
    stored_key = hashlib.sha256(client_key).digest()
    server_key = hmac.new(salted, b"Server Key", hashlib.sha256).digest()
    encoded = lambda value: base64.b64encode(value).decode("ascii")
    return f"SCRAM-SHA-256${iterations}:{encoded(salt)}${encoded(stored_key)}:{encoded(server_key)}"


def restrict_file_permissions(output: Path) -> None:
    output.chmod(0o600)
    if os.name == "nt":
        identity = execute(["whoami", "/user", "/fo", "csv", "/nh"])
        try:
            sid = next(csv.reader(identity.splitlines()))[1]
        except (IndexError, StopIteration, csv.Error) as error:
            raise ProvisionError("Nao foi possivel identificar o proprietario da ACL local.") from error
        if not re.fullmatch(r"S-1-[0-9]+(?:-[0-9]+)+", sid):
            raise ProvisionError("Identificador do proprietario local invalido.")
        execute(["icacls", str(output), "/inheritance:r", "/grant:r", f"*{sid}:(F)"])


def output_is_ignored(output: Path) -> bool:
    """A config inside Git must be ignored and untracked; external files are allowed."""
    for candidate in (output.parent, *output.parents):
        if (candidate / ".git").exists():
            relative = output.relative_to(candidate).as_posix()
            tracked = subprocess.run(
                ["git", "-C", str(candidate), "ls-files", "--error-unmatch", "--", relative],
                capture_output=True, text=True, check=False,
            )
            ignored = subprocess.run(
                ["git", "-C", str(candidate), "check-ignore", "--no-index", "--quiet", "--", relative],
                capture_output=True, text=True, check=False,
            )
            return tracked.returncode != 0 and ignored.returncode == 0
    return True


def provision(container: str, network: str, role: str, output: Path) -> None:
    if not IDENTIFIER.fullmatch(role) or role.startswith("pg_"):
        raise ProvisionError("Role deve usar letras minusculas, numeros e underscore, sem prefixo pg_.")
    original = output.absolute()
    if original.exists() or original.is_symlink():
        raise ProvisionError("Arquivo de saida ja existe; nenhuma alteracao foi feita.")
    output = original.resolve()
    if not output.parent.is_dir():
        raise ProvisionError("Crie previamente o diretorio privado de saida.")
    if not output_is_ignored(output):
        raise ProvisionError("Arquivo em repositorio Git precisa estar ignorado e nao rastreado.")

    try:
        inspected = json.loads(execute(["docker", "inspect", "--type=container", container]))
        if len(inspected) != 1:
            raise ValueError("Unexpected container count")
        info = inspected[0]
        labels = info["Config"].get("Labels") or {}
        if labels.get("com.docker.compose.project") != PROJECT or labels.get("com.docker.compose.service") != "postgres":
            raise ProvisionError("Container precisa pertencer ao PostgreSQL do Compose oficina-fase3-local.")
        if not info["State"].get("Running"):
            raise ProvisionError("O container PostgreSQL precisa estar em execucao.")
        selected_network = info["NetworkSettings"]["Networks"].get(network)
        if not selected_network or "postgres" not in (selected_network.get("Aliases") or []):
            raise ProvisionError("Rede explicita precisa estar conectada ao container com alias postgres.")
        environment = dict(value.split("=", 1) for value in info["Config"].get("Env", []) if "=" in value)
        administrator = environment.get("POSTGRES_USER", "")
        if not IDENTIFIER.fullmatch(administrator) or environment.get("POSTGRES_DB") != DATABASE:
            raise ProvisionError("Usuario ou banco do container nao corresponde ao contrato local.")
    except (KeyError, TypeError, ValueError) as error:
        raise ProvisionError("Metadados do container nao puderam ser verificados.") from error

    # Pin the inspected container ID; a replacement with the same name is not adopted.
    command = [
        "docker", "exec", "-i", info["Id"], "psql", "-X", "-q", "-A", "-t",
        "-v", "ON_ERROR_STOP=1", "-U", administrator, "-d", DATABASE,
    ]
    preflight_sql = f"""
SELECT json_build_object(
  'database', current_database(),
  'version', current_setting('server_version_num')::integer,
  'role_exists', EXISTS(SELECT 1 FROM pg_roles WHERE rolname = '{role}'),
  'columns', (SELECT json_agg(column_name ORDER BY ordinal_position)
                FROM information_schema.columns
               WHERE table_schema = 'public' AND table_name = 'auth_clientes_v1'),
  'is_view', EXISTS(SELECT 1 FROM pg_class WHERE oid = to_regclass('{VIEW}') AND relkind = 'v')
);
"""
    try:
        check = json.loads(execute(command, sql=preflight_sql))
    except (TypeError, ValueError) as error:
        raise ProvisionError("Resposta de preflight PostgreSQL invalida; detalhes foram omitidos.") from error
    if check.get("database") != DATABASE or not 160000 <= int(check.get("version", 0)) < 170000:
        raise ProvisionError("Este script aceita somente oficina_db em PostgreSQL 16 descartavel.")
    if check.get("role_exists"):
        raise ProvisionError("Role ja existe; nao sera adotada, alterada ou rotacionada automaticamente.")
    if not check.get("is_view") or check.get("columns") != ["cliente_id", "cpf", "status"]:
        raise ProvisionError("Aplique as migracoes da API antes: view auth_clientes_v1 ausente ou incompativel.")

    password = secrets.token_hex(32)
    verifier = scram_verifier(password)
    configuration = (
        "JDBC_DATABASE_URL=jdbc:postgresql://postgres:5432/oficina_db\n"
        f"DB_USERNAME={role}\nDB_PASSWORD={password}\n"
    )
    # Exclusive creation reserves the output before any DDL; never overwrite credentials.
    descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
        restrict_file_permissions(output)
        stream.write(configuration)
        stream.flush()
        os.fsync(stream.fileno())

    sql = f"""
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '15s';
SELECT pg_advisory_xact_lock(hashtext('oficina_local_auth_reader_bootstrap'));
CREATE ROLE "{role}" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT
  NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 5 PASSWORD '{verifier}';
COMMENT ON ROLE "{role}" IS 'oficina-local-auth-reader:v1; local Compose bootstrap';
ALTER ROLE "{role}" SET default_transaction_read_only = on;
GRANT CONNECT ON DATABASE oficina_db TO "{role}";
GRANT USAGE ON SCHEMA public TO "{role}";
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM "{role}";
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM "{role}";
GRANT SELECT ON public.auth_clientes_v1 TO "{role}";
SET LOCAL ROLE "{role}";
DO $auth_reader_check$
BEGIN
  PERFORM cliente_id, cpf, status FROM public.auth_clientes_v1 LIMIT 1;
  IF has_schema_privilege(current_user, 'public', 'CREATE') THEN
    RAISE EXCEPTION 'Reader must not create objects in public';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public' AND c.relkind IN ('r','p','v','m','f')
      AND c.oid <> 'public.auth_clientes_v1'::regclass
      AND has_table_privilege(current_user, c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
  ) THEN
    RAISE EXCEPTION 'Reader inherited access to other public relations';
  END IF;
  IF has_table_privilege(current_user, 'public.auth_clientes_v1', 'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') THEN
    RAISE EXCEPTION 'Reader must not mutate the auth view';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public' AND c.relkind = 'S'
      AND has_sequence_privilege(current_user, c.oid, 'USAGE,SELECT,UPDATE')
  ) THEN
    RAISE EXCEPTION 'Reader must not access public sequences';
  END IF;
END;
$auth_reader_check$;
RESET ROLE;
COMMIT;
SELECT 'AUTH_READER_READY';
"""
    try:
        result = execute(command, sql=sql)
        if result.splitlines()[-1:] != ["AUTH_READER_READY"]:
            raise ProvisionError("PostgreSQL nao confirmou o provisionamento.")
    except ProvisionError as error:
        raise ProvisionError(
            "Provisionamento nao confirmado. Arquivo privado mantido; confira o banco antes de repetir."
        ) from error
    print("Leitor local criado e permissoes verificadas com SET ROLE; senha nao foi impressa.")
    print("Use a rede explicita selecionada ao iniciar a Function; nenhum banco ou volume foi recriado.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--container", required=True, help="Explicit PostgreSQL container name or ID")
    parser.add_argument("--network", required=True, help="Explicit Docker network shared with the Function")
    parser.add_argument("--role", default="oficina_auth_reader", help="New role; existing roles are refused")
    parser.add_argument("--output", type=Path, required=True, help="New private env file; must be ignored inside Git")
    arguments = parser.parse_args()
    try:
        provision(arguments.container, arguments.network, arguments.role, arguments.output)
    except (ProvisionError, OSError, ValueError) as error:
        message = str(error) if isinstance(error, ProvisionError) else "Falha local; detalhes omitidos para preservar credenciais."
        print(message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
