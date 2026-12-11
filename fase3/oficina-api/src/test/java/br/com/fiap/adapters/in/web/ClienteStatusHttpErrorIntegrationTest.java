package br.com.fiap.adapters.in.web;

import com.jayway.jsonpath.JsonPath;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.test.context.SpringBootTest;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;

import static org.junit.jupiter.api.Assertions.*;

/** Uses a real HTTP connection so servlet error dispatch participates in the regression. */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
        "app.notifications.email.enabled=false",
        "spring.datasource.url=jdbc:h2:mem:cliente-status-http-error;DB_CLOSE_DELAY=-1;MODE=PostgreSQL",
        "spring.datasource.driver-class-name=org.h2.Driver",
        "spring.datasource.username=sa", "spring.datasource.password=",
        "spring.jpa.hibernate.ddl-auto=create-drop",
        "api.security.token.secret=segredo-exclusivo-do-teste-http-real-status-cliente",
        "app.admin.default-user=admin-status-http",
        "app.admin.default-password=senha-status-http-integracao"
})
class ClienteStatusHttpErrorIntegrationTest {
    @Value("${local.server.port}")
    private int port;

    @ParameterizedTest
    @ValueSource(strings = {"1", "not-a-number"})
    void requisicaoInvalidaRetorna400JsonSemExporValorOuStackEmHttpReal(String id) throws Exception {
        try (HttpClient client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(10)).build()) {
            HttpRequest login = HttpRequest.newBuilder(uri("/api/v1/auth/login"))
                    .timeout(Duration.ofSeconds(15))
                    .header("Content-Type", "application/json")
                    .POST(HttpRequest.BodyPublishers.ofString("""
                            {"usuario":"admin-status-http","senha":"senha-status-http-integracao"}
                            """))
                    .build();
            HttpResponse<String> authenticated = client.send(login, HttpResponse.BodyHandlers.ofString());
            assertEquals(200, authenticated.statusCode(), "The seeded administrator must authenticate");
            String token = JsonPath.read(authenticated.body(), "$.dados.token");
            assertNotNull(token);
            assertFalse(token.isBlank());

            // No client fixture: invalid JSON must be rejected before looking up client 1.
            HttpRequest invalidStatus = HttpRequest.newBuilder(uri("/api/v1/clientes/" + id + "/status"))
                    .timeout(Duration.ofSeconds(15))
                    .header("Content-Type", "application/json")
                    .header("Authorization", "Bearer " + token)
                    .method("PATCH", HttpRequest.BodyPublishers.ofString(id.equals("1") ? "{\"status\":\"OUTRO\"}" : "{\"status\":\"INATIVO\"}"))
                    .build();
            HttpResponse<String> response = client.send(invalidStatus, HttpResponse.BodyHandlers.ofString());

            assertEquals(400, response.statusCode(), "Deserialization errors must not become a forbidden error dispatch");
            assertTrue(response.headers().firstValue("Content-Type").orElse("").contains("application/json"));
            assertEquals("error", JsonPath.read(response.body(), "$.status"));
            String message = JsonPath.read(response.body(), "$.message");
            assertNotNull(message);
            assertFalse(message.isBlank());
            for (String sensitiveDetail : new String[] {
                    "OUTRO", "not-a-number", "MethodArgumentTypeMismatchException", "HttpMessageNotReadableException", "InvalidFormatException",
                    "stackTrace", "br.com.fiap", "com.fasterxml", "tools.jackson"
            }) {
                assertFalse(response.body().contains(sensitiveDetail),
                        "The HTTP error body must not echo input values or exception details");
            }
        }
    }

    private URI uri(String path) {
        return URI.create("http://127.0.0.1:" + port + path);
    }
}
