"""Build an explicit, checksummed application-owned migration artifact."""
from pathlib import Path
import argparse
import hashlib
import io
import json
import subprocess
import tarfile


def package(root: Path, output: Path) -> dict:
    sql = sorted((root / "src/main/resources/db/migration").glob("V*.sql"))
    if not sql:
        raise ValueError("No versioned SQL migrations found")
    sources = sql + [root / "database/migrate.sh"]
    content = {file.name: file.read_bytes().replace(b"\r\n", b"\n") for file in sources}
    sha = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True)
    manifest = {
        "source_sha": sha.stdout.strip() if sha.returncode == 0 else None,
        "files": {name: hashlib.sha256(data).hexdigest() for name, data in content.items()},
    }
    content["manifest.json"] = (json.dumps(manifest, indent=2) + "\n").encode()
    output.mkdir(parents=True, exist_ok=True)
    # Reject stale versions instead of silently carrying a deleted migration into a new package.
    expected = set(content)
    if any(file.name not in expected for file in output.iterdir()):
        raise ValueError("Output contains unrelated/stale files; choose a fresh migration directory")
    for name, data in content.items():
        (output / name).write_bytes(data)
    archive = root / "target/oficina-migrations.tar.gz"
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "w:gz") as tar:
        for name, data in sorted(content.items()):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755 if name.endswith(".sh") else 0o644
            tar.addfile(info, io.BytesIO(data))
    print("Migration artifact prepared:", archive)
    return manifest


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=root / "target/migrations")
    args = parser.parse_args()
    package(root, args.output.resolve())
