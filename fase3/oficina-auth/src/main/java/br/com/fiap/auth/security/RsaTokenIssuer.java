package br.com.fiap.auth.security;

import br.com.fiap.auth.application.TokenIssuer;
import com.auth0.jwt.JWT;
import com.auth0.jwt.algorithms.Algorithm;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.KeyFactory;
import java.security.Signature;
import java.security.interfaces.RSAPrivateKey;
import java.security.interfaces.RSAPublicKey;
import java.security.spec.RSAPublicKeySpec;
import java.time.Clock;
import java.time.Instant;
import java.util.Arrays;
import java.util.ArrayList;
import java.util.Base64;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

public final class RsaTokenIssuer implements TokenIssuer {
    public static final int TTL_SECONDS = 900;
    private static final Set<String> ISSUERS = Set.of(
            "urn:oficina:auth:local", "urn:oficina:auth:homologacao", "urn:oficina:auth:producao");
    private static final Set<String> PUBLIC_KEY_FIELDS = Set.of("kty", "kid", "use", "alg", "n", "e");
    private final RSAPublicKey publicKey;
    private final Algorithm algorithm;
    private final String kid;
    private final String issuer;
    private final Clock clock;
    private final List<Map<String, Object>> additionalPublicKeys;

    public RsaTokenIssuer(RSAPublicKey publicKey, RSAPrivateKey privateKey,
                          String kid, String issuer, Clock clock) {
        this(publicKey, privateKey, kid, issuer, clock, List.of());
    }

    public RsaTokenIssuer(RSAPublicKey publicKey, RSAPrivateKey privateKey,
                          String kid, String issuer, Clock clock,
                          List<Map<String, Object>> additionalPublicKeys) {
        if (publicKey == null || privateKey == null || kid == null || kid.isBlank()
                || kid.length() > 128 || issuer == null || !ISSUERS.contains(issuer) || clock == null
                || publicKey.getModulus().bitLength() < 2048
                || privateKey.getModulus().bitLength() < 2048
                || !publicKey.getModulus().equals(privateKey.getModulus())) {
            throw new IllegalArgumentException("Configuracao de assinatura invalida.");
        }
        verifyKeyPair(publicKey, privateKey);
        this.publicKey = publicKey;
        this.algorithm = Algorithm.RSA256(publicKey, privateKey);
        this.kid = kid;
        this.issuer = issuer;
        this.clock = clock;
        this.additionalPublicKeys = validateAdditionalKeys(additionalPublicKeys, kid);
    }

    @Override
    public Map<String, Object> issue(long clienteId) {
        if (clienteId <= 0) {
            throw new IllegalArgumentException("Identidade de cliente invalida.");
        }
        Instant issuedAt = clock.instant();
        String id = Long.toString(clienteId);
        String token = JWT.create()
                .withHeader(Map.of("typ", "JWT", "kid", kid))
                .withIssuer(issuer)
                .withClaim("aud", "oficina-api")
                .withSubject("cliente:" + id)
                .withClaim("cliente_id", id)
                .withClaim("role", "CLIENTE")
                .withIssuedAt(issuedAt)
                .withExpiresAt(issuedAt.plusSeconds(TTL_SECONDS))
                .withJWTId(UUID.randomUUID().toString())
                .sign(algorithm);
        return Map.of("access_token", token, "token_type", "Bearer",
                "expires_in", TTL_SECONDS, "cliente_id", id);
    }

    public Map<String, Object> jwks() {
        Map<String, Object> key = Map.of("kty", "RSA", "kid", kid, "use", "sig", "alg", "RS256",
                "n", unsigned(publicKey.getModulus()), "e", unsigned(publicKey.getPublicExponent()));
        List<Map<String, Object>> published = new ArrayList<>();
        published.add(key);
        published.addAll(additionalPublicKeys);
        return Map.of("keys", List.copyOf(published));
    }

    private static List<Map<String, Object>> validateAdditionalKeys(
            List<Map<String, Object>> keys, String activeKid) {
        if (keys == null || keys.size() > 4) {
            throw invalidPublicKeys();
        }
        Set<String> identifiers = new HashSet<>();
        identifiers.add(activeKid);
        List<Map<String, Object>> validated = new ArrayList<>();
        for (Map<String, Object> key : keys) {
            if (key == null || !key.keySet().equals(PUBLIC_KEY_FIELDS)
                    || key.values().stream().anyMatch(value -> !(value instanceof String))
                    || !"RSA".equals(key.get("kty")) || !"sig".equals(key.get("use"))
                    || !"RS256".equals(key.get("alg"))) {
                throw invalidPublicKeys();
            }
            String keyId = (String) key.get("kid");
            if (keyId.isBlank() || keyId.length() > 128 || !identifiers.add(keyId)) {
                throw invalidPublicKeys();
            }
            BigInteger modulus = publicInteger((String) key.get("n"));
            BigInteger exponent = publicInteger((String) key.get("e"));
            if (modulus.bitLength() < 2048 || !modulus.testBit(0)
                    || exponent.compareTo(BigInteger.valueOf(3)) < 0
                    || !exponent.testBit(0) || exponent.compareTo(modulus) >= 0) {
                throw invalidPublicKeys();
            }
            try {
                KeyFactory.getInstance("RSA").generatePublic(new RSAPublicKeySpec(modulus, exponent));
            } catch (GeneralSecurityException failure) {
                throw invalidPublicKeys();
            }
            validated.add(Map.copyOf(key));
        }
        return List.copyOf(validated);
    }

    private static BigInteger publicInteger(String value) {
        if (!value.matches("[A-Za-z0-9_-]+")) {
            throw invalidPublicKeys();
        }
        try {
            byte[] decoded = Base64.getUrlDecoder().decode(value);
            if (decoded.length == 0 || decoded[0] == 0
                    || !Base64.getUrlEncoder().withoutPadding().encodeToString(decoded).equals(value)) {
                throw invalidPublicKeys();
            }
            return new BigInteger(1, decoded);
        } catch (IllegalArgumentException failure) {
            throw invalidPublicKeys();
        }
    }

    private static IllegalArgumentException invalidPublicKeys() {
        return new IllegalArgumentException("Configuracao de chaves publicas invalida.");
    }

    private static String unsigned(BigInteger number) {
        byte[] encoded = number.toByteArray();
        if (encoded.length > 1 && encoded[0] == 0) {
            encoded = Arrays.copyOfRange(encoded, 1, encoded.length);
        }
        return Base64.getUrlEncoder().withoutPadding().encodeToString(encoded);
    }

    private static void verifyKeyPair(RSAPublicKey publicKey, RSAPrivateKey privateKey) {
        try {
            byte[] challenge = "oficina-auth-keypair-check".getBytes(StandardCharsets.US_ASCII);
            Signature signer = Signature.getInstance("SHA256withRSA");
            signer.initSign(privateKey);
            signer.update(challenge);
            byte[] proof = signer.sign();
            signer.initVerify(publicKey);
            signer.update(challenge);
            if (!signer.verify(proof)) {
                throw new IllegalArgumentException("Configuracao de assinatura invalida.");
            }
        } catch (GeneralSecurityException failure) {
            throw new IllegalArgumentException("Configuracao de assinatura invalida.");
        }
    }
}
