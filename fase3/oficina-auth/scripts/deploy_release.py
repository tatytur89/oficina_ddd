"""Deploy a validated Auth release to the explicitly owned local kind cluster."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import urllib.parse

from release_support import ReleaseError, require, run, validate_release


def private_configuration(root):
    filename = os.environ.get("OFICINA_LOCAL_AUTH_CONFIG", "")
    require(filename and Path(filename).is_absolute(), "Set OFICINA_LOCAL_AUTH_CONFIG to an explicit private JSON path")
    path = Path(filename)
    require(path.is_file(), "Private runner configuration file is missing")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    require(set(data) == {"kubeconfig", "context", "database_config", "key_directory"}, "Private configuration keys are invalid")
    require(data["context"] == "kind-oficina-local-fase3", "Only the dedicated local Phase 3 context is accepted")
    for key in ("kubeconfig", "database_config", "key_directory"):
        require(isinstance(data[key], str) and Path(data[key]).is_absolute(), "Private configuration paths must be absolute")
        data[key] = str(Path(data[key]).resolve(strict=True))
    require(Path(data["kubeconfig"]).is_file() and Path(data["database_config"]).is_file()
            and Path(data["key_directory"]).is_dir(), "Private configuration path types are invalid")
    require(all((Path(data["key_directory"]) / name).is_file() for name in ("private.pem", "public.pem")),
            "Explicit runtime key files are missing")
    return data


def owned_cluster(configuration):
    environment = os.environ.copy()
    if environment.get("DOCKER_CONTEXT"):
        endpoint = run(["docker", "context", "inspect", environment["DOCKER_CONTEXT"], "--format", "{{.Endpoints.docker.Host}}"])
    else:
        endpoint = environment.get("DOCKER_HOST") or run(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"])
    require(re.fullmatch(r"(?:npipe:/{2,4}\./pipe/[^/\r\n]+|unix:///[^\r\n]+)", endpoint), "Docker endpoint must be local")
    environment.pop("DOCKER_CONTEXT", None)
    environment["DOCKER_HOST"] = endpoint
    kubeconfig = Path(configuration["kubeconfig"])
    owner_file = kubeconfig.parent / "owner.json"
    require(owner_file.is_file(), "Cluster owner marker missing; existing clusters are never adopted")
    owner = json.loads(owner_file.read_text(encoding="utf-8-sig"))
    require(owner.get("name") == "oficina-local-fase3" and owner.get("status") == "ready"
            and Path(owner.get("root", "")).resolve() == kubeconfig.parent.parent.resolve(), "Cluster ownership mismatch")
    require(owner.get("engine_id") == run(["docker", "info", "--format", "{{.ID}}"], environment=environment),
            "Docker Engine differs from the cluster owner")
    ids = run(["docker", "ps", "-aq", "--no-trunc", "--filter", "label=io.x-k8s.kind.cluster=oficina-local-fase3"],
              environment=environment).splitlines()
    require(len(ids) == 2 and set(ids) == set(owner.get("node_ids", [])), "Cluster node identities differ from the owner")
    inspected = json.loads(run(["docker", "inspect", *ids], environment=environment))
    require(all(item["State"]["Running"] for item in inspected), "Owned cluster nodes must be running")
    base = ["kubectl", "--kubeconfig", configuration["kubeconfig"], "--context", configuration["context"]]
    selected = json.loads(run(base + ["config", "view", "--minify", "-o", "json"], environment=environment))
    require(re.fullmatch(r"https://127\.0\.0\.1:[0-9]+", selected["clusters"][0]["cluster"]["server"]),
            "Kubernetes API must be loopback")
    control = [item for item in inspected if item["Config"].get("Labels", {}).get("io.x-k8s.kind.role") == "control-plane"]
    port = urllib.parse.urlsplit(selected["clusters"][0]["cluster"]["server"]).port
    require(len(control) == 1 and any(binding.get("HostIp") == "127.0.0.1" and binding.get("HostPort") == str(port)
                for binding in control[0]["NetworkSettings"]["Ports"].get("6443/tcp") or []),
            "Kubeconfig API port differs from the owned control-plane")
    require(not any(user.get("user", {}).get("exec") or user.get("user", {}).get("auth-provider")
                    for user in selected.get("users", [])), "External kubeconfig credential plugins are not accepted")
    nodes = json.loads(run(base + ["get", "nodes", "-o", "json"], environment=environment))["items"]
    require({node["metadata"]["name"] for node in nodes} == {"oficina-local-fase3-control-plane", "oficina-local-fase3-worker"},
            "Unexpected Kubernetes nodes")
    require(all(any(condition.get("type") == "Ready" and condition.get("status") == "True"
                    for condition in node.get("status", {}).get("conditions", [])) for node in nodes), "Owned Kubernetes nodes must be ready")
    return environment


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-dir", required=True, type=Path)
    parser.add_argument("--expected-commit")
    parser.add_argument("--allow-local-snapshot", action="store_true")
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    try:
        manifest = validate_release(args.release_dir, args.expected_commit, args.allow_local_snapshot)
        github_sha = os.environ.get("GITHUB_SHA")
        if github_sha:
            require(not args.allow_local_snapshot and manifest["source"]["kind"] == "git"
                    and github_sha == args.expected_commit, "GitHub Actions cannot deploy a snapshot or another commit")
        if args.validate_only:
            print("Auth release provenance/checksums validated; no Docker, Kubernetes or private configuration was accessed.")
            return 0
        if manifest["source"]["kind"] == "git":
            require(run(["git", "-C", str(root), "rev-parse", "HEAD"]) == args.expected_commit,
                    "Deployment code checkout differs from the release commit")
        configuration = private_configuration(root)
        environment = owned_cluster(configuration)
        run(["docker", "image", "load", "--input", str((args.release_dir / "image.tar").resolve())], environment=environment)
        image = manifest["image"]
        loaded = run(["docker", "image", "inspect", image["tag"], "--format", "{{.Id}}"], environment=environment)
        require(loaded == image["id"], "Loaded Docker image differs from the validated release")
        run([sys.executable, str(root / "scripts/deploy_kubernetes_local.py"),
             "--kubeconfig", configuration["kubeconfig"], "--context", configuration["context"],
             "--database-config", configuration["database_config"], "--key-directory", configuration["key_directory"],
             "--image", image["tag"]], environment=environment, timeout=600)
        print("Validated Auth release deployed to the owned local Kubernetes cluster; no secrets were printed.")
        return 0
    except (ReleaseError, OSError, ValueError, KeyError, TypeError):
        print("Auth release validation/deployment failed; private inputs and native output were omitted.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
