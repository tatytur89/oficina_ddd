"""Check local observability through public read APIs and one harmless GET.

No database writes, authentication tokens, mail, or secrets are used. The generated
trace/correlation identifiers are safe to retain as evidence. Alert definitions are
checked here; firing/resolution requires a separate controlled failure exercise.
"""
from __future__ import annotations

import argparse
import base64
import ipaddress
import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


MAX_RESPONSE_BYTES = 8 * 1024 * 1024
DEFAULT_BUSINESS_METRICS = (
    "oficina_os_criadas_total", "oficina_os_criadas_dia",
    "oficina_os_tempo_status_os_seconds", "oficina_os_tempo_status_os_amostras",
    "oficina_os_tempo_status_janela_dias",
    "oficina_os_tempo_status_seconds_sum", "oficina_os_tempo_status_seconds_count",
    "oficina_os_status_mais_antiga_seconds", "oficina_integracao_requisicoes_total",
    "oficina_os_processamento_erros_total",
)
DASHBOARD_METRICS = (
    "oficina_os_criadas_dia", "oficina_os_tempo_status_os_seconds",
    "oficina_os_tempo_status_os_amostras", "oficina_os_tempo_status_janela_dias",
    "oficina_integracao_requisicoes_total",
)


class CheckFailure(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, newurl):
        return None


def local_url(value):
    parsed = urllib.parse.urlsplit(value)
    try:
        local = parsed.hostname == "localhost" or ipaddress.ip_address(parsed.hostname or "").is_loopback
    except ValueError:
        local = False
    if (parsed.scheme != "http" or not local or parsed.username or parsed.password
            or parsed.query or parsed.fragment):
        raise argparse.ArgumentTypeError("Use an HTTP loopback URL without credentials, query, or fragment")
    return value.rstrip("/")


def read_json(base, path, parameters=None, headers=None):
    url = base + path
    if parameters:
        url += "?" + urllib.parse.urlencode(parameters)
    request = urllib.request.Request(url, headers={"Accept": "application/json", **(headers or {})})
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=5) as response:
            body = response.read(MAX_RESPONSE_BYTES + 1)
            if len(body) > MAX_RESPONSE_BYTES:
                raise CheckFailure("response exceeded the read limit")
            return json.loads(body)
    except urllib.error.HTTPError as failure:
        raise CheckFailure("HTTP " + str(failure.code)) from None
    except (urllib.error.URLError, TimeoutError, UnicodeError, ValueError, OSError):
        raise CheckFailure("endpoint unavailable or invalid JSON") from None


def retry(label, check, timeout):
    deadline = time.monotonic() + timeout
    while True:
        try:
            detail = check()
            print("PASS: " + label, flush=True)
            return detail
        except CheckFailure:
            if time.monotonic() >= deadline:
                raise CheckFailure(label + " did not satisfy its checks before timeout") from None
            time.sleep(2)


def require(condition, description):
    if not condition:
        raise CheckFailure(description)


def nodes(value):
    yield value
    if isinstance(value, dict):
        for child in value.values():
            yield from nodes(child)
    elif isinstance(value, list):
        for child in value:
            yield from nodes(child)


def matches_trace(value, trace_id):
    if not isinstance(value, str):
        return False
    if value.lower() == trace_id:
        return True
    try:
        return base64.b64decode(value, validate=True).hex() == trace_id
    except (ValueError, TypeError):
        return False


def check_trace(base, trace_id, service):
    trace = read_json(base, "/api/traces/" + trace_id)
    identified = any(
        matches_trace(value, trace_id)
        for node in nodes(trace) if isinstance(node, dict)
        for key, value in node.items() if key.replace("_", "").lower() == "traceid"
    )
    require(identified, "requested trace ID absent")
    require(any(node == service for node in nodes(trace) if isinstance(node, str)), "API service absent from trace")
    return {"trace_id": trace_id, "service": service}


def check_log(base, trace_id, correlation_id, service, started_ns):
    query = '{service_name=' + json.dumps(service) + '} |= ' + json.dumps(correlation_id)
    payload = read_json(base, "/loki/api/v1/query_range", {
        "query": query, "start": str(started_ns - 60_000_000_000), "end": str(time.time_ns()),
        "limit": "200", "direction": "backward",
    })
    require(payload.get("status") == "success", "Loki query failed")
    for stream in payload.get("data", {}).get("result", []):
        for entry in stream.get("values", []):
            if len(entry) < 2:
                continue
            line = entry[1]
            try:
                parsed = json.loads(line)
                if isinstance(parsed, str):
                    parsed = json.loads(parsed)
            except (ValueError, TypeError):
                continue
            if not isinstance(parsed, dict):
                continue
            serialized = json.dumps(parsed)
            if trace_id in serialized.lower() and correlation_id in serialized:
                return {"trace_id": trace_id, "correlation_id": correlation_id, "structured": True}
    raise CheckFailure("no structured log matched both correlation and trace")


def prom_values(base, query):
    payload = read_json(base, "/api/v1/query", {"query": query})
    require(payload.get("status") == "success", "Prometheus query failed")
    data = payload.get("data", {})
    if data.get("resultType") == "scalar":
        values = [float(data["result"][1])]
    else:
        values = [float(item["value"][1]) for item in data.get("result", [])]
    require(values and all(math.isfinite(value) for value in values), "metric absent or not finite")
    return values


