package br.com.fiap.auth.adapters.lambda;

import br.com.fiap.auth.AuthTestFixture;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.HashMap;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;

class LambdaHandlerTest {
    private final ObjectMapper json = new ObjectMapper();

    private Map<String, Object> event(String body, boolean encoded) {
        return Map.of(
                "version", "2.0",
                "rawPath", "/api/v1/auth/clientes/token",
                "requestContext", Map.of("http", Map.of("method", "POST", "path", "/api/v1/auth/clientes/token")),
                "headers", Map.of("content-type", "application/json"),
                "body", body,
                "isBase64Encoded", encoded);
    }

    @ParameterizedTest
    @ValueSource(booleans = {false, true})
    void gatewayV2AcceptsPlainOrBase64BodyAndMapsHttpResult(boolean encoded) throws Exception {
        AuthTestFixture fixture = new AuthTestFixture();
        LambdaHandler handler = new LambdaHandler(fixture.handler());
        String body = "{\"cpf\":\"52998224725\"}";
        String wireBody = encoded
                ? Base64.getEncoder().encodeToString(body.getBytes(StandardCharsets.UTF_8)) : body;

        Map<String, Object> response = handler.handleRequest(event(wireBody, encoded));

        assertEquals(200, ((Number) response.get("statusCode")).intValue());
        assertInstanceOf(String.class, response.get("body"));
        Map<?, ?> headers = assertInstanceOf(Map.class, response.get("headers"));
        assertEquals("no-store", headers.get("Cache-Control"));
        assertEquals("no-cache", headers.get("Pragma"));
        assertTrue(headers.get("Content-Type").toString().contains("application/json"));
        JsonNode result = json.readTree((String) response.get("body"));
        assertEquals("42", result.get("cliente_id").asText());
        assertEquals("Bearer", result.get("token_type").asText());
        assertFalse(result.get("access_token").asText().isBlank());
        assertEquals(1, fixture.lookups.get());
    }

    @Test
    void invalidJsonRemains400AcrossTheLambdaAdapter() throws Exception {
        AuthTestFixture fixture = new AuthTestFixture();
        Map<String, Object> response = new LambdaHandler(fixture.handler())
                .handleRequest(event("{\"cpf\":\"52998224725\",\"admin\":true}", false));

        assertEquals(400, ((Number) response.get("statusCode")).intValue());
        JsonNode result = json.readTree((String) response.get("body"));
        assertEquals("REQUISICAO_INVALIDA", result.get("code").asText());
        assertFalse(result.has("access_token"));
        assertEquals(0, fixture.lookups.get());
    }

    @Test
    void malformedBase64IsRejectedWithoutConsultingTheDatabase() {
        AuthTestFixture fixture = new AuthTestFixture();
        Map<String, Object> response = new LambdaHandler(fixture.handler())
                .handleRequest(event("not!valid!base64", true));

        assertEquals(400, ((Number) response.get("statusCode")).intValue());
        assertEquals(0, fixture.lookups.get());
        assertFalse(((String) response.get("body")).contains("not!valid!base64"));
    }

    @Test
    void rejectsUnsupportedGatewayVersionOrMissingHttpContext() {
        AuthTestFixture fixture = new AuthTestFixture();
        LambdaHandler handler = new LambdaHandler(fixture.handler());
        Map<String, Object> wrongVersion = new HashMap<>(event("{\"cpf\":\"52998224725\"}", false));
        wrongVersion.put("version", "1.0");
        assertEquals(400, ((Number) handler.handleRequest(wrongVersion).get("statusCode")).intValue());
        Map<String, Object> missingContext = new HashMap<>(event("{\"cpf\":\"52998224725\"}", false));
        missingContext.remove("requestContext");
        assertEquals(400, ((Number) handler.handleRequest(missingContext).get("statusCode")).intValue());
        assertEquals(0, fixture.lookups.get());
    }
}
