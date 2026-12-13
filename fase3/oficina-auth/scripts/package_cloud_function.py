"""Export only verified Auth JAR inputs for Terraform; no build, AWS or credentials."""
import argparse
import json
import os
from pathlib import Path
import re

from deploy_release import validate_release
from release_support import ReleaseError, digest_file


def package_inputs(release_dir, expected_commit):
    """Validate a Git release and return its exact three nonsecret Terraform inputs."""
    if not isinstance(expected_commit, str) or not re.fullmatch(r'[a-f0-9]{40}', expected_commit):
        raise ValueError('A complete lowercase expected Git commit is required')
    release = Path(release_dir)
    # The existing validator rejects snapshots, links, extra files, hash/provenance and OCI mismatches.
    manifest = validate_release(release, expected_commit, False)
    source = manifest['source']
    if source.get('kind') != 'git' or source.get('git_sha') != expected_commit or source.get('revision') != expected_commit:
        raise ValueError('Cloud Function requires the Git release from the selected CI commit')
    jar = release.resolve(strict=True) / 'oficina-auth.jar'
    digest = digest_file(jar)
    if manifest['files'].get('oficina-auth.jar') != digest:
        raise ValueError('Auth JAR no longer matches its verified release')
    return {'artifact_jar': str(jar), 'artifact_sha256': digest, 'source_commit': expected_commit}


def write_inputs(release_dir, expected_commit, output):
    """Write one new JSON file without modifying the release or replacing an output."""
    release = Path(release_dir).resolve(strict=True)
    candidate = Path(output)
    if candidate.is_symlink():
        raise ValueError('Output must not be a symbolic link')
    target = candidate.resolve()
    if target.is_relative_to(release) or target.suffix != '.json' or not target.parent.is_dir():
        raise ValueError('Use a new JSON output outside the release in an existing directory')
    if target.exists():
        raise FileExistsError('Output already exists; replacement is refused')
    inputs = package_inputs(release_dir, expected_commit)
    # Exclusive creation also handles a concurrent writer without truncating its file.
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8', newline='\n') as stream:
        json.dump(inputs, stream, indent=2)
        stream.write('\n')
    return inputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release-dir', required=True, type=Path)
    parser.add_argument('--expected-commit', required=True)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    try:
        write_inputs(args.release_dir, args.expected_commit, args.output)
        print('Verified Auth JAR Terraform inputs written; no build, credentials or AWS calls used.')
        return 0
    except (ReleaseError, OSError, ValueError, KeyError, TypeError):
        print('Auth cloud inputs refused; release contents and private inputs were omitted.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
