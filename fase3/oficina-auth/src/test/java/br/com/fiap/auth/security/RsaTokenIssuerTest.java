package br.com.fiap.auth.security;

import com.auth0.jwt.JWT;
import com.auth0.jwt.algorithms.Algorithm;
import com.auth0.jwt.exceptions.SignatureVerificationException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

import java.math.BigInteger;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.interfaces.RSAPrivateKey;
import java.security.interfaces.RSAPublicKey;
import java.time.Clock;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.Base64;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.*;

class RsaTokenIssuerTest {
    private static final Instant NOW = Instant.parse("2026-12-06T12:00:00Z");
    private static RSAPublicKey publicKey;
    private static RSAPrivateKey privateKey;

    @BeforeAll
    static void createEphemeralKeys() throws Exception {
        KeyPairGenerator generator = KeyPairGenerator.getInstance("RSA");
        generator.initialize(2048);
        KeyPair pair = generator.generateKeyPair();
        publicKey = (RSAPublicKey) pair.getPublic();
        privateKey = (RSAPrivateKey) pair.getPrivate();
    }

    private RsaTokenIssuer issuer() {
        return new RsaTokenIssuer(publicKey, privateKey, "local-test-key", "urn:oficina:auth:local",
                Clock.fixed(NOW, ZoneOffset.UTC));
    }

    @Test
    void signsRsaTokenWithExactIdentityLifetimeAndPublicContract() throws Exception {
        Map<String, Object> response = issuer().issue(42L);
        assertEquals(Set.of("access_token", "token_type", "expires_in", "cliente_id"), response.keySet());
        assertEquals("Bearer", response.get("token_type"));
        assertEquals(900, ((Number) response.get("expires_in")).intValue());
        assertEquals("42", response.get("cliente_id"));
        String token = (String) response.get("access_token");
        var decoded = JWT.decode(token);
        assertDoesNotThrow(() -> Algorithm.RSA256(publicKey, null).verify(decoded));
        assertEquals("RS256", decoded.getAlgorithm());
        assertEquals("JWT", decoded.getType());
        assertEquals("local-test-key", decoded.getKeyId());
        assertEquals("urn:oficina:auth:local", decoded.getIssuer());
        assertEquals("cliente:42", decoded.getSubject());
        assertEquals("42", decoded.getClaim("cliente_id").asString());
        assertEquals("CLIENTE", decoded.getClaim("role").asString());
        assertEquals(NOW, decoded.getIssuedAtAsInstant());
        assertEquals(NOW.plusSeconds(900), decoded.getExpiresAtAsInstant());
        assertDoesNotThrow(() -> UUID.fromString(decoded.getId()));

        JsonNode payload = new ObjectMapper().readTree(Base64.getUrlDecoder().decode(token.split("\\.")[1]));
        assertTrue(payload.get("aud").isTextual(), "The agreed audience is a string, not an array");
        assertEquals("oficina-api", payload.get("aud").asText());
        for (String forbidden : new String[] {"cpf", "email", "nome", "password", "chaveAcesso", "private_key"}) {
            assertFalse(payload.has(forbidden));
        }
    }

    @Test
    void jwtIdChangesForEachEmissionAndUnrelatedRsaKeyCannotValidateTheSignature() throws Exception {
        RsaTokenIssuer issuer = issuer();
        String first = (String) issuer.issue(42L).get("access_token");
        String second = (String) issuer.issue(42L).get("access_token");
        assertNotEquals(JWT.decode(first).getId(), JWT.decode(second).getId());
        KeyPairGenerator generator = KeyPairGenerator.getInstance("RSA");
        generator.initialize(2048);
        RSAPublicKey unrelated = (RSAPublicKey) generator.generateKeyPair().getPublic();
        assertThrows(SignatureVerificationException.class, () -> Algorithm.RSA256(unrelated, null).verify(JWT.decode(first)));
    }

