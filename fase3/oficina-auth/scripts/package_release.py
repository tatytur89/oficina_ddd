"""Package a previously verified Function/image; only whitelisted files are published."""
import argparse
import json
from pathlib import Path
import re
import shutil

from release_support import (ReleaseError, digest_file, image_tag, provenance, require, run, validate_release)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", "--source-sha", dest="commit")
    parser.add_argument("--local-snapshot", action="store_true")
    parser.add_argument("--image")
    parser.add_argument("--build-image", action="store_true")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[1] / "target/release")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    try:
        source = provenance(root, args.commit, args.local_snapshot)
        image = args.image or image_tag(source)
        require(image == image_tag(source), "Image tag must identify this source revision")
        jar = root / "target/oficina-auth.jar"
        require(jar.is_file() and not jar.is_symlink(), "Run the Java verification/package before creating a release")
        output = args.output.absolute()
        require(not output.exists() and not output.is_symlink(), "Release output already exists; use a fresh directory")
        if args.build_image:
            revision = source["git_sha"] if source["kind"] == "git" else "snapshot:" + source["revision"]
            run(["docker", "build", "--label", "org.opencontainers.image.revision=" + revision,
                 "-t", image, "."], cwd=root, timeout=600)
        image_id = run(["docker", "image", "inspect", image, "--format", "{{.Id}}"])
        require(re.fullmatch(r"sha256:[0-9a-f]{64}", image_id), "Invalid local image identity")
        output.mkdir(parents=True)
        shutil.copyfile(jar, output / "oficina-auth.jar")
        run(["docker", "image", "save", "--output", str(output / "image.tar"), image])
        files = {name: digest_file(output / name) for name in ("image.tar", "oficina-auth.jar")}
        manifest = {"schema_version": 1, "component": "oficina-auth", "source": source,
                    "image": {"tag": image, "id": image_id}, "files": files}
        (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        (output / "checksums.sha256").write_text("".join(files[name] + "  " + name + "\n" for name in sorted(files)), encoding="utf-8")
        validate_release(output, args.commit, args.local_snapshot)
        print("Validated Auth release created; no credentials, keys or runtime configuration were packaged.")
        return 0
    except (ReleaseError, OSError, ValueError):
        print("Auth release packaging failed; no release should be published.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
