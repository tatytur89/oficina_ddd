package br.com.fiap.auth.config;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.security.KeyPairGenerator;
import java.time.Clock;
import java.time.Instant;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.Base64;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class RuntimeSecretLoaderTest {
    private static final class MutableClock extends Clock {
        private Instant now = Instant.parse("2026-01-01T00:00:00Z");
        public ZoneId getZone() { return ZoneOffset.UTC; }
        public Clock withZone(ZoneId zone) { return this; }
        public Instant instant() { return now; }
    }

    private static Map<String, String> secret() throws Exception {
        var generator = KeyPairGenerator.getInstance("RSA"); generator.initialize(2048);
        var keys = generator.generateKeyPair();
        Map<String, String> result = new HashMap<>();
        result.put("AUTH_PUBLIC_KEY_PEM", "-----BEGIN PUBLIC KEY-----\n" + Base64.getEncoder().encodeToString(keys.getPublic().getEncoded()) + "\n-----END PUBLIC KEY-----");
        result.put("AUTH_PRIVATE_KEY_PEM", "-----BEGIN PRIVATE KEY-----\n" + Base64.getEncoder().encodeToString(keys.getPrivate().getEncoded()) + "\n-----END PRIVATE KEY-----");
        result.put("AUTH_KID", "cloud-test"); result.put("AUTH_ISSUER", "urn:oficina:auth:homologacao");
        result.put("JDBC_DATABASE_URL", "jdbc:postgresql://db.private:5432/oficina_db?sslmode=verify-full&sslrootcert=/opt/rds/global-bundle.pem");
        result.put("DB_USERNAME", "reader"); result.put("DB_PASSWORD", "test-not-a-real-credential");
        return result;
    }

    @Test void loadsMemoryOnlyAndCachesForAtMostFiveMinutes() throws Exception {
        String value = new ObjectMapper().writeValueAsString(secret());
        var calls = new AtomicInteger(); var clock = new MutableClock();
        var loader = new RuntimeSecretLoader(() -> { calls.incrementAndGet(); return value; }, clock, "urn:oficina:auth:homologacao");
        var first = loader.handler();
        assertEquals(200, first.handle("GET", "/.well-known/jwks.json", null, null).status());
        clock.now = clock.now.plusSeconds(299);
        assertSame(first, loader.handler()); assertEquals(1, calls.get());
        clock.now = clock.now.plusSeconds(1);
        assertNotSame(first, loader.handler()); assertEquals(2, calls.get());
    }

    @Test void failedRefreshDoesNotServeExpiredKeysAndRetriesAreBounded() throws Exception {
        String value = new ObjectMapper().writeValueAsString(secret());
        var calls = new AtomicInteger(); var clock = new MutableClock();
        var loader = new RuntimeSecretLoader(() -> { if (calls.incrementAndGet() > 1) throw new RuntimeException("secret-password-never-print"); return value; }, clock, "urn:oficina:auth:homologacao");
        loader.handler(); clock.now = clock.now.plusSeconds(300);
        var failure = assertThrows(IllegalStateException.class, loader::handler);
        assertFalse(failure.toString().contains("secret-password")); assertNull(failure.getCause());
        assertThrows(IllegalStateException.class, loader::handler); assertEquals(2, calls.get());
        clock.now = clock.now.plusSeconds(10);
        assertThrows(IllegalStateException.class, loader::handler); assertEquals(3, calls.get());
    }

    @Test void rejectsWrongIssuerUnknownFieldsOversizedSecretsAndInsecureJdbc() throws Exception {
        var mapper = new ObjectMapper();
        for (String change : new String[]{"issuer", "field", "jdbc", "systemca"}) {
            var values = secret();
            if (change.equals("issuer")) values.put("AUTH_ISSUER", "urn:oficina:auth:producao");
            if (change.equals("field")) values.put("UNEXPECTED", "not-allowed");
            if (change.equals("jdbc")) values.put("JDBC_DATABASE_URL", "jdbc:postgresql://db/oficina_db?sslmode=disable");
            if (change.equals("systemca")) values.put("JDBC_DATABASE_URL", "jdbc:postgresql://db/oficina_db?sslmode=verify-full&sslrootcert=system");
            String json = mapper.writeValueAsString(values);
            assertThrows(IllegalStateException.class, () -> new RuntimeSecretLoader(() -> json,
                    Clock.systemUTC(), "urn:oficina:auth:homologacao").handler());
        }
        assertThrows(IllegalStateException.class, () -> new RuntimeSecretLoader(() -> "x".repeat(65537),
                Clock.systemUTC(), "urn:oficina:auth:homologacao").handler());
        assertThrows(IllegalStateException.class, () -> RuntimeSecretLoader.fromEnvironment(Map.of("AUTH_SECRET_ARN", "bad-secret-arn")));
    }

    @Test void rejectsDuplicateDecodedTlsParametersAndCustomVerificationBypasses() throws Exception {
        var mapper = new ObjectMapper();
        for (String suffix : new String[]{"&sslmode=disable", "&ssl%6dode=disable", "&SSLMODE=disable",
                "&sslfactory=org.postgresql.ssl.NonValidatingFactory", "&sslhostnameverifier=custom"}) {
            var values = secret(); values.put("JDBC_DATABASE_URL", values.get("JDBC_DATABASE_URL") + suffix);
            String json = mapper.writeValueAsString(values);
            assertThrows(IllegalStateException.class, () -> new RuntimeSecretLoader(() -> json,
                    Clock.systemUTC(), "urn:oficina:auth:homologacao").handler());
        }
        for (String query : new String[]{"SSLMODE=verify-full&SSLROOTCERT=/opt/rds/global-bundle.pem",
                "ssl%6dode=verify-full&sslrootcert=/opt/rds/global-bundle.pem",
                "sslmode=verify-full&SSLROOTCERT=/opt/rds/global-bundle.pem",
                "sslmode=verify-full&sslroot%63ert=/opt/rds/global-bundle.pem"}) {
            var values = secret(); values.put("JDBC_DATABASE_URL", "jdbc:postgresql://db/oficina_db?" + query);
            String json = mapper.writeValueAsString(values);
            assertThrows(IllegalStateException.class, () -> new RuntimeSecretLoader(() -> json,
                    Clock.systemUTC(), "urn:oficina:auth:homologacao").handler());
        }
    }
}
