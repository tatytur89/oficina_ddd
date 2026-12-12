package br.com.fiap.auth.observability;

import br.com.fiap.auth.adapters.http.HttpResult;
import io.opentelemetry.sdk.OpenTelemetrySdk;
import io.opentelemetry.sdk.trace.SdkTracerProvider;
import java.io.PrintWriter;
import java.io.StringWriter;
import java.sql.SQLException;
import java.util.Map;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class AuthTelemetryTest {
    private static OpenTelemetrySdk sdk() {
        return OpenTelemetrySdk.builder().setTracerProvider(SdkTracerProvider.builder().build()).build();
    }

    @Test void propagatesValidTraceAndKeepsLabelsAndLogsDataMinimal() {
        StringWriter output = new StringWriter();
        try (AuthTelemetry telemetry = new AuthTelemetry(sdk(), new PrintWriter(output))) {
            String parent = "00-1234567890abcdef1234567890abcdef-1234567890abcdef-01";
            telemetry.request("GET", "/private/12345678909?jwt=never-log", parent, "bad\ncorrelation", () ->
                    new HttpResult(404, Map.of(), "secret-response-body"));
            String log = output.toString();
            assertTrue(log.contains("1234567890abcdef1234567890abcdef"));
            assertTrue(log.contains("\"http.route\":\"outros\""));
            assertFalse(log.contains("12345678909"));
            assertFalse(log.contains("never-log"));
            assertFalse(log.contains("secret-response-body"));
            assertFalse(log.contains("correlation\\n"));
            assertTrue(telemetry.prometheus().contains("auth_http_requests_total{route=\"outros\",method=\"GET\",outcome=\"recusa\"} 1"));
        }
    }

    @Test void countsDatabaseFailureWithoutLoggingSensitiveException() {
        StringWriter output = new StringWriter();
        try (AuthTelemetry telemetry = new AuthTelemetry(sdk(), new PrintWriter(output))) {
            var lookup = telemetry.observeLookup(cpf -> { throw new SQLException("password=secret cpf=" + cpf); });
            assertThrows(SQLException.class, () -> lookup.findByCpf("12345678909"));
            assertTrue(telemetry.prometheus().contains("auth_db_lookup_errors_total 1"));
            assertTrue(telemetry.prometheus().contains("auth_db_lookup_duration_seconds_count 1"));
            assertEquals("", output.toString());
        }
    }
}
