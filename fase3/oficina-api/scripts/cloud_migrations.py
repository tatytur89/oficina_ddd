"""Render immutable cloud migration resources offline; never execute SQL or apply."""
import hashlib
import json
import re

from render_cloud_deployment import render as validate_cloud_configuration

POSTGRES_IMAGE = "postgres:16@sha256:ce81150802644ddfac1db4da9e63be6f2a3818aa6ee98a7a28838aeea65dc37a"
MAX_BYTES = 900_000


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Duplicate migration manifest field")
        result[key] = value
    return result


def render(config, migrations, commit_sha):
    validate_cloud_configuration(config)
    require(isinstance(commit_sha, str) and re.fullmatch(r"[0-9a-f]{40}", commit_sha)
            and config["commit_sha"] == commit_sha, "Migration commit differs from deployment")
    require(isinstance(migrations, dict) and 3 <= len(migrations) <= 100, "Invalid migration bundle size")
    require(all(isinstance(name, str) and isinstance(content, bytes) for name, content in migrations.items()),
            "Migration bundle requires named bytes")
    require(sum(len(content) for content in migrations.values()) <= MAX_BYTES, "Migration bundle exceeds ConfigMap budget")
    require({"manifest.json", "migrate.sh"} <= migrations.keys(), "Missing migration manifest or runner")
    versions = []
    for name in migrations:
        if name in {"manifest.json", "migrate.sh"}:
            continue
        match = re.fullmatch(r"V([0-9]{3})__[a-z0-9_]+\.sql", name)
        require(match is not None and int(match[1]) > 0, "Unsafe migration filename")
        versions.append(int(match[1]))
    require(versions and len(versions) == len(set(versions)), "Duplicate or missing migration versions")
    manifest = json.loads(migrations["manifest.json"].decode("utf-8"), object_pairs_hook=unique_object)
    require(isinstance(manifest, dict) and set(manifest) == {"source_sha", "files"}
            and manifest["source_sha"] == commit_sha and isinstance(manifest["files"], dict), "Migration provenance mismatch")
    require(set(manifest["files"]) == migrations.keys() - {"manifest.json"}, "Migration manifest file set mismatch")
    for name, expected in manifest["files"].items():
        require(isinstance(expected, str) and re.fullmatch(r"[0-9a-f]{64}", expected)
                and hashlib.sha256(migrations[name]).hexdigest() == expected, "Migration content checksum mismatch")
    data = {name: content.decode("utf-8") for name, content in migrations.items()}
    require(all("\x00" not in value for value in data.values()), "Migration files must be UTF-8 text without NUL")
    bundle_sha = hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    suffix = commit_sha[:12] + "-" + bundle_sha[:12]
    cm_name, job_name = "oficina-migrations-" + suffix, "oficina-migrate-" + suffix
    labels = {"app.kubernetes.io/name": "oficina-api-migration", "app.kubernetes.io/part-of": "oficina-ddd",
              "oficina.fiap.cloud/environment": config["environment"]}
    def metadata(name):
        return {"name": name, "namespace": "oficina-" + config["environment"], "labels": dict(labels),
                "annotations": {"oficina.fiap.cloud/commit-sha": commit_sha, "oficina.fiap.cloud/bundle-sha256": bundle_sha}}
    cm = {"apiVersion": "v1", "kind": "ConfigMap", "metadata": metadata(cm_name), "immutable": True, "data": data}
    require(len(json.dumps(cm, ensure_ascii=False).encode("utf-8")) <= MAX_BYTES, "Serialized ConfigMap exceeds budget")
    env = {"PGHOST": config["database"]["host"], "PGPORT": "5432", "PGDATABASE": config["database"]["name"],
           "PGSSLMODE": "verify-full", "PGSSLROOTCERT": "/etc/oficina/ca/root.crt",
           "PGCONNECT_TIMEOUT": "10", "MIGRATIONS_DIR": "/migrations", "TMPDIR": "/tmp"}
    container = {
        "name": "migrate", "image": POSTGRES_IMAGE, "imagePullPolicy": "IfNotPresent",
        "command": ["sh", "/migrations/migrate.sh"],
        "env": [{"name": key, "value": value} for key, value in env.items()] + [
            {"name": key, "valueFrom": {"secretKeyRef": {"name": "api-migration", "key": key}}} for key in ("PGUSER", "PGPASSWORD")],
        "securityContext": {"readOnlyRootFilesystem": True, "allowPrivilegeEscalation": False,
                            "capabilities": {"drop": ["ALL"]}},
        "resources": {"requests": {"cpu": "50m", "memory": "64Mi"}, "limits": {"cpu": "500m", "memory": "256Mi"}},
        "volumeMounts": [{"name": "migrations", "mountPath": "/migrations", "readOnly": True},
                         {"name": "database-ca", "mountPath": "/etc/oficina/ca", "readOnly": True},
                         {"name": "tmp", "mountPath": "/tmp"}],
    }
    job = {"apiVersion": "batch/v1", "kind": "Job", "metadata": metadata(job_name), "spec": {
        "ttlSecondsAfterFinished": 3600, "activeDeadlineSeconds": 240, "backoffLimit": 0,
        "template": {"metadata": {"labels": dict(labels)}, "spec": {
            "restartPolicy": "Never", "automountServiceAccountToken": False,
            "securityContext": {"runAsNonRoot": True, "runAsUser": 999, "runAsGroup": 999, "fsGroup": 999,
                                "seccompProfile": {"type": "RuntimeDefault"}},
            "containers": [container], "volumes": [
                {"name": "migrations", "configMap": {"name": cm_name}},
                {"name": "database-ca", "configMap": {"name": config["database"]["ca_config_map"],
                    "items": [{"key": "root.crt", "path": "root.crt"}]}},
                {"name": "tmp", "emptyDir": {"sizeLimit": "32Mi"}}],
        }}}}
    # A new database/CA/image configuration must not reuse an old completed Job.
    template_sha = hashlib.sha256(json.dumps(job['spec']['template'], sort_keys=True).encode()).hexdigest()
    job['metadata']['name'] += '-' + template_sha[:8]
    job['metadata']['annotations']['oficina.fiap.cloud/template-sha256'] = template_sha
    return [cm, job]
