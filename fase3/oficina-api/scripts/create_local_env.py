"""Create disposable local credentials; never overwrite an existing configuration."""
from pathlib import Path
import secrets

root = Path(__file__).resolve().parents[1]
file = root / ".env"
values = {
    "SPRING_DATASOURCE_PASSWORD": secrets.token_hex(24),
    "JWT_SECRET": secrets.token_hex(48),
    "ADMIN_USER": "admin",
    "ADMIN_PASSWORD": secrets.token_hex(24),
    "API_PORT": "18089",
}
with file.open("x", encoding="utf-8", newline="\n") as stream:
    stream.write("".join(f"{key}={value}\n" for key, value in values.items()))
file.chmod(0o600)
print("Created .env with new local credentials. Values are not printed; keep this file out of Git.")