def check_metrics(base, job, business_metrics):
    labels = '{job=' + json.dumps(job) + '}'
    checks = {
        "target_up": ("min(up" + labels + ")", True),
        "request_count": ("sum(http_server_requests_seconds_count" + labels + ")", True),
        "latency_seconds": ("sum(http_server_requests_seconds_sum" + labels + ") / "
                            "sum(http_server_requests_seconds_count" + labels + ")", True),
        "process_cpu": ("process_cpu_usage" + labels, False),
        "jvm_memory": ("sum(jvm_memory_used_bytes" + labels + ")", True),
    }
    results = {}
    for name, (query, positive) in checks.items():
        values = prom_values(base, query)
        require(all(value > 0 if positive else value >= 0 for value in values), name + " is invalid")
        results[name] = True
    for metric in business_metrics:
        values = prom_values(base, metric + labels)
        require(all(value >= 0 for value in values), "business metric is negative")
        results[metric] = True
    return results


def check_alerts(base, expected):
    payload = read_json(base, "/api/v1/rules", {"type": "alert"})
    require(payload.get("status") == "success", "rules API failed")
    rules = {
        rule.get("name"): rule for group in payload.get("data", {}).get("groups", [])
        for rule in group.get("rules", [])
    }
    require(all(name in rules for name in expected), "required alert definitions absent")
    for name in expected:
        require(rules[name].get("health") == "ok", "alert evaluation is unhealthy")
        require(not rules[name].get("lastError"), "alert evaluation error")
    return {name: rules[name].get("state") for name in expected}


def check_dashboard(base, uid, business_metrics):
    health = read_json(base, "/api/health")
    require(health.get("database") == "ok", "Grafana health failed")
    payload = read_json(base, "/api/dashboards/uid/" + urllib.parse.quote(uid, safe=""))
    dashboard = payload.get("dashboard", {})
    require(dashboard.get("uid") == uid, "dashboard UID mismatch")
    require(dashboard.get("panels"), "dashboard has no panels")
    expressions = " ".join(
        str(node["expr"]) for node in nodes(dashboard) if isinstance(node, dict) and "expr" in node
    )
    for metric in DASHBOARD_METRICS:
        require(metric in expressions, "dashboard does not query a required business metric")
    return {"uid": uid, "business_queries_present": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gateway", type=local_url, default="http://127.0.0.1:18091")
    parser.add_argument("--prometheus", type=local_url, default="http://127.0.0.1:19090")
    parser.add_argument("--grafana", type=local_url, default="http://127.0.0.1:18092")
    parser.add_argument("--tempo", type=local_url, default="http://127.0.0.1:13200")
    parser.add_argument("--loki", type=local_url, default="http://127.0.0.1:13100")
    parser.add_argument("--service", default="oficina-api")
    parser.add_argument("--prometheus-job", default="oficina-api")
    parser.add_argument("--dashboard-uid", default="oficina-operacao-local")
    parser.add_argument("--business-metric", action="append", default=[])
    parser.add_argument("--timeout", type=int, default=90)
    args = parser.parse_args()
    if not 1 <= args.timeout <= 300:
        parser.error("timeout must be between 1 and 300 seconds")
    business_metrics = args.business_metric or list(DEFAULT_BUSINESS_METRICS)
    trace_id = uuid.uuid4().hex
    parent_span = uuid.uuid4().hex[:16]
    correlation_id = str(uuid.uuid4())
    started_ns = time.time_ns()
    try:
        info = read_json(args.gateway, "/api/v1/info", headers={
            "traceparent": "00-" + trace_id + "-" + parent_span + "-01",
            "X-Correlation-ID": correlation_id,
        })
        require(info.get("status") == "success", "API probe failed")
        print("PASS: safe API probe", flush=True)
        evidence = {"trace_id": trace_id, "correlation_id": correlation_id}
        evidence["trace"] = retry("Tempo trace from API probe", lambda: check_trace(args.tempo, trace_id, args.service), args.timeout)
        evidence["log"] = retry("Loki structured log with matching trace/correlation", lambda: check_log(
            args.loki, trace_id, correlation_id, args.service, started_ns), args.timeout)
        evidence["metrics"] = retry("Prometheus API/process/business metrics", lambda: check_metrics(
            args.prometheus, args.prometheus_job, business_metrics), args.timeout)
        evidence["dashboard"] = retry("Grafana provisioned dashboard", lambda: check_dashboard(
            args.grafana, args.dashboard_uid, business_metrics), args.timeout)
        evidence["alerts"] = retry("Prometheus alert definitions evaluate successfully", lambda: check_alerts(
            args.prometheus, ["OficinaApiIndisponivel", "OficinaFalhaProcessamentoOS"]), args.timeout)
        print(json.dumps(evidence, indent=2))
        print("NOTE: process metrics do not validate Kubernetes CPU/memory; alert firing requires a controlled failure exercise.")
        return 0
    except CheckFailure as failure:
        print("FAIL: " + str(failure))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
