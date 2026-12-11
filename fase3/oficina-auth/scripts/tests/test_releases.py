"""Release acceptance/rejection gates without Docker, Kubernetes, network or secrets."""
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import release_support as releases
import deploy_release


class ReleaseGatesTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="oficina-auth-release-tests-")
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name) / "release"
        self.directory.mkdir()
        self.commit = "a" * 40

    def fixture(self, snapshot=False, oci=False):
        source = ({"kind": "snapshot", "git_sha": None, "revision": "b" * 64} if snapshot else
                  {"kind": "git", "git_sha": self.commit, "revision": self.commit})
        tag = releases.image_tag(source)
        config = json.dumps({"os": "linux", "architecture": "amd64", "rootfs": {"type": "layers", "diff_ids": []}}).encode()
        image_id = "sha256:" + hashlib.sha256(config).hexdigest()
        config_name = image_id[7:] + ".json"
        additional = {}
        if oci:
            config_name = "blobs/sha256/" + image_id[7:]
            leaf = json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.oci.image.manifest.v1+json",
                              "config": {"digest": image_id, "size": len(config)}, "layers": []}).encode()
            leaf_id = "sha256:" + hashlib.sha256(leaf).hexdigest()
            children = json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json",
                                   "manifests": [{"digest": leaf_id, "size": len(leaf),
                                                  "platform": {"architecture": "amd64", "os": "linux"}}]}).encode()
            image_id = "sha256:" + hashlib.sha256(children).hexdigest()
            additional = {
                "blobs/sha256/" + leaf_id[7:]: leaf,
                "blobs/sha256/" + image_id[7:]: children,
                "index.json": json.dumps({"schemaVersion": 2, "manifests": [{
                    "digest": image_id, "size": len(children),
                    "annotations": {"io.containerd.image.name": "docker.io/library/" + tag,
                                    "org.opencontainers.image.ref.name": tag.split(":", 1)[1]}
                }]}).encode(),
            }
        docker_manifest = [{"Config": config_name, "RepoTags": [tag], "Layers": []}]
        with tarfile.open(self.directory / "image.tar", "w") as archive:
            members = {config_name: config, "manifest.json": json.dumps(docker_manifest).encode(), **additional}
            for name, content in members.items():
                member = tarfile.TarInfo(name)
                member.size = len(content)
                archive.addfile(member, io.BytesIO(content))
        (self.directory / "oficina-auth.jar").write_bytes(b"fixture-only-jar")
        manifest = {"schema_version": 1, "component": "oficina-auth", "source": source,
                    "image": {"tag": tag, "id": image_id},
                    "files": {name: releases.digest_file(self.directory / name) for name in releases.RELEASE_FILES}}
        self.save(manifest)
        return manifest

    def save(self, manifest):
        (self.directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    def replace_archive_member(self, name, content):
        with tarfile.open(self.directory / "image.tar") as archive:
            members = {item.name: archive.extractfile(item).read() for item in archive.getmembers() if item.isfile()}
        members[name] = content
        with tarfile.open(self.directory / "image.tar", "w") as archive:
            for filename, data in members.items():
                item = tarfile.TarInfo(filename)
                item.size = len(data)
                archive.addfile(item, io.BytesIO(data))
        manifest = json.loads((self.directory / "manifest.json").read_text(encoding="utf-8"))
        manifest["files"]["image.tar"] = releases.digest_file(self.directory / "image.tar")
        self.save(manifest)

    def test_oci_index_identity_is_accepted_only_when_hash_graph_reaches_the_image_config(self):
        manifest = self.fixture(oci=True)
        self.assertEqual(releases.validate_release(self.directory, self.commit), manifest)
        with tarfile.open(self.directory / "image.tar") as archive:
            root = json.loads(archive.extractfile("blobs/sha256/" + manifest["image"]["id"][7:]).read())
        leaf = "blobs/sha256/" + root["manifests"][0]["digest"][7:]
        self.replace_archive_member(leaf, b'{"schemaVersion":2,"config":{}}')
        with self.assertRaises(releases.ReleaseError):
            releases.validate_release(self.directory, self.commit)

    def test_oci_index_annotation_must_bind_the_expected_tag(self):
        self.fixture(oci=True)
        with tarfile.open(self.directory / "image.tar") as archive:
            index = json.loads(archive.extractfile("index.json").read())
        index["manifests"][0]["annotations"]["io.containerd.image.name"] = "docker.io/library/other-image:tag"
        self.replace_archive_member("index.json", json.dumps(index).encode())
        with self.assertRaises(releases.ReleaseError):
            releases.validate_release(self.directory, self.commit)

    def test_git_release_requires_matching_expected_commit(self):
        manifest = self.fixture()
        self.assertEqual(releases.validate_release(self.directory, self.commit), manifest)
        with self.assertRaises(releases.ReleaseError):
            releases.validate_release(self.directory, "c" * 40)
        with self.assertRaises(releases.ReleaseError):
            releases.validate_release(self.directory)

    def test_snapshot_requires_explicit_permission_and_never_claims_git(self):
        manifest = self.fixture(snapshot=True)
        with self.assertRaises(releases.ReleaseError):
            releases.validate_release(self.directory)
        self.assertEqual(releases.validate_release(self.directory, allow_local_snapshot=True), manifest)
        with self.assertRaises(releases.ReleaseError):
            releases.validate_release(self.directory, self.commit, allow_local_snapshot=True)

    def test_changed_payload_or_unexpected_secret_file_is_rejected(self):
        self.fixture()
        (self.directory / "oficina-auth.jar").write_bytes(b"modified")
        with self.assertRaises(releases.ReleaseError):
            releases.validate_release(self.directory, self.commit)
        self.fixture()
        (self.directory / ".env").write_text("DO_NOT_EXPORT=fixture", encoding="utf-8")
        with self.assertRaises(releases.ReleaseError):
            releases.validate_release(self.directory, self.commit)

    def test_image_identity_and_tag_are_verified_before_loading(self):
        manifest = self.fixture()
        manifest["image"]["id"] = "sha256:" + "f" * 64
        self.save(manifest)
        with self.assertRaises(releases.ReleaseError):
            releases.validate_release(self.directory, self.commit)
        manifest = self.fixture()
        manifest["image"]["tag"] = "oficina-auth:another-version"
        self.save(manifest)
        with self.assertRaises(releases.ReleaseError):
            releases.validate_release(self.directory, self.commit)

    def test_optional_checksum_filename_cannot_hide_a_directory_of_private_inputs(self):
        self.fixture()
        hidden = self.directory / "checksums.sha256"
        hidden.mkdir()
        (hidden / "private.env").write_text("DO_NOT_EXPORT=fixture", encoding="utf-8")
        with self.assertRaises(releases.ReleaseError):
            releases.validate_release(self.directory, self.commit)

    def test_manifest_cannot_add_a_path_outside_the_release(self):
        manifest = self.fixture()
        manifest["files"]["../private.pem"] = "f" * 64
        self.save(manifest)
        with self.assertRaises(releases.ReleaseError):
            releases.validate_release(self.directory, self.commit)

    def test_snapshot_hash_ignores_generated_files_and_private_keys_but_tracks_source(self):
        source = Path(self.temporary.name) / "source"
        (source / "src").mkdir(parents=True)
        (source / "src/App.java").write_text("class App {}", encoding="utf-8")
        initial = releases.snapshot_revision(source)
        (source / "target").mkdir()
        (source / "target/result.log").write_text("generated", encoding="utf-8")
        (source / "src/private.pem").write_text("fixture private key", encoding="utf-8")
        self.assertEqual(initial, releases.snapshot_revision(source))
        (source / "src/App.java").write_text("class Changed {}", encoding="utf-8")
        self.assertNotEqual(initial, releases.snapshot_revision(source))

    def test_validate_only_does_not_read_machine_configuration_or_run_tools(self):
        self.fixture(snapshot=True)
        arguments = ["deploy_release.py", "--release-dir", str(self.directory), "--allow-local-snapshot", "--validate-only"]
        with patch.object(sys, "argv", arguments), patch.dict(os.environ, {}, clear=True), \
                patch.object(deploy_release, "run", side_effect=AssertionError("Native tool must not run")), \
                patch.object(deploy_release, "private_configuration", side_effect=AssertionError("Private configuration must not be read")):
            self.assertEqual(deploy_release.main(), 0)

    def test_github_actions_refuses_snapshot_even_with_local_override(self):
        self.fixture(snapshot=True)
        arguments = ["deploy_release.py", "--release-dir", str(self.directory), "--allow-local-snapshot", "--validate-only"]
        with patch.object(sys, "argv", arguments), patch.dict(os.environ, {"GITHUB_SHA": self.commit}, clear=True), \
                patch.object(deploy_release, "run", side_effect=AssertionError("Native tool must not run")):
            self.assertEqual(deploy_release.main(), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
