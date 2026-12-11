package br.com.fiap.adapters.out.security;

import com.auth0.jwt.JWT;
import com.auth0.jwt.algorithms.Algorithm;
import com.auth0.jwt.interfaces.DecodedJWT;
import com.fasterxml.jackson.core.JsonFactory;
import com.fasterxml.jackson.core.StreamReadFeature;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.ByteArrayOutputStream;
import java.math.BigInteger;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.ByteBuffer;
import java.security.KeyFactory;
import java.security.interfaces.RSAPublicKey;
import java.security.spec.RSAPublicKeySpec;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.Base64;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionStage;
import java.util.concurrent.Flow;
import java.util.concurrent.TimeUnit;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import org.springframework.beans.factory.ObjectProvider;
import br.com.fiap.adapters.out.observability.BusinessMetrics;

/** Validates only the configured client issuer; administrative JWTs stay separate. */
@Component
public final class ClientJwtValidator {
    private static final int MAX_TOKEN_LENGTH = 8192;
    private static final int MAX_JWKS_BYTES = 65_536;
    private static final Duration CACHE_TTL = Duration.ofSeconds(300);
    private static final Duration REFRESH_COOLDOWN = Duration.ofSeconds(60);
    private static final Duration REQUEST_TIMEOUT = Duration.ofSeconds(2);
    private static final Set<String> ISSUERS = Set.of("urn:oficina:auth:local",
            "urn:oficina:auth:homologacao", "urn:oficina:auth:producao");
    private static final Set<String> LOCAL_HTTP_HOSTS = Set.of("localhost", "127.0.0.1",
            "auth", "oficina-auth", "oficina-fase3-auth-auth-1");
    private static final Set<String> HEADER_FIELDS = Set.of("alg", "typ", "kid");
    private static final Set<String> PUBLIC_FIELDS = Set.of("kty", "kid", "use", "alg", "n", "e");
    private static final ObjectMapper JSON = new ObjectMapper(JsonFactory.builder()
            .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION).build())
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS);

    private final boolean enabled;
    private final String issuer;
    private final URI jwksUri;
    private final Clock clock;
    private final HttpClient httpClient;
    private final Object refreshLock = new Object();
    private volatile KeyCache cache = new KeyCache(Map.of(), Instant.MIN);
    private Instant lastRefreshAttempt;
    private ObjectProvider<BusinessMetrics> metrics;

    private record KeyCache(Map<String, RSAPublicKey> keys, Instant validUntil) { }
    private record ParsedToken(DecodedJWT jwt, String kid, long clienteId) { }

    public ClientJwtValidator(
            @Value("${app.security.client.enabled:false}") boolean enabled,
            @Value("${app.security.client.issuer:urn:oficina:auth:local}") String issuer,
            @Value("${app.security.client.jwks-uri:}") String jwksUri) {
        this(enabled, issuer, configuredUri(jwksUri), Clock.systemUTC(),
                HttpClient.newBuilder().connectTimeout(REQUEST_TIMEOUT)
                        .followRedirects(HttpClient.Redirect.NEVER).build());
    }

    @Autowired
    public ClientJwtValidator(
            @Value("${app.security.client.enabled:false}") boolean enabled,
            @Value("${app.security.client.issuer:urn:oficina:auth:local}") String issuer,
            @Value("${app.security.client.jwks-uri:}") String jwksUri,
            ObjectProvider<BusinessMetrics> metrics) {
        this(enabled, issuer, jwksUri);
        this.metrics = metrics;
    }

    public ClientJwtValidator(boolean enabled, String issuer, URI jwksUri, Clock clock, HttpClient httpClient) {
        if (issuer == null || !ISSUERS.contains(issuer) || clock == null || httpClient == null
                || httpClient.followRedirects() != HttpClient.Redirect.NEVER
                || (enabled && jwksUri == null)) {
            throw invalidConfiguration();
        }
        if (jwksUri != null) {
            validateConfiguredUri(jwksUri, issuer);
        }
        this.enabled = enabled;
        this.issuer = issuer;
        this.jwksUri = jwksUri;
        this.clock = clock;
        this.httpClient = httpClient;
    }

    public ClientTokenPrincipal validate(String token) {
        if (!enabled) {
            throw invalidToken();
        }
        ParsedToken parsed = parseAndValidateClaims(token);
        RSAPublicKey key = trustedKey(parsed.kid());
        try {
            Algorithm.RSA256(key, null).verify(parsed.jwt());
            return new ClientTokenPrincipal(parsed.clienteId());
        } catch (RuntimeException failure) {
            throw invalidToken();
        }
    }

    private ParsedToken parseAndValidateClaims(String token) {
        try {
            if (token == null || token.isEmpty() || token.length() > MAX_TOKEN_LENGTH) {
                throw invalidToken();
            }
            String[] parts = token.split("\\.", -1);
            if (parts.length != 3 || !encoded(parts[0]) || !encoded(parts[1]) || !encoded(parts[2])) {
                throw invalidToken();
            }
            JsonNode header = JSON.readTree(Base64.getUrlDecoder().decode(parts[0]));
            JsonNode claims = JSON.readTree(Base64.getUrlDecoder().decode(parts[1]));
            if (header == null || !header.isObject() || !fieldNames(header).equals(HEADER_FIELDS)
                    || !"RS256".equals(text(header, "alg")) || !"JWT".equals(text(header, "typ"))
                    || claims == null || !claims.isObject()) {
                // Unknown header fields include jku/x5u/jwk/x5c/crit: never follow token-provided references.
                throw invalidToken();
            }
            String kid = text(header, "kid");
            if (kid == null || kid.isBlank() || kid.length() > 128
                    || !issuer.equals(text(claims, "iss"))
                    || !"oficina-api".equals(text(claims, "aud"))
                    || !"CLIENTE".equals(text(claims, "role"))) {
                throw invalidToken();
            }
            String id = text(claims, "cliente_id");
            if (id == null || !id.matches("[1-9][0-9]{0,18}")
                    || !("cliente:" + id).equals(text(claims, "sub"))) {
                throw invalidToken();
            }
            long clientId = Long.parseLong(id);
            String jwtId = text(claims, "jti");
            if (jwtId == null || !UUID.fromString(jwtId).toString().equals(jwtId)) {
                throw invalidToken();
            }
            long issuedAt = integer(claims, "iat");
            long expiresAt = integer(claims, "exp");
            long lifetime = Math.subtractExact(expiresAt, issuedAt);
            long now = clock.instant().getEpochSecond();
            if (lifetime <= 0 || lifetime > 900 || issuedAt > now + 30 || expiresAt <= now - 30
                    || (claims.has("nbf") && integer(claims, "nbf") > now + 30)) {
                throw invalidToken();
            }
            // This decode is not authentication. The key comes only from the configured JWKS below.
            return new ParsedToken(JWT.decode(token), kid, clientId);
        } catch (Exception failure) {
            throw invalidToken();
        }
    }

    private RSAPublicKey trustedKey(String kid) {
        Instant now = clock.instant();
        KeyCache snapshot = cache;
        RSAPublicKey known = snapshot.keys().get(kid);
        if (known != null && now.isBefore(snapshot.validUntil())) {
            return known;
        }
        synchronized (refreshLock) {
            now = clock.instant();
            snapshot = cache;
            known = snapshot.keys().get(kid);
            if (known != null && now.isBefore(snapshot.validUntil())) {
                return known;
            }
            if (lastRefreshAttempt != null && now.isBefore(lastRefreshAttempt.plus(REFRESH_COOLDOWN))) {
                // A valid trusted set without this kid means an invalid token, not permission to use another key.
                if (!snapshot.keys().isEmpty() && now.isBefore(snapshot.validUntil())) {
                    throw invalidToken();
                }
                throw unavailable();
            }
            lastRefreshAttempt = now;
            Map<String, RSAPublicKey> keys = fetchKeys();
            cache = new KeyCache(keys, clock.instant().plus(CACHE_TTL));
            RSAPublicKey result = keys.get(kid);
            if (result == null) {
                throw invalidToken();
            }
            return result;
        }
    }

    private Map<String, RSAPublicKey> fetchKeys() {
        try {
            HttpRequest request = HttpRequest.newBuilder(jwksUri).GET().timeout(REQUEST_TIMEOUT)
                    .header("Accept", "application/json, application/jwk-set+json").build();
            var pending = httpClient.sendAsync(request, ignored -> new BoundedBodySubscriber());
            final HttpResponse<byte[]> response;
            try {
                // Bound completion of the entire body as well as connection/headers.
                response = pending.get(REQUEST_TIMEOUT.toMillis(), TimeUnit.MILLISECONDS);
            } catch (Exception failure) {
                pending.cancel(true);
                throw failure;
            }
            if (response.statusCode() != 200) {
                throw unavailable();
            }
            JsonNode document = JSON.readTree(response.body());
            if (document == null || !document.isObject() || document.size() != 1
                    || !document.has("keys") || !document.get("keys").isArray()
                    || document.get("keys").isEmpty() || document.get("keys").size() > 5) {
                throw unavailable();
            }
            Map<String, RSAPublicKey> keys = new HashMap<>();
            for (JsonNode node : document.get("keys")) {
                if (!node.isObject() || !fieldNames(node).equals(PUBLIC_FIELDS)
                        || !"RSA".equals(text(node, "kty")) || !"sig".equals(text(node, "use"))
                        || !"RS256".equals(text(node, "alg"))) {
                    throw unavailable();
                }
                String kid = text(node, "kid");
                if (kid == null || kid.isBlank() || kid.length() > 128 || keys.containsKey(kid)) {
                    throw unavailable();
                }
                BigInteger modulus = publicInteger(text(node, "n"));
                BigInteger exponent = publicInteger(text(node, "e"));
                if (modulus.bitLength() < 2048 || !modulus.testBit(0)
                        || exponent.compareTo(BigInteger.valueOf(3)) < 0
                        || !exponent.testBit(0) || exponent.compareTo(modulus) >= 0) {
                    throw unavailable();
                }
                RSAPublicKey key = (RSAPublicKey) KeyFactory.getInstance("RSA")
                        .generatePublic(new RSAPublicKeySpec(modulus, exponent));
                keys.put(kid, key);
            }
            recordJwks(true);
            return Map.copyOf(keys);
        } catch (InterruptedException failure) {
            Thread.currentThread().interrupt();
            recordJwks(false);
            throw unavailable();
        } catch (Exception failure) {
            recordJwks(false);
            throw unavailable();
        }
    }

    private void recordJwks(boolean success) {
        try {
            BusinessMetrics recorder = metrics == null ? null : metrics.getIfAvailable();
            if (recorder != null) recorder.integration("jwks", success);
        } catch (RuntimeException ignored) { }
    }

    private static BigInteger publicInteger(String value) {
        if (!encoded(value)) {
            throw unavailable();
        }
        byte[] bytes = Base64.getUrlDecoder().decode(value);
        if (bytes.length == 0 || bytes[0] == 0
                || !Base64.getUrlEncoder().withoutPadding().encodeToString(bytes).equals(value)) {
            throw unavailable();
        }
        return new BigInteger(1, bytes);
    }

    private static Set<String> fieldNames(JsonNode node) {
        Set<String> names = new HashSet<>();
        node.fieldNames().forEachRemaining(names::add);
        return names;
    }

    private static String text(JsonNode object, String field) {
        JsonNode value = object.get(field);
        return value != null && value.isTextual() ? value.textValue() : null;
    }

    private static long integer(JsonNode object, String field) {
        JsonNode value = object.get(field);
        if (value == null || !value.isIntegralNumber() || !value.canConvertToLong()) {
            throw invalidToken();
        }
        return value.longValue();
    }

    private static boolean encoded(String value) {
        return value != null && !value.isEmpty() && value.matches("[A-Za-z0-9_-]+");
    }

    private static URI configuredUri(String value) {
        if (value == null || value.isBlank()) {
            return null;
        }
        try {
            return URI.create(value);
        } catch (IllegalArgumentException failure) {
            throw invalidConfiguration();
        }
    }

    private static void validateConfiguredUri(URI uri, String issuer) {
        String scheme = uri.getScheme();
        String host = uri.getHost();
        if (scheme == null || host == null || uri.getRawUserInfo() != null || uri.getRawFragment() != null) {
            throw invalidConfiguration();
        }
        boolean secure = "https".equalsIgnoreCase(scheme);
        boolean localHttp = "http".equalsIgnoreCase(scheme) && "urn:oficina:auth:local".equals(issuer)
                && LOCAL_HTTP_HOSTS.contains(host.toLowerCase(Locale.ROOT));
        if (!secure && !localHttp) {
            throw invalidConfiguration();
        }
    }

    private static IllegalArgumentException invalidConfiguration() {
        return new IllegalArgumentException("Configuracao de autenticacao de cliente invalida.");
    }

    private static ClientTokenException invalidToken() { return new ClientTokenException(401); }
    private static ClientTokenException unavailable() { return new ClientTokenException(503); }

    /** Bounds the body while receiving it; a large response is never buffered in full. */
    private static final class BoundedBodySubscriber implements HttpResponse.BodySubscriber<byte[]> {
        private final CompletableFuture<byte[]> result = new CompletableFuture<>();
        private final ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        private Flow.Subscription subscription;

        @Override
        public CompletionStage<byte[]> getBody() { return result; }

        @Override
        public void onSubscribe(Flow.Subscription subscription) {
            this.subscription = subscription;
            subscription.request(Long.MAX_VALUE);
        }

        @Override
        public void onNext(List<ByteBuffer> items) {
            if (result.isDone()) {
                return;
            }
            for (ByteBuffer item : items) {
                if (item.remaining() > MAX_JWKS_BYTES - bytes.size()) {
                    subscription.cancel();
                    result.completeExceptionally(unavailable());
                    return;
                }
                byte[] part = new byte[item.remaining()];
                item.get(part);
                bytes.writeBytes(part);
            }
        }

        @Override
        public void onError(Throwable failure) { result.completeExceptionally(unavailable()); }

        @Override
        public void onComplete() { result.complete(bytes.toByteArray()); }
    }
}
