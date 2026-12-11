"""Generate a new private Compose configuration; no Docker or cloud changes."""

import argparse
import csv
import os
from pathlib import Path
import re
import secrets
import subprocess


def restrict_file(path: Path) -> None:
    path.chmod(0o600)
    if os.name == "nt":
        result = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"],
                                capture_output=True, text=True, check=True)
        sid = next(csv.reader(result.stdout.splitlines()))[1]
        if not re.fullmatch(r"S-1-[0-9]+(?:-[0-9]+)+", sid):
            raise ValueError("Local file owner could not be verified")
        subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"*{sid}:(F)"],
                       capture_output=True, text=True, check=True)


def prepare(network: str, log_volume: str) -> None:
    name = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,100}"
    if not re.fullmatch(name, network) or not re.fullmatch(name, log_volume):
        raise ValueError("Select explicit Docker network and log volume names")
    output = Path(__file__).resolve().parent / ".env"
    values = {
        "DATABASE_NETWORK": network,
        "API_LOG_VOLUME": log_volume,
        "GRAFANA_ADMIN_PASSWORD": secrets.token_hex(32),
    }
    descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
        restrict_file(output)
        stream.write("".join(f"{key}={value}\n" for key, value in values.items()))
    print("Created private .env; credentials are not printed. No services were started.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--network", required=True, help="Existing explicitly selected application network")
    parser.add_argument("--log-volume", default="oficina-fase3-logs", help="Existing API JSON log volume")
    args = parser.parse_args()
    try:
        prepare(args.network, args.log_volume)
    except (OSError, ValueError, subprocess.SubprocessError, IndexError, StopIteration):
        parser.exit(1, "Configuration could not be created. Existing files are never overwritten; details omitted.\n")