    @Test
    void jwksContainsOnlyTheMatchingPublicRsaParameters() throws Exception {
        Map<String, Object> jwks = issuer().jwks();
        assertEquals(Set.of("keys"), jwks.keySet());
        JsonNode keys = new ObjectMapper().valueToTree(jwks).get("keys");
        assertTrue(keys.isArray());
        assertEquals(1, keys.size());
        JsonNode key = keys.get(0);
        assertEquals(6, key.size());
        assertEquals("RSA", key.get("kty").asText());
        assertEquals("sig", key.get("use").asText());
        assertEquals("RS256", key.get("alg").asText());
        assertEquals("local-test-key", key.get("kid").asText());
        assertEquals(publicKey.getModulus(), new BigInteger(1, Base64.getUrlDecoder().decode(key.get("n").asText())));
        assertEquals(publicKey.getPublicExponent(), new BigInteger(1, Base64.getUrlDecoder().decode(key.get("e").asText())));
        for (String forbidden : new String[] {"d", "p", "q", "dp", "dq", "qi", "oth"}) {
            assertFalse(key.has(forbidden));
        }
        assertFalse(new ObjectMapper().writeValueAsString(jwks).contains("PRIVATE KEY"));
    }

    @Test
    void publishesCurrentAndPreviousPublicKeysButSignsOnlyWithCurrentKid() throws Exception {
        KeyPairGenerator generator = KeyPairGenerator.getInstance("RSA");
        generator.initialize(2048);
        KeyPair previousPair = generator.generateKeyPair();
        RSAPublicKey previousPublic = (RSAPublicKey) previousPair.getPublic();
        RsaTokenIssuer previous = new RsaTokenIssuer(previousPublic, (RSAPrivateKey) previousPair.getPrivate(),
                "previous-key", "urn:oficina:auth:local", Clock.fixed(NOW, ZoneOffset.UTC));
        RsaTokenIssuer rotating = new RsaTokenIssuer(publicKey, privateKey, "current-key",
                "urn:oficina:auth:local", Clock.fixed(NOW, ZoneOffset.UTC), List.of(publicJwk(previous)));

        JsonNode keys = new ObjectMapper().valueToTree(rotating.jwks()).get("keys");
        assertEquals(2, keys.size());
        Set<String> ids = new java.util.HashSet<>();
        keys.forEach(key -> {
            ids.add(key.get("kid").asText());
            assertEquals(6, key.size());
            assertFalse(key.has("d"));
            assertFalse(key.has("p"));
            assertFalse(key.has("q"));
        });
        assertEquals(Set.of("current-key", "previous-key"), ids);
        for (int emission = 0; emission < 2; emission++) {
            var token = JWT.decode((String) rotating.issue(42L).get("access_token"));
            assertEquals("current-key", token.getKeyId());
            assertDoesNotThrow(() -> Algorithm.RSA256(publicKey, null).verify(token));
            assertThrows(SignatureVerificationException.class,
                    () -> Algorithm.RSA256(previousPublic, null).verify(token));
        }
    }

    @Test
    void rejectsAdditionalKeyWithCurrentKidOrDuplicateAdditionalKids() {
        Map<String, Object> current = publicJwk(issuer());
        assertThrows(IllegalArgumentException.class, () -> new RsaTokenIssuer(publicKey, privateKey,
                "local-test-key", "urn:oficina:auth:local", Clock.fixed(NOW, ZoneOffset.UTC), List.of(current)));

        Map<String, Object> previous = new HashMap<>(current);
        previous.put("kid", "previous-key");
        assertThrows(IllegalArgumentException.class, () -> new RsaTokenIssuer(publicKey, privateKey,
                "local-test-key", "urn:oficina:auth:local", Clock.fixed(NOW, ZoneOffset.UTC),
                List.of(previous, new HashMap<>(previous))));
    }

    @Test
    void rejectsPrivateRsaParametersInAdditionalPublishedKeys() {
        for (String privateParameter : new String[] {"d", "p", "q", "dp", "dq", "qi", "oth"}) {
            Map<String, Object> previous = publicJwk(issuer());
            previous.put("kid", "previous-key");
            previous.put(privateParameter, "private-test-value");
            assertThrows(IllegalArgumentException.class, () -> new RsaTokenIssuer(publicKey, privateKey,
                    "local-test-key", "urn:oficina:auth:local", Clock.fixed(NOW, ZoneOffset.UTC), List.of(previous)),
                    "Private parameters must never be accepted for JWKS publication");
        }
    }

    private static Map<String, Object> publicJwk(RsaTokenIssuer issuer) {
        Map<?, ?> raw = (Map<?, ?>) ((List<?>) issuer.jwks().get("keys")).get(0);
        Map<String, Object> result = new HashMap<>();
        raw.forEach((key, value) -> result.put(key.toString(), value));
        return result;
    }
}
