package br.com.fiap.auth.adapters.lambda;

import br.com.fiap.auth.adapters.http.AuthHttpHandler;
import br.com.fiap.auth.adapters.http.HttpResult;
import br.com.fiap.auth.config.AuthConfiguration;
import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.Map;

/** AWS Lambda Java 21 POJO handler: br.com.fiap.auth.adapters.lambda.LambdaHandler::handleRequest. */
public final class LambdaHandler {
    private volatile AuthHttpHandler handler;
    private volatile br.com.fiap.auth.config.RuntimeSecretLoader runtimeSecret;

    public LambdaHandler() {}
    public LambdaHandler(AuthHttpHandler handler) { this.handler = handler; }

    public Map<String, Object> handleRequest(Map<String, Object> event) {
        HttpResult result;
        try {
            if (event == null || !"2.0".equals(event.get("version"))) return proxy(AuthHttpHandler.invalidRequest());
            Object context = event.get("requestContext");
            Object http = context instanceof Map<?, ?> map ? map.get("http") : null;
            Object method = http instanceof Map<?, ?> map ? map.get("method") : null;
            Object path = event.get("rawPath");
            if (!(method instanceof String) || !(path instanceof String)) return proxy(AuthHttpHandler.invalidRequest());
            String contentType = null;
            if (event.get("headers") instanceof Map<?, ?> headers) {
                for (var header : headers.entrySet()) {
                    if (header.getKey() instanceof String name && name.equalsIgnoreCase("content-type")
                            && header.getValue() instanceof String value) contentType = value;
                }
            }
            Object body = event.get("body");
            if (body != null && !(body instanceof String)) return proxy(AuthHttpHandler.invalidRequest());
            String encoded = body == null ? "" : (String) body;
            if (encoded.length() > AuthHttpHandler.MAX_BODY_BYTES * 2) return proxy(AuthHttpHandler.invalidRequest());
            Object flag = event.get("isBase64Encoded");
            if (flag != null && !(flag instanceof Boolean)) return proxy(AuthHttpHandler.invalidRequest());
            byte[] bytes;
            try {
                bytes = Boolean.TRUE.equals(flag) ? Base64.getDecoder().decode(encoded) : encoded.getBytes(StandardCharsets.UTF_8);
            } catch (IllegalArgumentException invalidBase64) {
                return proxy(AuthHttpHandler.invalidRequest());
            }
            result = configuredHandler().handle((String) method, (String) path, contentType, bytes);
        } catch (RuntimeException failure) {
            result = AuthHttpHandler.unavailable();
        }
        return proxy(result);
    }

    private AuthHttpHandler configuredHandler() {
        if (System.getenv("AUTH_SECRET_ARN") != null) {
            var secret = runtimeSecret;
            if (secret == null) synchronized (this) {
                secret = runtimeSecret;
                if (secret == null) runtimeSecret = secret = br.com.fiap.auth.config.RuntimeSecretLoader.fromEnvironment(System.getenv());
            }
            return secret.handler();
        }
        AuthHttpHandler current = handler;
        if (current == null) {
            synchronized (this) {
                current = handler;
                if (current == null) {
                    var config = AuthConfiguration.fromEnvironment();
                    current = new AuthHttpHandler(config.service(), config.tokenIssuer());
                    handler = current;
                }
            }
        }
        return current;
    }

    private static Map<String, Object> proxy(HttpResult result) {
        return Map.of("statusCode", result.status(), "headers", result.headers(), "body", result.body(), "isBase64Encoded", false);
    }
}
