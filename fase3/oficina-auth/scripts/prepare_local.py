"""Prepare local Function credentials from an explicitly supplied read-only DB config."""
from pathlib import Path
import argparse
import csv
import os
import re
import secrets
import subprocess


def prepare(database_config: Path, network: str) -> None:
    root = Path(__file__).resolve().parents[1]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,100}", network):
        raise ValueError("Invalid explicit Docker network")
    values = {}
    for line in database_config.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator or key in values or not value or key not in {"JDBC_DATABASE_URL", "DB_USERNAME", "DB_PASSWORD"}:
            raise ValueError("Invalid reader configuration; values are not printed")
        values[key] = value
    if set(values) != {"JDBC_DATABASE_URL", "DB_USERNAME", "DB_PASSWORD"}:
        raise ValueError("Incomplete read-only database configuration")
    if values["JDBC_DATABASE_URL"] != "jdbc:postgresql://postgres:5432/oficina_db":
        raise ValueError("Local configuration must use the explicit PostgreSQL service")
    generated = root / ".generated"
    envfile = generated / "auth.env"
    composefile = root / ".env"
    keys = generated / "keys"
    if envfile.exists() or composefile.exists() or keys.exists():
        raise FileExistsError("Local configuration exists; it will not be overwritten")
    jar = root / "target/oficina-auth.jar"
    if not jar.is_file():
        raise ValueError("Run Maven verify before preparing the local Function")
    java_home = os.environ.get("JAVA_HOME")
    java = str(Path(java_home) / "bin" / ("java.exe" if os.name == "nt" else "java")) if java_home else "java"
    generated.mkdir(exist_ok=True)
    subprocess.run([java, "-cp", str(jar), "br.com.fiap.auth.config.KeyGenerator", str(keys)], check=True)
    values.update({
        "AUTH_PRIVATE_KEY_FILE": "/run/keys/private.pem",
        "AUTH_PUBLIC_KEY_FILE": "/run/keys/public.pem",
        "AUTH_KID": "local-" + secrets.token_hex(8),
        "AUTH_ISSUER": "urn:oficina:auth:local",
    })
    # Create with restrictive permissions before writing; private RSA key also has its own ACL.
    descriptor = os.open(envfile, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
        if os.name == "nt":
            identity = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"],
                                      capture_output=True, text=True, check=True).stdout
            sid = next(csv.reader(identity.splitlines()))[1]
            if not re.fullmatch(r"S-1-[0-9]+(?:-[0-9]+)+", sid):
                raise ValueError("Could not verify local file owner")
            subprocess.run(["icacls", str(envfile), "/inheritance:r", "/grant:r", "*" + sid + ":(F)"],
                           check=True, capture_output=True)
        stream.write("".join(f"{key}={value}\n" for key, value in values.items()))
    with composefile.open("x", encoding="utf-8", newline="\n") as stream:
        uid = os.getuid() if os.name == "posix" else 1001
        gid = os.getgid() if os.name == "posix" else 1001
        stream.write("DATABASE_NETWORK=" + network + "\nAUTH_PORT=18090\n"
                     + f"AUTH_UID={uid}\nAUTH_GID={gid}\n")
    print("Local Function configuration prepared; secret values are not printed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-config", type=Path, required=True)
    parser.add_argument("--network", required=True)
    args = parser.parse_args()
    prepare(args.database_config.resolve(), args.network)
