package br.com.fiap.auth.adapters.http;

import br.com.fiap.auth.AuthTestFixture;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

import java.nio.charset.StandardCharsets;
import java.sql.SQLException;

import static org.junit.jupiter.api.Assertions.*;

class AuthHttpHandlerTest {
    private static final String TOKEN_PATH = "/api/v1/auth/clientes/token";
    private final ObjectMapper json = new ObjectMapper();
    private AuthTestFixture fixture;
    private AuthHttpHandler handler;

    @BeforeEach
    void fixture() {
        fixture = new AuthTestFixture();
        handler = fixture.handler();
    }

    @Test
    void validCpfReturnsTheTokenContractAndNoStoreHeaders() throws Exception {
        HttpResult response = handler.handle("POST", TOKEN_PATH, "application/json",
                bytes("{\"cpf\":\"529.982.247-25\"}"));

        assertEquals(200, response.status());
        assertTrue(response.headers().get("Content-Type").contains("application/json"));
        assertEquals("no-store", response.headers().get("Cache-Control"));
        assertEquals("no-cache", response.headers().get("Pragma"));
        JsonNode body = json.readTree(response.body());
        assertEquals("Bearer", body.get("token_type").asText());
        assertEquals(900, body.get("expires_in").asInt());
        assertEquals("42", body.get("cliente_id").asText());
        assertFalse(body.get("access_token").asText().isBlank());
        assertEquals(1, fixture.lookups.get());
        assertFalse(response.body().contains("52998224725"));
    }

    @ParameterizedTest
    @ValueSource(strings = {
            "", "null", "[]", "{}", "{", "{\"cpf\":null}", "{\"cpf\":52998224725}",
            "{\"cpf\":true}", "{\"cpf\":[\"52998224725\"]}",
            "{\"cpf\":\"52998224725\",\"admin\":true}",
            "{\"cpf\":\"52998224725\",\"cpf\":\"12345678909\"}",
            "{\"cpf\":\"52998224725\"} {}", "{\"cpf\":\"52998224725\"} true"
    })
    void rejectsMalformedOrAmbiguousJsonBeforeConsultingDatabase(String body) throws Exception {
        HttpResult response = handler.handle("POST", TOKEN_PATH, "application/json", bytes(body));

        assertEquals(400, response.status());
        assertEquals("REQUISICAO_INVALIDA", json.readTree(response.body()).get("code").asText());
        assertEquals(0, fixture.lookups.get());
        assertFalse(response.body().contains("access_token"));
        assertFalse(response.body().contains("52998224725"));
    }

    @Test
    void databaseFailureReturnsSanitized503WithoutToken() throws Exception {
        AuthHttpHandler unavailable = fixture.handler(cpf -> {
            throw new SQLException("SELECT private_value; password=fixture-secret");
        });
        HttpResult response = unavailable.handle("POST", TOKEN_PATH, "application/json",
                bytes("{\"cpf\":\"52998224725\"}"));

        assertEquals(503, response.status());
        assertEquals("SERVICO_INDISPONIVEL", json.readTree(response.body()).get("code").asText());
        assertFalse(response.body().contains("fixture-secret"));
        assertFalse(response.body().contains("SELECT"));
        assertFalse(response.body().contains("SQLException"));
        assertFalse(response.body().contains("access_token"));
    }

    @Test
    void enforces4096ByteLimitWithoutRejectingTheExactBoundary() {
        String valid = "{\"cpf\":\"52998224725\"}";
        String boundary = valid + " ".repeat(4096 - bytes(valid).length);
        assertEquals(200, handler.handle("POST", TOKEN_PATH, "application/json", bytes(boundary)).status());
        assertEquals(400, handler.handle("POST", TOKEN_PATH, "application/json", bytes(boundary + " ")).status());
        assertEquals(1, fixture.lookups.get());
    }

    @Test
    void rejectsUnsupportedContentTypeBeforeConsultingDatabase() {
        HttpResult response = handler.handle("POST", TOKEN_PATH, "text/plain",
                bytes("{\"cpf\":\"52998224725\"}"));
        assertEquals(400, response.status());
        assertEquals(0, fixture.lookups.get());
    }

    @Test
    void rejectsCpfValueLongerThan32CharactersBeforeTrimmingAndDatabaseLookup() throws Exception {
        String paddedCpf = "52998224725" + " ".repeat(22);
        HttpResult response = handler.handle("POST", TOKEN_PATH, "application/json",
                bytes("{\"cpf\":\"" + paddedCpf + "\"}"));
        assertEquals(400, response.status());
        assertEquals("REQUISICAO_INVALIDA", json.readTree(response.body()).get("code").asText());
        assertEquals(0, fixture.lookups.get());
    }

    @Test
    void jwksPublishesPublicParametersWithoutDatabaseDependency() throws Exception {
        HttpResult response = handler.handle("GET", "/.well-known/jwks.json", null, new byte[0]);

        assertEquals(200, response.status());
        assertTrue(response.headers().get("Cache-Control").contains("max-age=300"));
        JsonNode key = json.readTree(response.body()).get("keys").get(0);
        assertEquals("RSA", key.get("kty").asText());
        assertEquals("RS256", key.get("alg").asText());
        assertFalse(key.has("d"));
        assertFalse(key.has("p"));
        assertFalse(key.has("q"));
        assertEquals(0, fixture.lookups.get());
    }

    private static byte[] bytes(String value) {
        return value.getBytes(StandardCharsets.UTF_8);
    }
}
