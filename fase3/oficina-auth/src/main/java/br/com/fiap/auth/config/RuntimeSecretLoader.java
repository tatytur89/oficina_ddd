package br.com.fiap.auth.config;

import br.com.fiap.auth.adapters.http.AuthHttpHandler;
import com.fasterxml.jackson.core.JsonFactory;
import com.fasterxml.jackson.core.StreamReadFeature;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.HashMap;
import java.util.Map;
import java.util.Set;
import java.util.function.Supplier;
import java.net.URI;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import software.amazon.awssdk.core.client.config.ClientOverrideConfiguration;
import software.amazon.awssdk.http.urlconnection.UrlConnectionHttpClient;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.secretsmanager.SecretsManagerClient;

/** Per-execution-environment cache, bounded loads, no stale secret fallback after expiry. */
public final class RuntimeSecretLoader {
    private static final Set<String> REQUIRED = Set.of("AUTH_PRIVATE_KEY_PEM", "AUTH_PUBLIC_KEY_PEM", "AUTH_KID",
            "AUTH_ISSUER", "JDBC_DATABASE_URL", "DB_USERNAME", "DB_PASSWORD");
    private static final ObjectMapper JSON = new ObjectMapper(JsonFactory.builder()
            .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION).build())
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS);
    private final Supplier<String> fetch;
    private final Clock clock;
    private final String issuer;
    private AuthHttpHandler cached;
    private Instant expires = Instant.MIN;
    private Instant retryAt = Instant.MIN;

    public RuntimeSecretLoader(Supplier<String> fetch, Clock clock, String issuer) {
        if (!Set.of("urn:oficina:auth:homologacao", "urn:oficina:auth:producao").contains(issuer)) {
            throw unavailable();
        }
        this.fetch = fetch;
        this.clock = clock;
        this.issuer = issuer;
    }

    public static RuntimeSecretLoader fromEnvironment(Map<String, String> env) {
        String arn = env.getOrDefault("AUTH_SECRET_ARN", "");
        String region = env.getOrDefault("AWS_REGION", "");
        if (!arn.matches("arn:aws:secretsmanager:[a-z0-9-]+:[0-9]{12}:secret:[A-Za-z0-9/_+=.@-]+")
                || !region.matches("[a-z]{2}-[a-z]+-[0-9]") || !arn.startsWith("arn:aws:secretsmanager:" + region + ":")) {
            throw unavailable();
        }
        var client = SecretsManagerClient.builder().region(Region.of(region))
                .httpClientBuilder(UrlConnectionHttpClient.builder().connectionTimeout(Duration.ofSeconds(2)).socketTimeout(Duration.ofSeconds(3)))
                .overrideConfiguration(ClientOverrideConfiguration.builder().apiCallTimeout(Duration.ofSeconds(5))
                        .apiCallAttemptTimeout(Duration.ofSeconds(3)).build()).build();
        return new RuntimeSecretLoader(() -> client.getSecretValue(request -> request.secretId(arn).versionStage("AWSCURRENT")).secretString(),
                Clock.systemUTC(), env.getOrDefault("AUTH_EXPECTED_ISSUER", ""));
    }

    public synchronized AuthHttpHandler handler() {
        Instant now = clock.instant();
        if (cached != null && now.isBefore(expires)) return cached;
        if (now.isBefore(retryAt)) throw unavailable();
        retryAt = now.plusSeconds(10);
        try {
            String value = fetch.get();
            if (value == null || value.length() > 65536 || value.getBytes(java.nio.charset.StandardCharsets.UTF_8).length > 65536) throw unavailable();
            var document = JSON.readTree(value);
            if (document == null || !document.isObject() || document.size() < REQUIRED.size() || document.size() > REQUIRED.size() + 1) throw unavailable();
            Map<String, String> secret = new HashMap<>();
            var fields = document.fields();
            while (fields.hasNext()) {
                var entry = fields.next();
                if ((!REQUIRED.contains(entry.getKey()) && !"AUTH_ADDITIONAL_JWKS_JSON".equals(entry.getKey()))
                        || !entry.getValue().isTextual() || entry.getValue().textValue().isBlank()) throw unavailable();
                secret.put(entry.getKey(), entry.getValue().textValue());
            }
            if (!secret.keySet().containsAll(REQUIRED) || !issuer.equals(secret.get("AUTH_ISSUER"))) throw unavailable();
            String jdbc = secret.get("JDBC_DATABASE_URL");
            validateJdbc(jdbc);
            var components = AuthConfiguration.fromRuntimeSecret(secret, clock);
            AuthHttpHandler next = new AuthHttpHandler(components.service(), components.tokenIssuer());
            cached = next;
            expires = now.plusSeconds(300);
            return next;
        } catch (Exception failure) {
            throw unavailable();
        }
    }

    private static IllegalStateException unavailable() {
        return new IllegalStateException("Configuracao de autenticacao indisponivel.");
    }

    private static void validateJdbc(String jdbc) {
        if (!jdbc.startsWith("jdbc:postgresql://")) throw unavailable();
        URI uri = URI.create(jdbc.substring(5));
        if (uri.getHost() == null || uri.getUserInfo() != null || uri.getFragment() != null || uri.getRawQuery() == null) throw unavailable();
        Map<String, String> parameters = new HashMap<>();
        for (String pair : uri.getRawQuery().split("&", -1)) {
            String[] parts = pair.split("=", 2);
            if (parts.length != 2) throw unavailable();
            String key = URLDecoder.decode(parts[0], StandardCharsets.UTF_8).toLowerCase(java.util.Locale.ROOT);
            String value = URLDecoder.decode(parts[1], StandardCharsets.UTF_8);
            // No custom SSL factory or hostname verifier may bypass verify-full.
            if (!parts[0].equals(key) || !Set.of("sslmode", "sslrootcert").contains(key)
                    || parameters.putIfAbsent(key, value) != null) throw unavailable();
        }
        if (!"verify-full".equals(parameters.get("sslmode"))) throw unavailable();
        String root = parameters.get("sslrootcert");
        if (root == null || root.isBlank() || !root.startsWith("/")) throw unavailable();
    }
}
