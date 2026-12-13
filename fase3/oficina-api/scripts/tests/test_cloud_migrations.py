import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cloud_migrations import POSTGRES_IMAGE, render

COMMIT = "a" * 40


def config():
    return {"environment": "dev", "aws_region": "sa-east-1", "aws_account_id": "123456789012",
            "commit_sha": COMMIT, "image": "123456789012.dkr.ecr.sa-east-1.amazonaws.com/oficina/api@sha256:" + "b" * 64,
            "database": {"host": "oficina.abcdefgh.sa-east-1.rds.amazonaws.com", "name": "oficina_db", "ca_config_map": "rds-ca"},
            "jwks_uri": "https://abcdef.execute-api.sa-east-1.amazonaws.com/.well-known/jwks.json"}


def migrations():
    files = {"V001__initial.sql": b"CREATE TABLE example(id integer);\n", "migrate.sh": b"#!/bin/sh\nset -eu\n"}
    files["manifest.json"] = json.dumps({"source_sha": COMMIT, "files": {
        name: hashlib.sha256(data).hexdigest() for name, data in files.items()}}).encode()
    return files


class CloudMigrationsTest(unittest.TestCase):
    def test_deterministic_immutable_configmap_and_job(self):
        cm, job = render(config(), migrations(), COMMIT)
        self.assertTrue(cm["immutable"])
        self.assertEqual([cm, job], render(config(), migrations(), COMMIT))
        self.assertEqual(job["metadata"]["namespace"], "oficina-dev")
        self.assertEqual(job["spec"]["template"]["spec"]["volumes"][0]["configMap"]["name"], cm["metadata"]["name"])
        self.assertNotEqual(job["spec"]["template"]["metadata"]["labels"]["app.kubernetes.io/name"], "oficina-api")

    def test_nonroot_tls_and_secret_references_without_plain_credentials(self):
        _, job = render(config(), migrations(), COMMIT)
        spec = job["spec"]["template"]["spec"]
        self.assertFalse(spec["automountServiceAccountToken"])
        self.assertEqual(spec["securityContext"]["runAsUser"], 999)
        self.assertEqual(spec["securityContext"]["seccompProfile"]["type"], "RuntimeDefault")
        container = spec["containers"][0]
        self.assertEqual(container["image"], POSTGRES_IMAGE)
        self.assertTrue(container["securityContext"]["readOnlyRootFilesystem"])
        env = {entry["name"]: entry for entry in container["env"]}
        self.assertEqual(env["PGSSLMODE"]["value"], "verify-full")
        self.assertEqual(env["PGSSLROOTCERT"]["value"], "/etc/oficina/ca/root.crt")
        for key in ("PGUSER", "PGPASSWORD"):
            self.assertEqual(env[key]["valueFrom"]["secretKeyRef"], {"name": "api-migration", "key": key})
            self.assertNotIn("value", env[key])
        self.assertEqual(job["spec"]["backoffLimit"], 0)
        self.assertEqual(job["spec"]["activeDeadlineSeconds"], 240)
        self.assertEqual(job["spec"]["ttlSecondsAfterFinished"], 3600)

    def test_tamper_and_foreign_commit_rejected(self):
        files = migrations()
        files["V001__initial.sql"] += b"-- changed"
        with self.assertRaises(ValueError): render(config(), files, COMMIT)
        with self.assertRaises(ValueError): render(config(), migrations(), "c" * 40)
        files = migrations()
        manifest = json.loads(files["manifest.json"])
        manifest["source_sha"] = "c" * 40
        files["manifest.json"] = json.dumps(manifest).encode()
        with self.assertRaises(ValueError): render(config(), files, COMMIT)

    def test_unsafe_names_missing_runner_and_oversize_rejected(self):
        for name in ("../escape.sql", "V000__zero.sql", "V001__Upper.sql", "other.sh"):
            files = migrations()
            files[name] = b"bad"
            with self.assertRaises(ValueError): render(config(), files, COMMIT)
        files = migrations()
        del files["migrate.sh"]
        with self.assertRaises(ValueError): render(config(), files, COMMIT)
        files = migrations()
        files["V001__initial.sql"] = b"x" * 900001
        with self.assertRaises(ValueError): render(config(), files, COMMIT)

    def test_foreign_configuration_and_secret_fields_rejected(self):
        for key, value in (("environment", "other"), ("commit_sha", "c" * 40), ("password", "must-never-be-rendered")):
            candidate = copy.deepcopy(config())
            candidate[key] = value
            with self.assertRaises(ValueError): render(candidate, migrations(), COMMIT)

    def test_database_configuration_change_does_not_reuse_a_completed_job(self):
        first = render(config(), migrations(), COMMIT)
        changed = config()
        changed['database']['ca_config_map'] = 'new-public-ca'
        second = render(changed, migrations(), COMMIT)
        self.assertEqual(first[0]['metadata']['name'], second[0]['metadata']['name'])
        self.assertNotEqual(first[1]['metadata']['name'], second[1]['metadata']['name'])


if __name__ == "__main__":
    unittest.main()
