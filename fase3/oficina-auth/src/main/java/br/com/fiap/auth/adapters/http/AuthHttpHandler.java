package br.com.fiap.auth.adapters.http;

import br.com.fiap.auth.application.AuthenticationFailure;
import br.com.fiap.auth.application.AuthenticationService;
import br.com.fiap.auth.security.RsaTokenIssuer;
import com.fasterxml.jackson.core.JsonFactory;
import com.fasterxml.jackson.core.StreamReadFeature;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.charset.StandardCharsets;
import java.util.Map;

public final class AuthHttpHandler {
    public static final int MAX_BODY_BYTES = 4096;
    private static final String TOKEN_PATH = "/api/v1/auth/clientes/token";
    private static final String JWKS_PATH = "/.well-known/jwks.json";
    private static final ObjectMapper JSON = new ObjectMapper(JsonFactory.builder()
            .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION).build())
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS);
    private final AuthenticationService service;
    private final RsaTokenIssuer issuer;

    public AuthHttpHandler(AuthenticationService service, RsaTokenIssuer issuer) {
        this.service = service;
        this.issuer = issuer;
    }

    public HttpResult handle(String method, String path, String contentType, byte[] body) {
        if (method == null || path == null) return invalidRequest();
        if (!TOKEN_PATH.equals(path) && !JWKS_PATH.equals(path)) {
            return error(404, "NAO_ENCONTRADO", "Recurso nao encontrado.");
        }
        if ((JWKS_PATH.equals(path) && !"GET".equals(method))
                || (TOKEN_PATH.equals(path) && !"POST".equals(method))) {
            return error(405, "METODO_NAO_PERMITIDO", "Metodo nao permitido.");
        }
        try {
            if (JWKS_PATH.equals(path)) return json(200, issuer.jwks(), true);
            if (body == null || body.length == 0 || body.length > MAX_BODY_BYTES
                    || contentType == null || !"application/json".equalsIgnoreCase(contentType.split(";", 2)[0].trim())) {
                return invalidRequest();
            }
            JsonNode input;
            try {
                input = JSON.readTree(body);
            } catch (Exception invalidJson) {
                return invalidRequest();
            }
            if (input == null || !input.isObject() || input.size() != 1
                    || !input.has("cpf") || !input.get("cpf").isTextual()
                    || input.get("cpf").textValue().length() > 32) return invalidRequest();
            return json(200, service.authenticate(input.get("cpf").textValue()), false);
        } catch (AuthenticationFailure failure) {
            return error(failure.status(), failure.code(), failure.getMessage());
        } catch (RuntimeException failure) {
            return unavailable();
        }
    }

    public static HttpResult invalidRequest() {
        return error(400, "REQUISICAO_INVALIDA", "Requisicao invalida.");
    }

    public static HttpResult unavailable() {
        return error(503, "SERVICO_INDISPONIVEL", "Servico temporariamente indisponivel.");
    }

    private static HttpResult error(int status, String code, String message) {
        return json(status, Map.of("code", code, "message", message), false);
    }

    private static HttpResult json(int status, Map<String, Object> data, boolean publicKeys) {
        try {
            Map<String, String> headers = publicKeys
                    ? Map.of("Content-Type", "application/json; charset=utf-8", "Cache-Control", "public, max-age=300")
                    : Map.of("Content-Type", "application/json; charset=utf-8", "Cache-Control", "no-store", "Pragma", "no-cache");
            return new HttpResult(status, headers, JSON.writeValueAsString(data));
        } catch (Exception failure) {
            return new HttpResult(503, Map.of("Content-Type", "application/json", "Cache-Control", "no-store"),
                    "{\"code\":\"SERVICO_INDISPONIVEL\",\"message\":\"Servico temporariamente indisponivel.\"}");
        }
    }
}
