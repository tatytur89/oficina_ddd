"""Deploy API-owned migrations and manifests to the explicit, isolated Fase 3 kind cluster."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
NAMESPACE = "oficina-fase3"
PART_OF = "oficina-fase3"


def command(args, data=None, check=True, timeout=180):
    result = subprocess.run(args, input=data, text=True, encoding="utf-8", capture_output=True, cwd=ROOT, timeout=timeout)
    if check and result.returncode:
        raise RuntimeError("Local Kubernetes deployment step failed; sensitive command output was omitted")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kubeconfig", type=Path, required=True)
    parser.add_argument("--context", choices=["kind-oficina-local-fase3"], required=True)
    parser.add_argument("--database-outputs", type=Path, required=True)
    parser.add_argument("--api-env-file", type=Path, required=True)
    parser.add_argument("--migration-package", type=Path, required=True)
    parser.add_argument("--image", default="oficina-api:fase3-local")
    parser.add_argument("--migration-image", default="postgres:16")
    parser.add_argument("--migrations-only", action="store_true")
    parser.add_argument("--otlp-endpoint", help="Explicit collector reachable from the new cluster; disabled when omitted")
    args = parser.parse_args()
    if not re.fullmatch(r"oficina-api:[a-zA-Z0-9_.-]+", args.image):
        raise ValueError("Use an explicit local oficina-api image tag")
    if not args.migration_image.startswith("postgres:16") or any(c.isspace() for c in args.migration_image):
        raise ValueError("Use a PostgreSQL 16 client image for migrations")
    kube = ["kubectl", "--kubeconfig", str(args.kubeconfig.resolve(strict=True)), "--context", args.context]

    def kubectl(parts, data=None, check=True, timeout=180):
        return command(kube + parts, data, check, timeout)

    selected = json.loads(kubectl(["config", "view", "--minify", "-o", "json"]).stdout)
    if not re.fullmatch(r"https://127\.0\.0\.1:[0-9]+", selected["clusters"][0]["cluster"]["server"]):
        raise ValueError("Only the isolated loopback kind API is accepted")
    nodes = json.loads(kubectl(["get", "nodes", "-o", "json"]).stdout)["items"]
    if len(nodes) != 2 or any(not node["metadata"]["name"].startswith("oficina-local-fase3-") for node in nodes):
        raise ValueError("Unexpected cluster identity; existing clusters are not adopted")
    kubectl(["wait", "--for=condition=Ready", "nodes", "--all", "--timeout=180s"], timeout=200)
    db = json.loads(args.database_outputs.resolve(strict=True).read_text(encoding="utf-8-sig"))

    def output(name):
        value = db.get(name)
        return value.get("value") if isinstance(value, dict) else value

    host, database = output("service_host"), output("database_name")
    if not isinstance(host, str) or not re.fullmatch(r"postgres\.oficina-db-test-[a-z0-9-]+\.svc\.cluster\.local", host):
        raise ValueError("Database outputs must identify an isolated Fase 3 PostgreSQL Service")
    if database != "oficina_db":
        raise ValueError("Unexpected database name")
    values = {}
    for line in args.api_env_file.resolve(strict=True).read_text(encoding="utf-8-sig").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator or key in values:
            raise ValueError("Invalid explicit API environment file")
        values[key] = value
    for key in ("SPRING_DATASOURCE_PASSWORD", "JWT_SECRET", "ADMIN_USER", "ADMIN_PASSWORD"):
        if not values.get(key):
            raise ValueError("Required API credential is missing")
    if len(values["SPRING_DATASOURCE_PASSWORD"]) < 16 or len(values["JWT_SECRET"]) < 32 or len(values["ADMIN_PASSWORD"]) < 12:
        raise ValueError("API credentials do not meet the local minimum lengths")
    username = values.get("SPRING_DATASOURCE_USERNAME", "oficina_user")
    if username != "oficina_user":
        raise ValueError("Unexpected PostgreSQL application username")
    secret_values = {key: values[key] for key in ("SPRING_DATASOURCE_PASSWORD", "JWT_SECRET", "ADMIN_USER", "ADMIN_PASSWORD")}
    secret_values["SPRING_DATASOURCE_USERNAME"] = username

    artifact = args.migration_package.resolve(strict=True)
    manifest = json.loads((artifact / "manifest.json").read_text(encoding="utf-8"))
    filenames = manifest.get("files", {})
    if not filenames or "migrate.sh" not in filenames or not any(name.endswith(".sql") for name in filenames):
        raise ValueError("A checksummed application migration package is required")
    migration_data = {}
    for name, digest in filenames.items():
        if name != "migrate.sh" and not re.fullmatch(r"V[0-9]{3}__[a-z0-9_]+\.sql", name):
            raise ValueError("Unexpected migration artifact filename")
        content = (artifact / name).read_bytes()
        if not isinstance(digest, str) or hashlib.sha256(content).hexdigest() != digest:
            raise ValueError("Migration artifact checksum does not match its manifest")
        migration_data[name] = content.decode("utf-8")
    migration_data["manifest.json"] = json.dumps(manifest, sort_keys=True)
    if sum(len(text.encode("utf-8")) for text in migration_data.values()) > 900_000:
        raise ValueError("Migration package exceeds the bounded Kubernetes ConfigMap size")
    revision = hashlib.sha256(json.dumps(filenames, sort_keys=True).encode()).hexdigest()[:12]
    labels = {"app.kubernetes.io/part-of": PART_OF, "oficina.fiap.local/environment": "fase3"}
    base = ROOT / "k8s/fase3"
    existing = kubectl(["get", "namespace", NAMESPACE, "-o", "json"], check=False)
    if existing.returncode == 0:
        current = json.loads(existing.stdout)["metadata"].get("labels", {})
        if any(current.get(key) != value for key, value in labels.items()):
            raise ValueError("Namespace exists without the Fase 3 labels; refusing adoption")
    kubectl(["apply", "-f", str(base / "namespace.yaml")])
    kubectl(["apply", "-f", "-"], json.dumps({"apiVersion": "v1", "kind": "Secret",
            "metadata": {"name": "oficina-api-secret", "namespace": NAMESPACE, "labels": labels},
            "type": "Opaque", "data": {key: base64.b64encode(value.encode()).decode() for key, value in secret_values.items()}}))
    configmap_name, job_name = "oficina-migrations-" + revision, "oficina-schema-" + revision
    kubectl(["apply", "-f", "-"], json.dumps({"apiVersion": "v1", "kind": "ConfigMap",
            "metadata": {"name": configmap_name, "namespace": NAMESPACE, "labels": labels}, "data": migration_data}))
    job = json.loads((base / "migration-job.json").read_text(encoding="utf-8"))
    job["metadata"]["name"] = job_name
    job["metadata"]["annotations"] = {"oficina.fiap.local/migration-revision": revision}
    container = job["spec"]["template"]["spec"]["containers"][0]
    container["image"] = args.migration_image
    for variable in container["env"]:
        if variable["name"] == "PGHOST": variable["value"] = host
        if variable["name"] == "PGDATABASE": variable["value"] = database
    job["spec"]["template"]["spec"]["volumes"][0]["configMap"]["name"] = configmap_name
    previous = kubectl(["-n", NAMESPACE, "get", "job", job_name, "-o", "json"], check=False)
    if previous.returncode == 0:
        existing_job = json.loads(previous.stdout)
        if existing_job["metadata"].get("annotations", {}).get("oficina.fiap.local/migration-revision") != revision:
            raise ValueError("Migration Job identity mismatch")
        if existing_job.get("status", {}).get("failed", 0):
            raise RuntimeError("Existing migration Job failed; investigate it without recreating the database")
    else:
        kubectl(["apply", "-f", "-"], json.dumps(job))
    kubectl(["-n", NAMESPACE, "wait", "--for=condition=Complete", "job/" + job_name, "--timeout=300s"], timeout=320)
    report = {"namespace": NAMESPACE, "migration_job": job_name, "migration_revision": revision,
              "migration_status": "complete", "api_deployed": False}
    if not args.migrations_only:
        kubectl(["get", "crd", "middlewares.traefik.io"])
        kubectl(["wait", "--for=condition=Available", "apiservice/v1beta1.metrics.k8s.io", "--timeout=120s"], timeout=140)
        image_id = command(["docker", "image", "inspect", args.image, "--format", "{{.Id}}"], check=True).stdout.strip()
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
            raise ValueError("Invalid local application image identity")
        command(["kind", "load", "docker-image", args.image, "--name", "oficina-local-fase3"], timeout=300)
        with tempfile.TemporaryDirectory(prefix="oficina-fase3-api-") as temporary:
            rendered = Path(temporary) / "manifests"
            shutil.copytree(base, rendered)
            configuration = json.loads((rendered / "configmap.yaml").read_text(encoding="utf-8"))
            configuration["data"].update({"SPRING_DATASOURCE_URL": f"jdbc:postgresql://{host}:5432/{database}",
                                          "DATABASE_HOST": host, "DATABASE_NAME": database})
            if args.otlp_endpoint:
                configuration["data"].update({"OTEL_TRACES_ENABLED": "true",
                        "MANAGEMENT_OPENTELEMETRY_TRACING_EXPORT_OTLP_ENDPOINT": args.otlp_endpoint})
            (rendered / "configmap.yaml").write_text(json.dumps(configuration), encoding="utf-8")
            deployment = json.loads((rendered / "deployment.yaml").read_text(encoding="utf-8"))
            deployment["spec"]["template"]["spec"]["containers"][0]["image"] = args.image
            runtime_hash = hashlib.sha256(json.dumps({"config": configuration["data"], "secrets": secret_values}, sort_keys=True).encode()).hexdigest()
            deployment["spec"]["template"]["metadata"]["annotations"] = {
                "oficina.fiap.local/image-id": image_id, "oficina.fiap.local/migration-revision": revision,
                "oficina.fiap.local/runtime-hash": runtime_hash}
            (rendered / "deployment.yaml").write_text(json.dumps(deployment), encoding="utf-8")
            kubectl(["apply", "-k", str(rendered)])
        kubectl(["-n", NAMESPACE, "rollout", "status", "deployment/oficina-api", "--timeout=300s"], timeout=320)
        report.update({"api_deployed": True, "image": args.image, "image_id": image_id,
                       "ingress_host": "oficina-fase3.local", "management_port": 9090})
    destination = ROOT / "target/kubernetes-local-deploy.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("Migration complete; " + ("API rollout ready." if report["api_deployed"] else "API deferred for reader/Auth bootstrap."))
    print("Evidence: target/kubernetes-local-deploy.json; credentials were not printed or saved to manifests.")


if __name__ == "__main__":
    main()
