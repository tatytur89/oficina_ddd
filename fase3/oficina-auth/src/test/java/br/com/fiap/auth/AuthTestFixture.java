package br.com.fiap.auth;

import br.com.fiap.auth.adapters.http.AuthHttpHandler;
import br.com.fiap.auth.application.AuthenticationService;
import br.com.fiap.auth.application.ClientLookup;
import br.com.fiap.auth.domain.ClientIdentity;
import br.com.fiap.auth.security.RsaTokenIssuer;

import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.interfaces.RSAPrivateKey;
import java.security.interfaces.RSAPublicKey;
import java.time.Clock;
import java.util.Optional;
import java.util.concurrent.atomic.AtomicInteger;

/** Ephemeral keys and identities used only by HTTP/adapter contract tests. */
public final class AuthTestFixture {
    private static final KeyPair KEYS = keys();
    public final AtomicInteger lookups = new AtomicInteger();
    public final RsaTokenIssuer issuer = new RsaTokenIssuer((RSAPublicKey) KEYS.getPublic(),
            (RSAPrivateKey) KEYS.getPrivate(), "http-test-key", "urn:oficina:auth:local", Clock.systemUTC());

    public AuthHttpHandler handler() {
        return handler(cpf -> {
            lookups.incrementAndGet();
            return Optional.of(new ClientIdentity(42L, "ATIVO"));
        });
    }

    public AuthHttpHandler handler(ClientLookup lookup) {
        return new AuthHttpHandler(new AuthenticationService(lookup, issuer), issuer);
    }

    private static KeyPair keys() {
        try {
            KeyPairGenerator generator = KeyPairGenerator.getInstance("RSA");
            generator.initialize(2048);
            return generator.generateKeyPair();
        } catch (Exception exception) {
            throw new IllegalStateException("Could not generate ephemeral test keys", exception);
        }
    }
}
