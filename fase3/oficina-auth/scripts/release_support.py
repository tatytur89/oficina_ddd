"""Shared, secret-free release provenance and checksum checks (Python stdlib)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile


COMPONENT = "oficina-auth"
RELEASE_FILES = {"image.tar", "oficina-auth.jar"}
EXCLUDED_PARTS = {".git", ".generated", "target", "build", ".terraform", "__pycache__", "node_modules"}
SOURCE_DIRECTORIES = ("src", "scripts", "k8s", "docs", ".github", ".mvn")
SOURCE_FILES = ("pom.xml", "Dockerfile", ".dockerignore", ".gitignore", ".gitattributes",
                "mvnw", "mvnw.cmd", "requirements-ci.txt", "README.md")
SOURCE_SUFFIXES = {".java", ".py", ".json", ".yaml", ".yml", ".xml", ".md", ".properties", ".txt", ".sh", ".cmd"}


class ReleaseError(Exception):
    """Messages are fixed diagnostics, never native stderr or secret inputs."""


def require(condition, message):
    if not condition:
        raise ReleaseError(message)


def run(arguments, *, cwd=None, environment=None, timeout=300):
    try:
        result = subprocess.run(arguments, cwd=cwd, env=environment, capture_output=True,
                                text=True, encoding="utf-8", timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise ReleaseError("Required local tool unavailable or command timed out") from None
    require(result.returncode == 0, "Local operation failed; sensitive native output was omitted")
    return result.stdout.strip()


def digest_file(path):
    checksum = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def snapshot_revision(root):
    candidates = {root / name for name in SOURCE_FILES if (root / name).is_file()}
    for directory in SOURCE_DIRECTORIES:
        folder = root / directory
        if folder.is_dir() and not folder.is_symlink():
            candidates.update(folder.rglob("*"))
    files = {}
    for path in sorted(candidates):
        relative = path.relative_to(root)
        if (path.is_symlink() or not path.is_file()
                or any(part.casefold() in EXCLUDED_PARTS for part in relative.parts)
                or any(parent.is_symlink() for parent in path.parents if parent != root and root in parent.parents)
                or path.name.startswith(".env")
                or path.name.casefold() in {"secret.env", "mail.env", "kubeconfig", "credentials.json"}
                or (path.name not in SOURCE_FILES and path.suffix.lower() not in SOURCE_SUFFIXES)):
            continue
        content = path.read_bytes().replace(b"\r\n", b"\n")
        files[relative.as_posix()] = hashlib.sha256(content).hexdigest()
    require(files, "No whitelisted source files found")
    return hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def provenance(root, commit=None, local_snapshot=False):
    if local_snapshot:
        require(not commit, "Snapshot mode cannot claim a Git commit")
        return {"kind": "snapshot", "git_sha": None, "revision": snapshot_revision(root)}
    require(commit and re.fullmatch(r"[0-9a-f]{40}", commit), "Git releases require the full expected commit SHA")
    actual = run(["git", "-C", str(root), "rev-parse", "HEAD"])
    require(actual == commit, "Expected commit differs from the checked-out Git HEAD")
    dirty = run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=normal"])
    require(not dirty, "Git releases require a clean source checkout")
    return {"kind": "git", "git_sha": commit, "revision": commit}


def image_tag(source):
    suffix = "sha-" + source["revision"] if source["kind"] == "git" else "local-" + source["revision"][:12]
    return COMPONENT + ":" + suffix


def read_small_member(archive, name):
    try:
        member = archive.getmember(name)
        require(member.isfile() and member.size <= 2 * 1024 * 1024, "Invalid Docker archive metadata")
        stream = archive.extractfile(member)
        require(stream is not None, "Missing Docker archive metadata")
        return json.loads(stream.read())
    except (KeyError, ValueError, UnicodeError):
        raise ReleaseError("Invalid Docker archive metadata") from None


def validate_oci_identity(archive, image, config_digest):
    """Docker Desktop/containerd may identify the OCI index, not its image config."""
    index = read_small_member(archive, "index.json")
    require(isinstance(index, dict) and index.get("schemaVersion") == 2
            and isinstance(index.get("manifests"), list) and len(index["manifests"]) <= 16,
            "Invalid OCI root index")
    candidates = [entry for entry in index["manifests"]
                  if isinstance(entry, dict) and entry.get("digest") == image["id"]]
    require(len(candidates) == 1, "OCI index does not identify the expected image")
    annotations = candidates[0].get("annotations", {})
    require(isinstance(annotations, dict), "Invalid OCI image annotations")
    full_names = {image["tag"], "docker.io/library/" + image["tag"]}
    containerd_name = annotations.get("io.containerd.image.name")
    reference = annotations.get("org.opencontainers.image.ref.name")
    require(containerd_name in full_names or (containerd_name is None
            and reference in full_names | {image["tag"].split(":", 1)[1]}),
            "OCI index tag differs from the expected release image")
    visited = set()

    def descriptor_json(descriptor):
        require(isinstance(descriptor, dict) and isinstance(descriptor.get("digest"), str)
                and re.fullmatch(r"sha256:[0-9a-f]{64}", descriptor["digest"]), "Invalid OCI digest reference")
        digest = descriptor["digest"]
        member = archive.getmember("blobs/sha256/" + digest[7:])
        require(member.isfile() and member.size <= 1024 * 1024, "OCI metadata exceeds its read limit")
        if "size" in descriptor:
            require(descriptor["size"] == member.size, "OCI metadata size mismatch")
        content = archive.extractfile(member).read()
        require("sha256:" + hashlib.sha256(content).hexdigest() == digest, "OCI metadata checksum mismatch")
        value = json.loads(content)
        require(isinstance(value, dict), "Invalid OCI JSON metadata")
        return value

    def reaches_config(descriptor, depth=0):
        require(depth <= 4 and len(visited) < 16, "OCI metadata graph exceeds its bounds")
        digest = descriptor.get("digest") if isinstance(descriptor, dict) else None
        require(digest not in visited, "Duplicate or cyclic OCI metadata reference")
        visited.add(digest)
        value = descriptor_json(descriptor)
        require(value.get("schemaVersion") == 2, "Invalid OCI manifest schema")
        if "manifests" in value:
            children = value["manifests"]
            require(isinstance(children, list) and 0 < len(children) <= 16, "Invalid OCI child index")
            return any(reaches_config(child, depth + 1) for child in children)
        config = value.get("config")
        require(isinstance(config, dict), "OCI manifest does not reference an image config")
        if config.get("digest") != config_digest:
            return False
        descriptor_json(config)
        return True

    require(reaches_config(candidates[0]), "OCI image identity does not reach the Docker-save image config")


def validate_image_archive(path, image):
    try:
        with tarfile.open(path, "r:*") as archive:
            for member in archive.getmembers():
                name = PurePosixPath(member.name)
                require(not name.is_absolute() and ".." not in name.parts
                        and not member.issym() and not member.islnk(), "Unsafe Docker archive member")
            manifest = read_small_member(archive, "manifest.json")
            require(isinstance(manifest, list) and len(manifest) == 1, "Release must contain exactly one Docker image")
            entry = manifest[0]
            require(isinstance(entry, dict), "Invalid Docker manifest entry")
            require(entry.get("RepoTags") == [image["tag"]], "Docker archive tags differ from the release image")
            config_name = entry.get("Config", "")
            require(config_name and not PurePosixPath(config_name).is_absolute()
                    and ".." not in PurePosixPath(config_name).parts, "Invalid Docker image config path")
            member = archive.getmember(config_name)
            require(member.isfile() and member.size <= 2 * 1024 * 1024, "Invalid Docker image config")
            config = archive.extractfile(member).read()
            config_digest = "sha256:" + hashlib.sha256(config).hexdigest()
            if config_digest != image["id"]:
                validate_oci_identity(archive, image, config_digest)
            metadata = json.loads(config)
            require(isinstance(metadata, dict) and metadata.get("os") == "linux" and metadata.get("architecture") == "amd64",
                    "The local Windows/X64 Docker runner requires a Linux amd64 image")
            for layer in entry.get("Layers", []):
                require(not PurePosixPath(layer).is_absolute() and ".." not in PurePosixPath(layer).parts
                        and archive.getmember(layer).isfile(), "Invalid Docker layer reference")
    except (tarfile.TarError, OSError, KeyError, TypeError, ValueError):
        raise ReleaseError("Invalid Docker image archive") from None


def validate_release(directory, expected_commit=None, allow_local_snapshot=False):
    require(directory.is_dir() and not directory.is_symlink(), "Release directory is missing or is a symbolic link")
    require(all(path.is_file() and not path.is_symlink() for path in directory.iterdir()),
            "Release nested directories and symbolic links are not allowed")
    require({path.name for path in directory.iterdir()} <= RELEASE_FILES | {"manifest.json", "checksums.sha256"},
            "Release contains unexpected files")
    try:
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ReleaseError("Release manifest is missing or invalid") from None
    require(isinstance(manifest, dict) and manifest.get("schema_version") == 1 and manifest.get("component") == COMPONENT,
            "Release schema or component mismatch")
    source = manifest.get("source", {})
    require(isinstance(source, dict), "Release source provenance is invalid")
    if source.get("kind") == "git":
        require(expected_commit and re.fullmatch(r"[0-9a-f]{40}", expected_commit), "Full expected Git commit is required")
        require(source.get("git_sha") == expected_commit and source.get("revision") == expected_commit,
                "Release does not belong to the expected Git commit")
    else:
        require(source.get("kind") == "snapshot" and allow_local_snapshot and not expected_commit
                and source.get("git_sha") is None and isinstance(source.get("revision"), str)
                and re.fullmatch(r"[0-9a-f]{64}", source["revision"]),
                "Local snapshots require explicit permission and cannot claim Git provenance")
    image = manifest.get("image", {})
    require(isinstance(image, dict) and image.get("tag") == image_tag(source)
            and isinstance(image.get("id"), str) and re.fullmatch(r"sha256:[0-9a-f]{64}", image["id"]), "Release image identity is invalid")
    files = manifest.get("files", {})
    require(isinstance(files, dict) and set(files) == RELEASE_FILES, "Release file whitelist mismatch")
    for name, checksum in files.items():
        path = directory / name
        require(path.is_file() and isinstance(checksum, str) and re.fullmatch(r"[0-9a-f]{64}", checksum)
                and digest_file(path) == checksum, "Release checksum mismatch")
    if (directory / "checksums.sha256").is_file():
        expected = "".join(files[name] + "  " + name + "\n" for name in sorted(files))
        require((directory / "checksums.sha256").read_text(encoding="utf-8") == expected, "Checksum list mismatch")
    validate_image_archive(directory / "image.tar", image)
    return manifest
