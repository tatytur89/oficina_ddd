"""Validate gateway routing/security invariants without Docker, credentials, or a running API."""

from pathlib import Path
import sys

import yaml


def ensure(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def validate(root: Path) -> None:
    compose = yaml.safe_load((root / "docker-compose.yaml").read_text(encoding="utf-8"))
    static = yaml.safe_load((root / "traefik.yaml").read_text(encoding="utf-8"))
    dynamic = yaml.safe_load((root / "dynamic.yaml").read_text(encoding="utf-8"))
    service = compose["services"]["gateway"]
    ensure(service["image"] == "traefik:v3.7.16@sha256:1336e85aaed293bd63d005086e0dd013b04078b26aaeb1c18b26a2f928af7e65", "Gateway image must remain pinned.")
    ensure(service["ports"] == ["127.0.0.1:${GATEWAY_PORT:-18091}:8080"], "Publish only the loopback entrypoint.")
    ensure(service["read_only"] is True and service["user"] == "65532:65532", "Gateway filesystem/user must stay restricted.")
    ensure(service["volumes"] == ["./traefik.yaml:/etc/traefik/traefik.yaml:ro", "./dynamic.yaml:/etc/traefik/dynamic.yaml:ro"], "Only read-only provider configuration may be mounted.")
    network = compose["networks"]["application"]
    ensure(network["external"] is True and network["name"].startswith("${DATABASE_NETWORK:?"), "Require an explicit external application network.")
    ensure(static["providers"] == {"file": {"filename": "/etc/traefik/dynamic.yaml", "watch": True}}, "Only the file provider is allowed; no Docker socket discovery.")
    ensure(static["api"] == {"dashboard": False, "insecure": False}, "Dashboard and insecure API must stay disabled.")
    ensure(set(static["entryPoints"]) == {"web"} and static["entryPoints"]["web"]["address"] == ":8080", "Only the local HTTP entrypoint is configured.")
    ensure(static["entryPoints"]["web"]["forwardedHeaders"]["insecure"] is False, "Do not trust arbitrary forwarded headers.")
    ensure("accessLog" not in static and static["log"]["format"] == "json", "Use JSON operational logs without enabling request access logs.")
    http = dynamic["http"]
    routers = http["routers"]
    ensure(set(routers) == {"cpf-token", "public-jwks", "application"}, "Unexpected public router; review exposure explicitly.")
    token = routers["cpf-token"]
    ensure(token["rule"] == 'Path(`/api/v1/auth/clientes/token`) && Method(`POST`)', "Token route must match exact path and POST.")
    ensure(token["middlewares"] == ["cpf-rate-key", "cpf-rate-limit"], "Overwrite the grouping header BEFORE applying rate limit.")
    ensure(routers["public-jwks"]["rule"] == 'Path(`/.well-known/jwks.json`) && Method(`GET`)', "JWKS route must match exact path and GET.")
    ensure(not routers["public-jwks"].get("middlewares"), "JWKS must remain outside the CPF limiter.")
    ensure(token["service"] == routers["public-jwks"]["service"] == "authentication", "Auth routes must use only the Function backend.")
    app = routers["application"]
    ensure(app["service"] == "application", "Application routes must use only the API backend.")
    ensure(app["priority"] < token["priority"] and app["priority"] < routers["public-jwks"]["priority"], "Exact auth routes must have higher priority than application prefixes.")
    rule = app["rule"]
    ensure("!Path(`/api/v1/auth/clientes/token`)" in rule, "Application fallback must not accept other methods for token route.")
    ensure("/actuator" not in rule and "PathPrefix(`/`)" not in rule, "Healthchecks/catch-all routing must not be published.")
    for router in routers.values():
        ensure(router["entryPoints"] == ["web"] and "tls" not in router, "This laboratory exposes HTTP loopback only.")
    middlewares = http["middlewares"]
    ensure(middlewares["cpf-rate-key"]["headers"]["customRequestHeaders"] == {"X-Oficina-Rate-Key": "cpf-login"}, "Grouping key must be a constant overwritten by the gateway.")
    ensure(middlewares["cpf-rate-limit"]["rateLimit"] == {"average": 10, "period": "1s", "burst": 20, "sourceCriterion": {"requestHeaderName": "X-Oficina-Rate-Key"}}, "Use the documented shared token bucket; never requestHost or spoofable per-IP grouping.")
    ensure(http["services"]["authentication"]["loadBalancer"]["servers"] == [{"url": "http://auth:8080"}], "Auth backend must use the explicit network alias.")
    ensure(http["services"]["application"]["loadBalancer"]["servers"] == [{"url": "http://api:8080"}], "API backend must use the explicit network alias.")


if __name__ == "__main__":
    try:
        validate(Path(__file__).resolve().parent)
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as error:
        print(f"Gateway static validation failed: {error}", file=sys.stderr)
        raise SystemExit(1)
    print("Gateway static configuration is valid. Runtime routing and cloud are separate checks.")
