"""Opt-in CD for an already bootstrapped, privately owned local installation."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import shutil
from urllib.parse import urlparse


def require(condition, message):
    if not condition:
        raise ValueError(message)


def run(args, env=None):
    result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    # Terraform/Helm can echo sensitive state or values: never relay their raw output.
    require(result.returncode == 0, f"Local command failed: {Path(args[0]).name}; inspect privately on runner")
    return result.stdout


def private_path(value, checkout, exists=True):
    path = Path(value)
    require(path.is_absolute(), "Configuration paths must be absolute")
    path = path.resolve()
    require(not path.is_relative_to(checkout) and not checkout.is_relative_to(path), "Persistent paths must be outside checkout")
    if exists:
        require(path.exists(), "Configured private path does not exist")
    return path


def require_private_acl(path):
    require(os.name == "nt", "Local CD requires the configured Windows runner")
    env = dict(os.environ, OFICINA_ACL_TARGET=str(path))
    command = "$allowed=@([Security.Principal.WindowsIdentity]::GetCurrent().User.Value,'S-1-5-18','S-1-5-32-544'); $bad=@((Get-Acl -LiteralPath $env:OFICINA_ACL_TARGET).Access | Where-Object { $_.AccessControlType -eq 'Allow' -and $_.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value -notin $allowed }); if($bad.Count -gt 0){exit 1}"
    run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command], env)


def digest(root):
    values = {}
    for path in root.rglob("*"):
        rel = path.relative_to(root)
        if (path.is_file() and not any(part.startswith(".") for part in rel.parts)
                and not any(part.startswith("source-backup-") for part in rel.parts[:-1])
                and path.suffix in (".tf", ".ps1")):
            values[rel.as_posix()] = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    return values


def normalization_only(before, after, path=""):
    if before == after:
        return True
    empty_paths = {
        "/metadata/0/annotations", "/metadata/0/labels",
        "/spec/0/external_ips", "/spec/0/load_balancer_source_ranges",
        "/spec/0/template/0/spec/0/node_selector",
        "/spec/0/template/0/spec/0/container/0/args",
        "/spec/0/template/0/spec/0/container/0/command",
        "/spec/0/template/0/metadata/0/annotations",
        "/spec/0/volume_claim_template/0/spec/0/resources/0/limits",
        "/spec/0/volume_claim_template/0/metadata/0/annotations",
        "/spec/0/volume_claim_template/0/metadata/0/labels",
    }
    if path in empty_paths and before in (None, [], {}) and after in (None, [], {}):
        return True
    if isinstance(before, dict) and isinstance(after, dict):
        return all(normalization_only(before.get(key), after.get(key), path + "/" + key) for key in before.keys() | after.keys())
    if isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        return all(normalization_only(a, b, path + "/" + str(i)) for i, (a, b) in enumerate(zip(before, after)))
    return False


def verify_cluster(config, checkout):
    root = private_path(config["cluster_root"], checkout)
    require(root.parts[-2:] == ("local", "cluster"), "Expected fixed local/cluster root")
    owner = json.loads((root / ".generated/owner.json").read_text(encoding="utf-8-sig"))
    require(owner["name"] == "oficina-local-fase3" and owner["status"] == "ready", "Existing phase3 ownership is required")
    require(Path(owner["root"]).resolve() == root, "Ownership root mismatch")
    endpoint = run(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"] ).strip()
    require(not os.environ.get("DOCKER_HOST") and not os.environ.get("DOCKER_CONTEXT"), "Unset Docker overrides for local CD")
    require(endpoint.startswith(("npipe://", "unix:///")), "Docker must be local")
    require(run(["docker", "info", "--format", "{{.ID}}"] ).strip() == owner["engine_id"], "Docker engine ownership mismatch")
    ids = run(["docker", "ps", "-aq", "--no-trunc", "--filter", "label=io.x-k8s.kind.cluster=oficina-local-fase3"]).split()
    require(len(ids) == 2 and set(ids) == set(owner["node_ids"]), "Owned cluster nodes mismatch; CD never adopts clusters")
    kubeconfig = private_path(config["kubeconfig"], checkout)
    require(kubeconfig == root / ".generated/kubeconfig", "Kubeconfig must belong to owned cluster root")
    args = ["kubectl", "--kubeconfig", str(kubeconfig), "--context", "kind-oficina-local-fase3"]
    view = json.loads(run(args + ["config", "view", "--minify", "-o", "json"]))
    server = urlparse(view["clusters"][0]["cluster"]["server"])
    require(server.scheme == "https" and server.hostname == "127.0.0.1", "Only loopback Kubernetes API is permitted")
    require(run(args + ["get", "--raw=/readyz"]).strip() == "ok", "Owned cluster must already be ready")
    return root, kubeconfig


def deploy(config, checkout, name, allowed, variables, apply):
    item = config["roots"][name]
    root = private_path(item["root"], checkout)
    expected = {"cluster": ("local", "cluster"), "addons": ("local", "addons"), "database": ("local", "postgres")}[name]
    require(root.parts[-2:] == expected, "Only fixed local Terraform roots are permitted")
    source = checkout.joinpath(*expected)
    previous, incoming = digest(root), digest(source)
    require(previous.keys() == incoming.keys(), "Source additions/removals require manual review; no generic cleanup is permitted")
    changed = [name for name in incoming if previous[name] != incoming[name]]
    require(name != "cluster" or not any(value.endswith(".ps1") for value in changed), "Cluster lifecycle changes require manual migration")
    require(not any((root / value).is_symlink() or (source / value).is_symlink() for value in incoming), "Source links refused")
    state = private_path(item["state"], checkout)
    require(state.is_file(), "Existing private state is required; bootstrap/migration is manual")
    require_private_acl(state)
    require_private_acl(state.parent)
    saved = json.loads(state.read_text(encoding="utf-8-sig"))
    require(saved.get("resources") and saved.get("lineage"), "Empty/unowned state refused")
    managed = {r["type"] + "." + r["name"] for r in saved["resources"] if r.get("mode") == "managed"}
    require(managed == allowed, "Unexpected/missing managed resources in state")
    if name == "cluster":
        resources = [r for r in saved["resources"] if r["type"] == "terraform_data"]
        data = resources[0]["instances"][0]["attributes"]["input"]["value"]
        require(data["name"] == "oficina-local-fase3" and Path(data["root"]).resolve() == root, "Cluster state ownership mismatch")
    env = dict(os.environ)
    # Inherited TF flags/variables could redirect backend/provider or override safe inputs.
    env = {key: value for key, value in env.items() if not key.startswith(("TF_VAR_", "TF_CLI_ARGS"))}
    env["TF_WORKSPACE"] = "default"
    data_dir = private_path(item["data_dir"], checkout)
    require_private_acl(data_dir)
    backend_metadata = data_dir / "terraform.tfstate"
    require(backend_metadata.is_file(), "TF_DATA_DIR must contain the manually initialized local backend")
    backend = json.loads(backend_metadata.read_text(encoding="utf-8-sig"))["backend"]
    require(backend["type"] == "local", "Only an existing local backend is permitted")
    backend_state = Path(backend["config"]["path"])
    backend_state = backend_state if backend_state.is_absolute() else root / backend_state
    require(backend_state.resolve() == state, "Backend metadata must already point to configured state; CD never migrates/reconfigures it")
    env["TF_DATA_DIR"] = str(data_dir)
    for key, value in variables.items():
        env["TF_VAR_" + key] = str(value).lower() if isinstance(value, bool) else str(value)
    base = ["terraform", "-chdir=" + str(root)]
    # Plan/state may contain sensitive values: keep in pre-protected private directory.
    fd, plan_name = tempfile.mkstemp(suffix=".tfplan", dir=state.parent)
    os.close(fd)
    backup = Path(tempfile.mkdtemp(prefix=".source-backup-", dir=state.parent)) if changed else None
    apply_started = False
    try:
        # Whitelist only existing TF/PS sources. Never copy state, generated files,
        # credentials, tfvars, backend settings or arbitrary directory trees.
        for value in changed:
            destination = backup / value
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / value, destination)
        for value in changed:
            shutil.copyfile(source / value, root / value)
        # Never reconfigure a backend here: even equivalent relative/absolute paths
        # can trigger backend state migration behavior. Operator initializes it once.
        run(base + ["init", "-input=false"], env)
        run(base + ["validate", "-no-color"], env)
        run(base + ["plan", "-input=false", "-no-color", "-out=" + plan_name], env)
        plan = json.loads(run(base + ["show", "-json", plan_name], env))
        for change in plan.get("resource_changes", []):
            require(change["address"] in allowed or change.get("mode") == "data", "Unexpected plan resource")
            require(change["change"]["actions"] in (["no-op"], ["update"], ["read"]), "CD refuses creation, deletion and replacement; bootstrap manually")
            if name == "database" and change.get("mode") == "managed":
                after = change["change"]["after"]
                require(after["metadata"][0]["namespace"] == "oficina-db-test-fase3", "Database namespace must remain isolated")
                if change["address"] == "kubernetes_stateful_set_v1.postgres":
                    image = after["spec"][0]["template"][0]["spec"][0]["container"][0]["image"]
                    require(image == "postgres:16" or image.startswith(("postgres:16.", "postgres:16@")), "PostgreSQL major upgrade requires manual planning")
        for drift in plan.get("resource_drift", []):
            require(name == "database" and drift["address"] in allowed and normalization_only(drift["change"]["before"], drift["change"]["after"]), "Drift requires manual review")
        if apply:
            apply_started = True
            run(base + ["apply", "-input=false", "-no-color", plan_name], env)
        if name == "database" and apply:
            output = private_path(config["outputs_file"], checkout, exists=False)
            require(output.parent == state.parent, "Outputs must share protected state directory")
            output.write_text(run(base + ["output", "-json"], env), encoding="utf-8")
        print(name + (": applied reviewed local plan" if apply else ": safe read-only plan"))
    finally:
        # Failed validation/plan and read-only runs restore exact prior sources.
        # After apply starts preserve new sources even on failure: state may be partial.
        if not apply_started:
            for value in changed:
                if (backup / value).exists():
                    shutil.copyfile(backup / value, root / value)
        Path(plan_name).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    checkout = Path(__file__).resolve().parents[1]
    kind = "database" if checkout.name == "oficina-infra-database" else "platform"
    config_path = os.environ.get("OFICINA_LOCAL_" + kind.upper() + "_CONFIG", "")
    require(config_path, "Explicit machine-local configuration is required")
    config_path = private_path(config_path, checkout)
    require_private_acl(config_path)
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    require(config.get("schema_version") == 1, "Configuration schema_version must be 1")
    cluster_root, kubeconfig = verify_cluster(config, checkout)
    if kind == "platform":
        require(Path(config["roots"]["cluster"]["root"]).resolve() == cluster_root, "Cluster root mismatch")
        deploy(config, checkout, "cluster", {"terraform_data.cluster"}, {"cluster_name": "oficina-local-fase3", "http_port": 8091, "https_port": 8444}, args.apply)
        deploy(config, checkout, "addons", {"helm_release.traefik", "helm_release.metrics_server"}, {"context": "kind-oficina-local-fase3", "kubeconfig_path": kubeconfig}, args.apply)
    else:
        deploy(config, checkout, "database", {"kubernetes_service_v1.postgres", "kubernetes_stateful_set_v1.postgres"}, {"context": "kind-oficina-local-fase3", "kubeconfig_path": kubeconfig, "namespace": "oficina-db-test-fase3", "external_secrets": True}, args.apply)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # Fail closed without echoing private configuration/state.
        print("Local CD refused or command failed; inspect private runner configuration/state. No raw secrets were logged.", file=sys.stderr)
        sys.exit(1)
