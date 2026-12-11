"""Read-only acceptance checks for the separately owned Phase 3 kind cluster.

Requires explicit context, kubeconfig, images and migration artifact. Never applies
manifests, reads Kubernetes Secrets, starts containers, adopts a cluster or prints
credentials. CPF is read from an environment variable. One loopback management
port-forward belongs exclusively to this process and is closed after checking.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

from check_observability import CheckFailure, NoRedirect, local_url, require


CLUSTER = "oficina-local-fase3"
CONTEXT = "kind-" + CLUSTER
MAX_HTTP_BYTES = 1024 * 1024


def command(arguments, environment=None, timeout=30):
    try:
        result = subprocess.run(arguments, capture_output=True, text=True, encoding="utf-8",
                                env=environment, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise CheckFailure("local tool unavailable or command timeout") from None
    if result.returncode:
        # Native stderr can contain credentials or API responses; never echo it.
        raise CheckFailure("local read command failed")
    return result.stdout.strip()


def docker_environment():
    environment = os.environ.copy()
    context = environment.get("DOCKER_CONTEXT")
    if context:
        endpoint = command(["docker", "context", "inspect", context,
                            "--format", "{{.Endpoints.docker.Host}}"])
    elif environment.get("DOCKER_HOST"):
        endpoint = environment["DOCKER_HOST"]
    else:
        endpoint = command(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"])
    require(re.fullmatch(r"(?:npipe:/{2,4}\./pipe/[^/\r\n]+|unix:///[^\r\n]+)", endpoint),
            "Docker must use a local named pipe or Unix socket")
    environment.pop("DOCKER_CONTEXT", None)
    environment["DOCKER_HOST"] = endpoint
    return environment


def docker_nodes(environment, cluster):
    ids = command(["docker", "ps", "-aq", "--no-trunc", "--filter",
                   "label=io.x-k8s.kind.cluster=" + cluster], environment).splitlines()
    return json.loads(command(["docker", "inspect", *ids], environment)) if ids else []


def legacy_snapshot(environment):
    return {"cluster": "oficina-local", "nodes": sorted([
        {"id": item["Id"], "name": item["Name"], "status": item["State"]["Status"],
         "ports": item["NetworkSettings"].get("Ports", {})}
        for item in docker_nodes(environment, "oficina-local")
    ], key=lambda item: item["name"])}


def http(base, path, host=None, headers=None, body=None):
    url = base + path
    all_headers = {"Accept": "application/json", **(headers or {})}
    if host:
        all_headers["Host"] = host
    data = None
    if body is not None:
        all_headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, headers=all_headers)
    try:
        response = urllib.request.build_opener(NoRedirect()).open(request, timeout=10)
    except urllib.error.HTTPError as failure:
        response = failure
    except (OSError, urllib.error.URLError):
        raise CheckFailure("loopback HTTP endpoint unavailable") from None
    with response:
        raw = response.read(MAX_HTTP_BYTES + 1)
        require(len(raw) <= MAX_HTTP_BYTES, "HTTP response exceeded read limit")
        try:
            parsed = json.loads(raw)
        except (ValueError, UnicodeError):
            parsed = None
        return response.status, parsed


class Kubernetes:
    def __init__(self, kubeconfig, context):
        self.base = ["kubectl", "--kubeconfig", str(kubeconfig), "--context", context]

    def json(self, *arguments):
        return json.loads(command(self.base + list(arguments)))

    def resource(self, kind, name=None, namespace=None, selector=None):
        arguments = (["-n", namespace] if namespace else []) + ["get", kind]
        if name:
            arguments.append(name)
        if selector:
            arguments += ["-l", selector]
        return self.json(*arguments, "-o", "json")


def check_ownership(args, environment):
    kubeconfig = args.kubeconfig.resolve()
    require(kubeconfig.is_file(), "explicit kubeconfig does not exist")
    require(args.context == CONTEXT, "only the separately named Phase 3 cluster is accepted")
    kubernetes = Kubernetes(kubeconfig, args.context)
    configuration = kubernetes.json("config", "view", "--minify", "-o", "json")
    require(configuration.get("current-context") == CONTEXT, "selected context mismatch")
    for user in configuration.get("users", []):
        require(not user.get("user", {}).get("exec") and not user.get("user", {}).get("auth-provider"),
                "external credential plugins are not accepted for this local check")
    server = configuration["clusters"][0]["cluster"]["server"]
    require(re.fullmatch(r"https://127\.0\.0\.1:[0-9]+", server), "Kubernetes API must be loopback")
    owner_path = kubeconfig.parent / "owner.json"
    require(owner_path.is_file(), "cluster ownership marker missing; cluster will not be adopted")
    owner = json.loads(owner_path.read_text(encoding="utf-8-sig"))
    require(owner.get("name") == CLUSTER and owner.get("status") == "ready", "ownership marker is not ready")
    require(Path(owner.get("root", "")).resolve() == kubeconfig.parent.parent.resolve(), "ownership root mismatch")
    engine = command(["docker", "info", "--format", "{{.ID}}"], environment)
    require(engine and owner.get("engine_id") == engine, "Docker Engine differs from the owner marker")
    containers = docker_nodes(environment, CLUSTER)
    require(len(containers) == 2 and {item["Id"] for item in containers} == set(owner.get("node_ids", [])),
            "cluster container identities differ from the owner marker")
    control = [item for item in containers if item["Config"]["Labels"].get("io.x-k8s.kind.role") == "control-plane"]
    require(len(control) == 1 and all(item["State"]["Running"] for item in containers), "owned nodes must be running")
    port = urllib.parse.urlsplit(server).port
    bindings = control[0]["NetworkSettings"]["Ports"].get("6443/tcp") or []
    require(any(item.get("HostIp") == "127.0.0.1" and item.get("HostPort") == str(port) for item in bindings),
            "kubeconfig does not point to the owned control-plane port")
    nodes = kubernetes.resource("nodes")["items"]
    require({node["metadata"]["name"] for node in nodes} == {CLUSTER + "-control-plane", CLUSTER + "-worker"},
            "unexpected Kubernetes nodes")
    require(all(any(c["type"] == "Ready" and c["status"] == "True" for c in node["status"]["conditions"])
                for node in nodes), "Kubernetes nodes are not ready")
    ready = command(kubernetes.base + ["get", "--raw=/readyz"])
    require(ready == "ok", "Kubernetes API is not ready")
    return kubernetes


def check_migration(kubernetes, args):
    match = re.fullmatch(r"oficina-schema-([0-9a-f]{12})", args.migration_job)
    require(match, "explicit migration Job name must include its revision")
    job = kubernetes.resource("job", args.migration_job, args.namespace)
    require(any(c.get("type") == "Complete" and c.get("status") == "True"
                for c in job.get("status", {}).get("conditions", [])), "migration Job has not completed")
    require(not job.get("status", {}).get("failed", 0), "migration Job reports failures")
    require(job["metadata"].get("labels", {}).get("app.kubernetes.io/part-of") == "oficina-fase3",
            "migration Job is not labeled for Phase 3")
    pod_spec = job["spec"]["template"]["spec"]
    require(pod_spec.get("automountServiceAccountToken") is False, "migration Job must not mount a service-account token")
    config_name = "oficina-migrations-" + match.group(1)
    require(any(volume.get("configMap", {}).get("name") == config_name for volume in pod_spec.get("volumes", [])),
            "migration Job does not reference its versioned ConfigMap")
    data = kubernetes.resource("configmap", config_name, args.namespace).get("data", {})
    manifest = json.loads(data.get("manifest.json", "{}"))
    expected = json.loads(args.migration_manifest.read_text(encoding="utf-8-sig"))
    require(manifest == expected, "deployed migration manifest differs from the supplied artifact")
    files = manifest.get("files", {})
    require(files and "migrate.sh" in files and any(name.startswith("V004") for name in files),
            "migration artifact is missing its runner or current history migration")
    require(set(data) == set(files) | {"manifest.json"}, "migration ConfigMap contains missing or unexpected files")
    for name, digest in files.items():
        require(Path(name).name == name and ".." not in name, "invalid migration filename")
        actual = hashlib.sha256(data[name].encode()).hexdigest()
        require(actual == digest, "migration content checksum mismatch")


def check_workloads(kubernetes, args):
    for name, image in (("oficina-api", args.api_image), ("oficina-auth", args.auth_image)):
        deployment = kubernetes.resource("deployment", name, args.namespace)
        desired = deployment["spec"].get("replicas", 1)
        state = deployment.get("status", {})
        require(state.get("observedGeneration", 0) >= deployment["metadata"].get("generation", 1), "deployment is not observed")
        require(state.get("updatedReplicas", 0) == desired and state.get("availableReplicas", 0) == desired,
                "deployment replicas are not fully available")
        container = deployment["spec"]["template"]["spec"]["containers"][0]
        require(container.get("image") == image, "deployment image differs from the explicit expected image")
        pods = kubernetes.resource("pods", namespace=args.namespace,
                                   selector="app.kubernetes.io/name=" + name)["items"]
        require(pods and all(any(c["type"] == "Ready" and c["status"] == "True"
                                for c in pod.get("status", {}).get("conditions", [])) for pod in pods),
                "application Pods are not all ready")
        require(all(pod["spec"]["containers"][0].get("image") == image for pod in pods),
                "a running application Pod still references another image")
        require(all(status.get("ready") and status.get("imageID") for pod in pods
                    for status in pod.get("status", {}).get("containerStatuses", [])), "container image/readiness missing")
    hpa = kubernetes.resource("hpa", "oficina-api", args.namespace)
    require(hpa["spec"].get("minReplicas") == 2 and hpa["spec"].get("maxReplicas") == 5,
            "HPA must retain the intended 2..5 range")
    require(any(metric.get("resource", {}).get("name") == "cpu"
                and metric["resource"].get("target", {}).get("averageUtilization") == 70
                for metric in hpa["spec"].get("metrics", [])), "HPA CPU target differs from 70 percent")
    require(any(condition.get("type") == "ScalingActive" and condition.get("status") == "True"
                for condition in hpa.get("status", {}).get("conditions", [])), "HPA has no active metrics")
    metrics = kubernetes.json("get", "--raw=/apis/metrics.k8s.io/v1beta1/namespaces/" + args.namespace + "/pods")
    api_pods = {pod["metadata"]["name"] for pod in kubernetes.resource("pods", namespace=args.namespace,
                selector="app.kubernetes.io/name=oficina-api")["items"]}
    measured = {item["metadata"]["name"] for item in metrics.get("items", [])
                if item["metadata"]["name"] in api_pods and item.get("containers") and all(
                    re.fullmatch(r"[0-9]+(?:\.[0-9]+)?(?:n|u|m)?", c.get("usage", {}).get("cpu", ""))
                    and re.fullmatch(r"[1-9][0-9]*(?:Ki|Mi|Gi|Ti)?", c.get("usage", {}).get("memory", ""))
                    for c in item.get("containers", []))}
    require(measured == api_pods, "Metrics API lacks CPU/memory usage for an API Pod")


def check_gateway(args):
    status, info = http(args.gateway, "/api/v1/info", args.host)
    require(status == 200 and isinstance(info, dict) and info.get("status") == "success", "gateway API probe failed")
    if args.expected_commit:
        require(info.get("dados", {}).get("commit") == args.expected_commit, "API commit differs from the expected build")
    status, jwks = http(args.gateway, "/.well-known/jwks.json", args.host)
    keys = jwks.get("keys", []) if isinstance(jwks, dict) else []
    require(status == 200 and keys, "gateway does not expose trusted public JWKS")
    require(all(key.get("kty") == "RSA" and key.get("alg") == "RS256"
                and not ({"d", "p", "q", "dp", "dq", "qi", "oth"} & set(key)) for key in keys),
            "JWKS contains invalid or private key fields")
    cpf = os.environ.get(args.cpf_env, "")
    require(bool(re.fullmatch(r"[0-9]{11}", cpf)), "provide an active fixture CPF through the configured environment variable")
    status, issued = http(args.gateway, "/api/v1/auth/clientes/token", args.host, body={"cpf": cpf})
    require(status == 200 and isinstance(issued, dict), "CPF authentication through the gateway failed")
    token = issued.get("access_token", "")
    client_id = issued.get("cliente_id", "")
    require(isinstance(token, str) and token and re.fullmatch(r"[1-9][0-9]*", str(client_id)), "invalid client token contract")
    require(issued.get("token_type") == "Bearer" and issued.get("expires_in") == 900, "invalid token lifetime or type")
    # API acceptance, rather than an unverified local decode, proves the key/identity integration.
    status, own_orders = http(args.gateway, "/api/v1/ordens-servico/cliente/" + str(client_id), args.host,
                               headers={"Authorization": "Bearer " + token})
    require(status == 200 and isinstance(own_orders, dict), "authenticated own-order request failed")
    status, _ = http(args.gateway, "/api/v1/ordens-servico", args.host,
                     headers={"Authorization": "Bearer " + token})
    require(status == 403, "client token must not access the global operational queue")
    status, _ = http(args.gateway, "/api/v1/ordens-servico/cliente/" + str(client_id), args.host,
                     headers={"Authorization": "Bearer invalid-token"})
    require(status == 401, "invalid JWT must be rejected")
    for path in ("/actuator/health", "/actuator/prometheus"):
        status, _ = http(args.gateway, path, args.host)
        require(status in (403, 404), "private management endpoint is published by the gateway")


def check_private_health(kubernetes, args):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    forward = subprocess.Popen(kubernetes.base + ["-n", args.namespace, "port-forward", "--address=127.0.0.1",
                               "deployment/oficina-api", str(port) + ":9090"], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, **flags)
    try:
        for _ in range(40):
            try:
                status, readiness = http("http://127.0.0.1:" + str(port), "/actuator/health/readiness")
                if status == 200 and isinstance(readiness, dict) and readiness.get("status") == "UP":
                    break
            except CheckFailure:
                pass
            require(forward.poll() is None, "owned management port-forward exited")
            time.sleep(.5)
        else:
            raise CheckFailure("private readiness did not become UP")
        status, liveness = http("http://127.0.0.1:" + str(port), "/actuator/health/liveness")
        require(status == 200 and isinstance(liveness, dict) and liveness.get("status") == "UP", "private liveness is not UP")
    finally:
        forward.terminate()
        try:
            forward.wait(timeout=10)
        except subprocess.TimeoutExpired:
            forward.kill()
            forward.wait(timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kubeconfig", type=Path, required=True)
    parser.add_argument("--context", required=True)
    parser.add_argument("--namespace", default="oficina-fase3")
    parser.add_argument("--gateway", type=local_url, default="http://127.0.0.1:8091")
    parser.add_argument("--host", default="oficina-fase3.local")
    parser.add_argument("--api-image", required=True)
    parser.add_argument("--auth-image", required=True)
    parser.add_argument("--migration-job", required=True)
    parser.add_argument("--migration-manifest", type=Path, required=True)
    parser.add_argument("--expected-commit")
    parser.add_argument("--cpf-env", default="OFICINA_TEST_CPF")
    parser.add_argument("--legacy-baseline", type=Path)
    parser.add_argument("--capture-legacy", action="store_true", help="print the read-only legacy Docker baseline and exit")
    args = parser.parse_args()
    if args.namespace != "oficina-fase3" or not re.fullmatch(r"[a-z0-9.-]+", args.host):
        parser.error("only the dedicated Phase 3 namespace and a plain host name are supported")
    tool_dir = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/OficinaTools/bin"
    if tool_dir.is_dir():
        os.environ["PATH"] = str(tool_dir) + os.pathsep + os.environ.get("PATH", "")
    try:
        environment = docker_environment()
        before = legacy_snapshot(environment)
        if args.capture_legacy:
            print(json.dumps(before, indent=2))
            return 0
        if args.legacy_baseline:
            require(before == json.loads(args.legacy_baseline.read_text(encoding="utf-8-sig")),
                    "legacy cluster differs from its pre-deploy baseline")
        kubernetes = check_ownership(args, environment)
        print("PASS: explicit Phase 3 kubeconfig, context, ownership, Engine and node identities", flush=True)
        check_migration(kubernetes, args)
        print("PASS: completed migration Job and artifact checksums", flush=True)
        check_workloads(kubernetes, args)
        print("PASS: expected images, ready replicas, HPA and Kubernetes CPU/memory metrics", flush=True)
        check_gateway(args)
        print("PASS: gateway, CPF/JWT integration and route authorization", flush=True)
        check_private_health(kubernetes, args)
        print("PASS: private readiness/liveness without publishing management", flush=True)
        require(legacy_snapshot(environment) == before, "legacy cluster changed during verification")
        print("PASS: legacy Docker node identities, state and ports preserved", flush=True)
        print("NOTE: HPA configuration/metrics are verified; automatic scale-out under load is a separate exercise.")
        return 0
    except CheckFailure as failure:
        print("FAIL: " + str(failure))
        return 1
    except (OSError, ValueError, KeyError, TypeError):
        # No raw resource, subprocess stderr, HTTP body or credentials in diagnostics.
        print("FAIL: a local Kubernetes acceptance check did not pass; inspect the corresponding resource privately.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
