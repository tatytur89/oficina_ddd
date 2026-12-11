package br.com.fiap.adapters.out.security;

import br.com.fiap.testfixture.ClientJwtFixture;
import com.auth0.jwt.JWT;
import com.auth0.jwt.JWTCreator;
import com.auth0.jwt.algorithms.Algorithm;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.net.http.HttpClient;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Map;
import java.util.function.Consumer;

import static org.junit.jupiter.api.Assertions.*;

class ClientJwtValidatorTest {
    private static final Instant NOW = Instant.parse("2026-12-06T12:00:00Z");
    private ClientJwtFixture fixture;
    private HttpClient client;
    private MutableClock clock;
    private ClientJwtValidator validator;

    @BeforeEach
    void setup() throws Exception {
        fixture = new ClientJwtFixture();
        client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();
        clock = new MutableClock(NOW);
        validator = new ClientJwtValidator(true, ClientJwtFixture.ISSUER, fixture.uri(), clock, client);
    }

    @AfterEach
    void cleanup() {
        if (fixture != null) fixture.close();
        if (client != null) client.close();
    }

    @Test
    void acceptsMatchingRsaIdentityAndCachesTrustedPublicKeys() {
        String token = ClientJwtFixture.token(42L, NOW);
        assertEquals(42L, validator.validate(token).clienteId());
        assertEquals(42L, validator.validate(token).clienteId());
        assertEquals(1, fixture.requests.get());
    }

    @Test
    void rejectsInvalidClaimsBeforeFetchingJwks() {
        List<Consumer<JWTCreator.Builder>> invalid = List.of(
                builder -> builder.withIssuer("urn:oficina:auth:producao"),
                builder -> builder.withClaim("aud", "other-api"),
                builder -> builder.withAudience("oficina-api", "oficina-api"),
                builder -> builder.withSubject("cliente:43"),
                builder -> builder.withClaim("cliente_id", "0"),
                builder -> builder.withClaim("cliente_id", 42L),
                builder -> builder.withClaim("role", "ADMIN"),
                builder -> builder.withClaim("role", (String) null),
                builder -> builder.withIssuedAt(NOW.plusSeconds(31)).withExpiresAt(NOW.plusSeconds(931)),
                builder -> builder.withIssuedAt(NOW.minusSeconds(1000)).withExpiresAt(NOW.minusSeconds(100)),
                builder -> builder.withExpiresAt(NOW.plusSeconds(901)),
                builder -> builder.withIssuedAt((Instant) null),
                builder -> builder.withJWTId(null)
        );
        for (Consumer<JWTCreator.Builder> mutation : invalid) {
            String token = ClientJwtFixture.token(42L, NOW, "current", ClientJwtFixture.CURRENT, mutation);
            assertEquals(401, assertThrows(ClientTokenException.class, () -> validator.validate(token)).status());
        }
        assertEquals(0, fixture.requests.get());
    }

    @Test
    void rejectsUnsignedHmacMalformedAndOversizedKeyIdentifiersWithoutNetwork() {
        String none = JWT.create().withIssuer(ClientJwtFixture.ISSUER).sign(Algorithm.none());
        String hmac = JWT.create().withIssuer(ClientJwtFixture.ISSUER)
                .sign(Algorithm.HMAC256(ClientJwtFixture.CURRENT.getPublic().getEncoded()));
        String longKid = ClientJwtFixture.token(42L, NOW, "k".repeat(129), ClientJwtFixture.CURRENT, b -> {});
        for (String token : List.of("bad-token", "x".repeat(20000), none, hmac, longKid)) {
            assertEquals(401, assertThrows(ClientTokenException.class, () -> validator.validate(token)).status());
        }
        assertEquals(0, fixture.requests.get());
    }

    @Test
    void doesNotTrustTokenSuppliedJkuAndRejectsForeignSignature() {
        String spoofed = ClientJwtFixture.token(42L, NOW, "current", ClientJwtFixture.CURRENT,
                builder -> builder.withHeader(Map.of("jku", fixture.untrustedUri().toString())));
        assertEquals(401, assertThrows(ClientTokenException.class, () -> validator.validate(spoofed)).status());
        assertEquals(0, fixture.untrustedRequests.get());
        assertEquals(0, fixture.requests.get());
        assertEquals(42L, validator.validate(ClientJwtFixture.token(42L, NOW)).clienteId());
        String forged = ClientJwtFixture.token(42L, NOW, "current", ClientJwtFixture.NEXT, builder -> {});
        assertEquals(401, assertThrows(ClientTokenException.class, () -> validator.validate(forged)).status());
    }

    @Test
    void validCacheSurvivesOutageButExpiredCacheFailsClosed() {
        String token = ClientJwtFixture.token(42L, NOW);
        assertEquals(42L, validator.validate(token).clienteId());
        fixture.responseStatus = 503;
        clock.advance(299);
        assertEquals(42L, validator.validate(token).clienteId());
        assertEquals(1, fixture.requests.get());
        clock.advance(2);
        assertEquals(503, assertThrows(ClientTokenException.class, () -> validator.validate(token)).status());
    }

    @Test
    void unknownKidRefreshIsThrottledAndLaterRotationCanBeLoaded() {
        assertEquals(42L, validator.validate(ClientJwtFixture.token(42L, NOW)).clienteId());
        clock.advance(61);
        String next = ClientJwtFixture.token(42L, NOW, "next", ClientJwtFixture.NEXT, b -> {});
        assertEquals(401, assertThrows(ClientTokenException.class, () -> validator.validate(next)).status());
        assertEquals(2, fixture.requests.get());
        String anotherUnknown = ClientJwtFixture.token(42L, NOW, "unknown-again", ClientJwtFixture.NEXT, b -> {});
        assertEquals(401, assertThrows(ClientTokenException.class, () -> validator.validate(anotherUnknown)).status());
        assertEquals(2, fixture.requests.get());
        fixture.responseBody = ClientJwtFixture.jwks(List.of(
                ClientJwtFixture.publicKey("current", ClientJwtFixture.CURRENT),
                ClientJwtFixture.publicKey("next", ClientJwtFixture.NEXT)));
        clock.advance(61);
        assertEquals(42L, validator.validate(next).clienteId());
        assertEquals(3, fixture.requests.get());
    }

    @Test
    void initialJwksOutageIsUnavailableAndDisabledValidatorDoesNotFetch() {
        fixture.responseStatus = 503;
        String token = ClientJwtFixture.token(42L, NOW);
        assertEquals(503, assertThrows(ClientTokenException.class, () -> validator.validate(token)).status());
        int requests = fixture.requests.get();
        ClientJwtValidator disabled = new ClientJwtValidator(false, ClientJwtFixture.ISSUER, fixture.uri(), clock, client);
        assertEquals(401, assertThrows(ClientTokenException.class, () -> disabled.validate(token)).status());
        assertEquals(requests, fixture.requests.get());
    }

    private static final class MutableClock extends Clock {
        private Instant now;
        private MutableClock(Instant now) { this.now = now; }
        void advance(long seconds) { now = now.plusSeconds(seconds); }
        @Override public ZoneId getZone() { return ZoneOffset.UTC; }
        @Override public Clock withZone(ZoneId zone) { return this; }
        @Override public Instant instant() { return now; }
    }
}
