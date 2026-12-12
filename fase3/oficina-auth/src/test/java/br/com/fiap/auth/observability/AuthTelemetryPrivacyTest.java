package br.com.fiap.auth.observability;

import br.com.fiap.auth.adapters.http.HttpResult;
import br.com.fiap.auth.application.AuthenticationService;
import io.opentelemetry.context.Context;
import io.opentelemetry.sdk.OpenTelemetrySdk;
import io.opentelemetry.sdk.trace.SdkTracerProvider;
import io.opentelemetry.sdk.trace.SpanProcessor;
import io.opentelemetry.sdk.trace.ReadWriteSpan;
import io.opentelemetry.sdk.trace.ReadableSpan;
import io.opentelemetry.sdk.trace.data.SpanData;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.PrintWriter;
import java.io.StringWriter;
import java.net.ServerSocket;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.sql.SQLException;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.*;

class AuthTelemetryPrivacyTest {
    private static final String TRACE = "1234567890abcdef1234567890abcdef";
    private static final ObjectMapper JSON = new ObjectMapper();
    private static class Capture implements SpanProcessor {
        final List<SpanData> spans = new ArrayList<>();
        public void onStart(Context parent, ReadWriteSpan span) { }
        public boolean isStartRequired() { return false; }
        public void onEnd(ReadableSpan span) { spans.add(span.toSpanData()); }
        public boolean isEndRequired() { return true; }
    }
    private OpenTelemetrySdk sdk(Capture capture) {
        return OpenTelemetrySdk.builder().setTracerProvider(SdkTracerProvider.builder().addSpanProcessor(capture).build()).build();
    }

    @Test void unsampledParentRetainsW3cTraceIdWithoutExportingSpans() throws Exception {
        var capture = new Capture(); var logs = new StringWriter();
        try (var telemetry = new AuthTelemetry(sdk(capture), new PrintWriter(logs))) {
            telemetry.request("POST", "/api/v1/auth/clientes/token", "00-" + TRACE + "-1234567890abcdef-00", null,
                    () -> new HttpResult(401, Map.of(), "private body"));
            assertEquals(TRACE, JSON.readTree(logs.toString()).get("trace_id").asText());
            assertTrue(capture.spans.isEmpty(), "Remote unsampled decision must be respected");
        }
    }

    @Test void invalidUntrustedTraceParentsCannotChooseTraceIdentity() throws Exception {
        for (String parent : List.of("00-" + TRACE + "-0000000000000000-01",
                "00-" + "0".repeat(32) + "-1234567890abcdef-01", "00-" + TRACE + "-1234567890abcdef-ff",
                "00-" + TRACE + "-1234567890abcdef-01\nforged", "private-cpf-12345678909")) {
            var logs = new StringWriter();
            try (var telemetry = new AuthTelemetry(sdk(new Capture()), new PrintWriter(logs))) {
                telemetry.request("GET", "/.well-known/jwks.json", parent, null, () -> new HttpResult(200, Map.of(), "{}"));
                String actual = JSON.readTree(logs.toString()).get("trace_id").asText();
                assertTrue(actual.matches("[0-9a-f]{32}"));
                assertNotEquals(TRACE, actual);
                assertNotEquals("0".repeat(32), actual);
                assertFalse(logs.toString().contains("12345678909"));
            }
        }
    }

