package br.com.fiap.auth.application;

import br.com.fiap.auth.domain.ClientIdentity;
import org.junit.jupiter.api.Test;

import java.sql.SQLException;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.*;

class AuthenticationServiceTest {
    @Test
    void normalizesCpfBeforeLookupAndIssuesForTheDatabaseIdentityOnly() {
        AtomicReference<String> queriedCpf = new AtomicReference<>();
        AtomicReference<Long> issuedFor = new AtomicReference<>();
        Map<String, Object> expected = Map.of("access_token", "signed-token", "cliente_id", "42");
        AuthenticationService service = new AuthenticationService(cpf -> {
            queriedCpf.set(cpf);
            return Optional.of(new ClientIdentity(42L, "ATIVO"));
        }, id -> {
            issuedFor.set(id);
            return expected;
        });

        assertEquals(expected, service.authenticate(" 529.982.247-25 "));
        assertEquals("52998224725", queriedCpf.get());
        assertEquals(42L, issuedFor.get());
    }

    @Test
    void invalidCpfDoesNotReachDatabaseOrIssuer() {
        AtomicInteger calls = new AtomicInteger();
        AuthenticationService service = new AuthenticationService(cpf -> {
            calls.incrementAndGet();
            return Optional.empty();
        }, id -> {
            calls.incrementAndGet();
            return Map.of();
        });

        AuthenticationFailure failure = assertThrows(AuthenticationFailure.class,
                () -> service.authenticate("11111111111"));
        assertEquals(400, failure.status());
        assertEquals("REQUISICAO_INVALIDA", failure.code());
        assertEquals(0, calls.get());
    }

    @Test
    void missingAndInactiveClientProduceTheSameUnauthorizedResponseWithoutToken() {
        AtomicInteger issued = new AtomicInteger();
        TokenIssuer issuer = id -> {
            issued.incrementAndGet();
            return Map.of("access_token", "must-not-be-issued");
        };
        AuthenticationFailure missing = assertThrows(AuthenticationFailure.class,
                () -> new AuthenticationService(cpf -> Optional.empty(), issuer).authenticate("52998224725"));
        AuthenticationFailure inactive = assertThrows(AuthenticationFailure.class,
                () -> new AuthenticationService(cpf -> Optional.of(new ClientIdentity(42L, "INATIVO")), issuer)
                        .authenticate("52998224725"));

        assertEquals(401, missing.status());
        assertEquals("NAO_AUTORIZADO", missing.code());
        assertEquals(missing.status(), inactive.status());
        assertEquals(missing.code(), inactive.code());
        assertEquals(missing.getMessage(), inactive.getMessage());
        assertEquals(0, issued.get());
    }

    @Test
    void databaseFailureIsUnavailableWithoutEchoingSqlOrCredentials() {
        AtomicInteger issued = new AtomicInteger();
        AuthenticationService service = new AuthenticationService(cpf -> {
            throw new SQLException("SELECT secret FROM auth_clientes_v1 password=fixture-private-password");
        }, id -> {
            issued.incrementAndGet();
            return Map.of();
        });

        AuthenticationFailure failure = assertThrows(AuthenticationFailure.class,
                () -> service.authenticate("52998224725"));
        assertEquals(503, failure.status());
        assertEquals("SERVICO_INDISPONIVEL", failure.code());
        assertFalse(failure.getMessage().contains("SELECT"));
        assertFalse(failure.getMessage().contains("fixture-private-password"));
        assertEquals(0, issued.get());
    }

    @Test
    void signingFailureNeverReturnsTokenOrPrivateKeyDetails() {
        AuthenticationService service = new AuthenticationService(
                cpf -> Optional.of(new ClientIdentity(42L, "ATIVO")),
                id -> { throw new IllegalStateException("fixture-private-key-contents"); });

        AuthenticationFailure failure = assertThrows(AuthenticationFailure.class,
                () -> service.authenticate("52998224725"));
        assertEquals(503, failure.status());
        assertEquals("SERVICO_INDISPONIVEL", failure.code());
        assertFalse(failure.getMessage().contains("fixture-private-key-contents"));
    }
}
