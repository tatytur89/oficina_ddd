"""Check local observability configuration without services, credentials or cloud access."""

import json
from pathlib import Path
import re
import sys

import yaml


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def validate(root: Path) -> None:
    def load(name):
        return yaml.safe_load((root / name).read_text(encoding="utf-8"))

    compose = load("docker-compose.yaml")
    services = compose["services"]
    expected = {"storage-init", "prometheus", "grafana", "tempo", "loki", "otel-collector"}
    require(set(services) == expected, "Review any extra service explicitly.")
    for name, service in services.items():
        require(re.fullmatch(r"[^\s]+:[^\s@]+@sha256:[0-9a-f]{64}", service["image"]) is not None, "Every image must include a version and verified digest.")
        require(":latest@" not in service["image"], "Do not use mutable latest tags.")
        require(not service.get("privileged") and service.get("network_mode") != "host", "Host/privileged access is not permitted.")
        require(all(port.startswith("127.0.0.1:") for port in service.get("ports", [])), "All published ports must bind only to loopback.")
        require("docker.sock" not in json.dumps(service), "Docker socket access is prohibited.")
        if name != "storage-init":
            require(service.get("user") not in (None, "0", "0:0"), "Only storage initialization may use root.")
    require(services["storage-init"]["network_mode"] == "none", "Storage initialization must have no network.")
    network = compose["networks"]["application"]
    require(network["external"] is True and network["name"].startswith("${DATABASE_NETWORK:?"), "An explicit external application network is required.")
    require(compose["volumes"]["api_logs"]["external"] is True, "API logs are an explicit external volume.")
    require("api_logs:/var/log/oficina:ro" in services["otel-collector"]["volumes"], "The collector may only read API logs.")
    require(all(not any(str(mount).startswith("api_logs:") for mount in service.get("volumes", [])) for name, service in services.items() if name != "otel-collector"), "No observability service may write or mount the API log volume elsewhere.")
    grafana = services["grafana"]["environment"]
    require(grafana["GF_AUTH_ANONYMOUS_ENABLED"] == "true" and grafana["GF_AUTH_ANONYMOUS_ORG_ROLE"] == "Viewer", "Anonymous local access must remain Viewer only.")
    require(grafana["GF_SECURITY_ADMIN_PASSWORD"].startswith("${GRAFANA_ADMIN_PASSWORD:?"), "An explicit private admin credential is required.")

    prometheus = load("prometheus/prometheus.yaml")
    scrape = next(job for job in prometheus["scrape_configs"] if job["job_name"] == "oficina-api")
    require(scrape["metrics_path"] == "/actuator/prometheus" and scrape["static_configs"][0]["targets"] == ["api:9090"], "Scrape only the API internal management endpoint.")
    require(prometheus["global"]["scrape_interval"] == "5s" and prometheus["global"]["evaluation_interval"] == "5s", "Keep the documented local evaluation intervals.")
    alerts = load("prometheus/alerts.yaml")
    rules = {rule["alert"]: rule for group in alerts["groups"] for rule in group["rules"]}
    require(set(rules) >= {"OficinaApiIndisponivel", "OficinaFalhaProcessamentoOS", "OficinaFalhaIntegracao", "OficinaOSDemorada", "BusinessMetricsQueryUnavailable"}, "Required availability, SQL-query, OS and integration alert rules are missing.")
    require(rules["OficinaApiIndisponivel"]["for"] == "30s", "Local availability alert uses a demonstrable 30-second threshold.")
    require("oficina_os_processamento_erros_total" in rules["OficinaFalhaProcessamentoOS"]["expr"], "OS alert must use the technical-processing counter.")
    require("86400" in rules["OficinaOSDemorada"]["expr"] and rules["OficinaOSDemorada"]["for"] == "30s", "Review the documented OS age threshold explicitly.")
    require("oficina_observabilidade_consulta_sucesso" in rules["BusinessMetricsQueryUnavailable"]["expr"] and rules["BusinessMetricsQueryUnavailable"]["for"] == "30s", "Expose stale SQL aggregates with a dedicated query-availability alert.")

    collector = load("otel-collector.yaml")
    require(collector["receivers"]["filelog"]["include"] == ["/var/log/oficina/api.json"], "Read only the declared API JSON log.")
    require(collector["receivers"]["filelog"]["storage"] == "file_storage", "Persist file-reading offsets.")
    pipelines = collector["service"]["pipelines"]
    require(pipelines["traces"]["receivers"] == ["otlp"] and pipelines["traces"]["exporters"] == ["otlp/tempo"], "Traces must flow from OTLP to Tempo.")
    require(pipelines["logs"]["receivers"] == ["filelog"] and pipelines["logs"]["exporters"] == ["otlphttp/loki"], "Logs must flow from the scoped file receiver to Loki.")
    require(collector["exporters"]["otlphttp/loki"]["endpoint"] == "http://loki:3100/otlp", "Use Loki's native OTLP endpoint.")
    require(collector["exporters"]["otlp/tempo"]["endpoint"] == "tempo:4317", "Use the internal Tempo receiver.")
    require("docker" not in json.dumps(collector).lower(), "No broad Docker log receiver is allowed.")

    dashboard = json.loads((root / "grafana/dashboards/oficina-operacao-local.json").read_text(encoding="utf-8"))
    require(dashboard["uid"] == "oficina-operacao-local", "Preserve the dashboard UID used by smoke checks.")
    expressions = [target.get("expr", "") for panel in dashboard["panels"] for target in panel.get("targets", [])]
    require('max(oficina_os_criadas_dia{job="oficina-api"})' in expressions, "Daily global SQL volume must not be summed across replicas.")
    for expression in (
        'max by (status) (oficina_os_tempo_status_os_seconds{job="oficina-api"})',
        'max by (status) (oficina_os_tempo_status_os_amostras{job="oficina-api"})',
        'max(oficina_os_tempo_status_janela_dias{job="oficina-api"})',
    ):
        require(expression in expressions, "OS duration, samples and window must preserve global SQL aggregates across replicas.")
    require(not any("oficina_os_tempo_status_seconds_sum" in expression or "oficina_os_tempo_status_seconds_count" in expression for expression in expressions), "The legacy interval timer is not an average per OS.")
    for metric in ("http_server_requests_seconds", "process_cpu_usage", "jvm_memory_used_bytes", "process_uptime_seconds", "oficina_os_tempo_status_os_seconds", "oficina_os_tempo_status_os_amostras", "oficina_os_tempo_status_janela_dias", "oficina_integracao_requisicoes_total", "oficina_os_processamento_erros_total", "oficina_os_status_mais_antiga_seconds", "oficina_observabilidade_consulta_sucesso"):
        require(any(metric in expression for expression in expressions), "Missing dashboard indicator: " + metric)
    identifiers = [panel["id"] for panel in dashboard["panels"]]
    require(len(identifiers) == 18, "The local dashboard must include its 18 declared panels.")
    require(len(identifiers) == len(set(identifiers)), "Panel IDs must be unique.")
    datasources = load("grafana/provisioning/datasources/local.yaml")
    require({source["uid"] for source in datasources["datasources"]} == {"prometheus", "loki", "tempo"}, "Provision the three fixed local datasource UIDs.")


if __name__ == "__main__":
    try:
        validate(Path(__file__).resolve().parent)
    except (OSError, ValueError, KeyError, TypeError, StopIteration, yaml.YAMLError) as error:
        print(f"Observability configuration failed: {error}", file=sys.stderr)
        raise SystemExit(1)
    print("Observability configuration is valid. Runtime ingestion, alert delivery and cloud are separate checks.")
