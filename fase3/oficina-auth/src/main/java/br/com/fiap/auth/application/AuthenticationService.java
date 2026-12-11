package br.com.fiap.auth.application;

import br.com.fiap.auth.domain.ClientIdentity;
import br.com.fiap.auth.domain.Cpf;
import java.sql.SQLException;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;

public final class AuthenticationService {
    private final ClientLookup clients;
    private final TokenIssuer tokens;

    public AuthenticationService(ClientLookup clients, TokenIssuer tokens) {
        this.clients = Objects.requireNonNull(clients);
        this.tokens = Objects.requireNonNull(tokens);
    }

    public Map<String, Object> authenticate(String cpf) {
        final String normalized;
        try {
            normalized = Cpf.normalize(cpf);
        } catch (IllegalArgumentException failure) {
            throw AuthenticationFailure.invalidRequest();
        }

        final Optional<ClientIdentity> identity;
        try {
            identity = clients.findByCpf(normalized);
            if (identity == null) {
                throw AuthenticationFailure.unavailable();
            }
        } catch (SQLException | RuntimeException failure) {
            throw AuthenticationFailure.unavailable();
        }

        if (identity.isEmpty() || !"ATIVO".equals(identity.get().status())) {
            throw new UnauthorizedException();
        }

        try {
            Map<String, Object> result = tokens.issue(identity.get().id());
            if (result == null) {
                throw AuthenticationFailure.unavailable();
            }
            return result;
        } catch (RuntimeException failure) {
            throw AuthenticationFailure.unavailable();
        }
    }
}
