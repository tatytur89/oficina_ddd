package br.com.fiap.testfixture;

import com.auth0.jwt.JWT;
import com.auth0.jwt.JWTCreator;
import com.auth0.jwt.algorithms.Algorithm;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpServer;

import java.math.BigInteger;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.interfaces.RSAPrivateKey;
import java.security.interfaces.RSAPublicKey;
import java.time.Instant;
import java.util.Arrays;
import java.util.Base64;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.Consumer;

/** Loopback-only JWKS and ephemeral RSA keys, without external auth dependencies. */
public final class ClientJwtFixture implements AutoCloseable {
    public static final String ISSUER = "urn:oficina:auth:local";
    public static final KeyPair CURRENT = keys();
    public static final KeyPair NEXT = keys();
    private final HttpServer server;
    public final AtomicInteger requests = new AtomicInteger();
    public final AtomicInteger untrustedRequests = new AtomicInteger();
    public volatile int responseStatus = 200;
    public volatile String responseBody = jwks(List.of(publicKey("current", CURRENT)));

    public ClientJwtFixture() throws Exception {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/jwks", exchange -> {
            requests.incrementAndGet();
            byte[] content = responseBody.getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "application/json");
            exchange.sendResponseHeaders(responseStatus, content.length);
            try (var body = exchange.getResponseBody()) { body.write(content); }
        });
        server.createContext("/untrusted", exchange -> {
            untrustedRequests.incrementAndGet();
            exchange.sendResponseHeaders(500, -1);
            exchange.close();
        });
        server.start();
    }

    public URI uri() { return URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/jwks"); }
    public URI untrustedUri() { return uri().resolve("/untrusted"); }

    public static String token(long id, Instant issuedAt) {
        return token(id, issuedAt, "current", CURRENT, builder -> {});
    }

    public static String token(long id, Instant issuedAt, String kid, KeyPair keys,
                               Consumer<JWTCreator.Builder> customize) {
        JWTCreator.Builder builder = JWT.create()
                .withHeader(Map.of("typ", "JWT", "kid", kid))
                .withIssuer(ISSUER).withClaim("aud", "oficina-api")
                .withSubject("cliente:" + id).withClaim("cliente_id", Long.toString(id))
                .withClaim("role", "CLIENTE").withIssuedAt(issuedAt)
                .withExpiresAt(issuedAt.plusSeconds(900)).withJWTId(UUID.randomUUID().toString());
        customize.accept(builder);
        return builder.sign(Algorithm.RSA256((RSAPublicKey) keys.getPublic(), (RSAPrivateKey) keys.getPrivate()));
    }

    public static Map<String, Object> publicKey(String kid, KeyPair pair) {
        RSAPublicKey key = (RSAPublicKey) pair.getPublic();
        return Map.of("kid", kid, "kty", "RSA", "use", "sig", "alg", "RS256",
                "n", unsigned(key.getModulus()), "e", unsigned(key.getPublicExponent()));
    }

    public static String jwks(List<Map<String, Object>> keys) {
        try { return new ObjectMapper().writeValueAsString(Map.of("keys", keys)); }
        catch (Exception failure) { throw new IllegalStateException(failure); }
    }

    private static String unsigned(BigInteger number) {
        byte[] bytes = number.toByteArray();
        if (bytes.length > 1 && bytes[0] == 0) bytes = Arrays.copyOfRange(bytes, 1, bytes.length);
        return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
    }

    private static KeyPair keys() {
        try {
            KeyPairGenerator generator = KeyPairGenerator.getInstance("RSA");
            generator.initialize(2048);
            return generator.generateKeyPair();
        } catch (Exception failure) { throw new IllegalStateException(failure); }
    }

    @Override public void close() { server.stop(0); }
}