    @Test void sqlFailureAndCorrelationInjectionDoNotLeakIntoJsonLogsSpansOrMetrics() throws Exception {
        var capture = new Capture(); var logs = new StringWriter();
        String secret = "password=private-secret cpf=52998224725 bearer=private-token";
        try (var telemetry = new AuthTelemetry(sdk(capture), new PrintWriter(logs))) {
            var service = new AuthenticationService(telemetry.observeLookup(cpf -> { throw new SQLException(secret); }), id -> Map.of());
            HttpResult result = telemetry.request("POST", "/api/v1/auth/clientes/token", "00-" + TRACE + "-1234567890abcdef-01",
                    "bad\n{\"cpf\":\"52998224725\"}", () -> {
                        service.authenticate("52998224725");
                        return new HttpResult(200, Map.of(), "{}");
                    });
            assertEquals(503, result.status());
            var record = JSON.readTree(logs.toString());
            assertTrue(record.get("correlation_id").asText().matches("[0-9a-f-]{36}"));
            assertEquals(TRACE, record.get("trace_id").asText());
            assertEquals("falha_tecnica", record.get("outcome").asText());
            assertEquals(1, logs.toString().lines().count());
            String evidence = logs + telemetry.prometheus() + capture.spans.toString() + result.body();
            for (String privateValue : List.of("private-secret", "52998224725", "private-token", "SQLException")) assertFalse(evidence.contains(privateValue), privateValue);
            assertTrue(telemetry.prometheus().contains("auth_db_lookup_errors_total 1"));
            assertEquals(2, capture.spans.size());
            assertTrue(capture.spans.stream().allMatch(span -> span.getEvents().isEmpty()));
            assertTrue(capture.spans.stream().allMatch(span -> span.getTraceId().equals(TRACE)));
        }
    }

    @Test void routeMethodOutcomeLabelsStayBoundedAndRejectionIsNotTechnicalFailure() {
        var logs = new StringWriter();
        try (var telemetry = new AuthTelemetry(sdk(new Capture()), new PrintWriter(logs))) {
            telemetry.request("POST", "/api/v1/auth/clientes/token", null, null, () -> new HttpResult(401, Map.of(), "{}"));
            telemetry.request("POST", "/api/v1/auth/clientes/token", null, null, () -> new HttpResult(503, Map.of(), "{}"));
            for (int i = 0; i < 25; i++) telemetry.request("METHOD_" + i, "/cpf/52998224725/" + i, null, null, () -> new HttpResult(404, Map.of(), "{}"));
            String metrics = telemetry.prometheus();
            assertTrue(metrics.contains("auth_http_requests_total{route=\"token\",method=\"POST\",outcome=\"recusa\"} 1"));
            assertTrue(metrics.contains("auth_http_requests_total{route=\"token\",method=\"POST\",outcome=\"falha_tecnica\"} 1"));
            assertTrue(metrics.contains("auth_http_requests_total{route=\"outros\",method=\"OUTROS\",outcome=\"recusa\"} 25"));
            assertEquals(27, metrics.lines().filter(line -> line.startsWith("auth_http_requests_total{")).count());
            assertFalse(metrics.contains("52998224725")); assertFalse(logs.toString().contains("METHOD_"));
        }
    }

    @Test void metricsListenerServesOnlyGetMetricsAndNeverAuthentication() throws Exception {
        int port;
        try (var socket = new ServerSocket(0)) { port = socket.getLocalPort(); }
        try (var telemetry = new AuthTelemetry(sdk(new Capture()), new PrintWriter(new StringWriter()))) {
            telemetry.startMetrics("127.0.0.1", port);
            assertThrows(IllegalArgumentException.class, () -> telemetry.startMetrics("127.0.0.1", port));
            var client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();
            for (String path : List.of("/metrics", "/api/v1/auth/clientes/token", "/.well-known/jwks.json", "/metrics/other")) {
                var response = client.send(HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path)).timeout(Duration.ofSeconds(2)).GET().build(), HttpResponse.BodyHandlers.ofString());
                assertEquals(path.equals("/metrics") ? 200 : 404, response.statusCode());
                assertEquals("no-store", response.headers().firstValue("Cache-Control").orElseThrow());
                if (!path.equals("/metrics")) assertEquals("", response.body());
            }
            var response = client.send(HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + "/metrics")).timeout(Duration.ofSeconds(2)).POST(HttpRequest.BodyPublishers.noBody()).build(), HttpResponse.BodyHandlers.ofString());
            assertEquals(404, response.statusCode()); assertEquals("", response.body());
        }
    }
}
